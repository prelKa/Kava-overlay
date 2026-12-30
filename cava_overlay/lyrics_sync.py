from __future__ import annotations

from bisect import bisect_right
from collections import deque
from dataclasses import dataclass, field
import math

from .config import APP_SETTINGS, log
from .lyrics_models import LyricLine, LyricsResult, WordSpan
from .romanize import get_line_romanization


@dataclass(slots=True)
class LyricFrameState:
    visible: bool
    now_pos: float
    line_text: str
    line_words: list[WordSpan]
    progress: float
    prevs: list[str]
    upcoming: list[str]
    bg_text: str
    bg_words: list[WordSpan]
    bg_progress: float
    lyric_key: object = None
    line_times: list[float | None] = field(default_factory=lambda: [None, None, None, None, None])


def _empty_frame(lyric_key: object = None) -> LyricFrameState:
    return LyricFrameState(
        visible=False,
        now_pos=0.0,
        line_text="",
        line_words=[],
        progress=0.0,
        prevs=["", ""],
        upcoming=["", "", ""],
        bg_text="",
        bg_words=[],
        bg_progress=0.0,
        lyric_key=lyric_key,
    )


class LyricsSyncEngine:
    """Handles vocal-onset auto-sync, synthetic pace smoothing, and active line resolution."""

    def __init__(self) -> None:
        self.auto_sync_offset = 0.0
        self._auto_sync_target = 0.0
        self._vocal_hist: deque[tuple[float, float]] = deque(maxlen=900)
        self._vocal_bins: dict[int, float] = {}
        self._onset_used: set[int] = set()
        self._onset_deltas: list[float] = []
        self._onset_good_hits = 0
        self._last_xcorr_pos = -99.0
        self._xcorr_candidates: deque[float] = deque(maxlen=4)
        self._vocal_ema = 0.0
        self._synth_pos = 0.0
        self._synth_rate = 1.0
        self._last_synth_pos = 0.0
        self._prev_lyric_idx = -1
        self._last_lyric_snap: LyricFrameState | None = None
        self.cur_lyric_key: object = None
        self.cur_line_times: list[float | None] = [None, None, None, None, None]

    def reset_for_track(self) -> None:
        self.auto_sync_offset = 0.0
        self._auto_sync_target = 0.0
        self._vocal_hist.clear()
        self._vocal_bins.clear()
        self._onset_used.clear()
        self._onset_deltas.clear()
        self._onset_good_hits = 0
        self._last_xcorr_pos = -99.0
        self._xcorr_candidates.clear()
        self._vocal_ema = 0.0
        self._synth_pos = 0.0
        self._synth_rate = 1.0
        self._last_synth_pos = 0.0
        self._prev_lyric_idx = -1
        self._last_lyric_snap = None
        self.cur_lyric_key = None
        self.cur_line_times = [None, None, None, None, None]

    def on_seek(self, pos_s: float) -> None:
        self._vocal_hist.clear()
        self._last_xcorr_pos = float(pos_s) - 1.0
        self._xcorr_candidates.clear()
        self._synth_pos = float(pos_s)
        self._synth_rate = 1.0
        self._last_synth_pos = float(pos_s)

    def clear_snapshot(self) -> None:
        self._last_lyric_snap = None

    @staticmethod
    def base_lead_for(lyrics_result: LyricsResult, track_offset_ms: int = 0, auto_offset: float = 0.0) -> float:
        if lyrics_result.is_word_synced or track_offset_ms != 0 or abs(auto_offset) >= 0.03:
            return 0.0
        return -0.10

    @staticmethod
    def compute_tap_offset_ms(
        player_pos: float,
        target_line_start: float,
        global_offset_ms: int = 0,
    ) -> int:
        offset_s = target_line_start - player_pos - (global_offset_ms / 1000.0)
        return max(-10000, min(10000, int(round(offset_s * 1000.0))))

    def _run_xcorr_sync(
        self,
        lyrics_result: LyricsResult,
        max_shift: float,
        step_s: float,
    ) -> float | None:
        if len(self._vocal_bins) < 60:
            return None
        bin_items = sorted(self._vocal_bins.items())
        # Use up to most recent 1500 bins (~75s) so correlation adapts cleanly if user seeked
        if len(bin_items) > 1500:
            bin_items = bin_items[-1500:]
        vals = sorted(v for _, v in bin_items)
        n_v = len(vals)
        v_floor = vals[int(n_v * 0.12)]
        v_ceil = vals[int(n_v * 0.88)]
        span = v_ceil - v_floor
        if span < 0.025:
            return None

        lines = lyrics_result.lines
        intervals: list[tuple[float, float]] = []
        for idx, ln in enumerate(lines):
            if not ln.text:
                continue
            st = ln.start
            en = ln.words[-1].end if ln.words else (ln.end if ln.end is not None else (lines[idx + 1].start - 0.15 if idx + 1 < len(lines) else st + 3.5))
            if en > st + 0.1:
                intervals.append((st, min(en, lines[idx + 1].start if idx + 1 < len(lines) else en)))
        if len(intervals) < 3:
            return None

        obs_t0 = bin_items[0][0] * 0.05
        obs_t1 = bin_items[-1][0] * 0.05
        active_bins = 0
        for st, en in intervals:
            if en >= obs_t0 and st <= obs_t1:
                active_bins += 1
        if active_bins < 2:
            return None

        # Precompute binary singing schedule over 50ms bins for quick O(1) lookup
        sched_min_b = int(math.floor((obs_t0 - max_shift) / 0.05)) - 2
        sched_max_b = int(math.ceil((obs_t1 + max_shift) / 0.05)) + 2
        active_set: set[int] = set()
        for st, en in intervals:
            b0 = max(sched_min_b, int(math.floor(st / 0.05)))
            b1 = min(sched_max_b, int(math.ceil(en / 0.05)))
            for kb in range(b0, b1):
                active_set.add(kb)

        if not active_set:
            return None

        # Pre-normalize observed samples and stride slightly for speed while staying exact
        norm_obs: list[tuple[float, float]] = []
        for b_idx, v in bin_items[::2]:
            nv = max(0.0, min(1.0, (v - v_floor) / span))
            # Center around ~0.35 so silent intervals have negative weight and loud intervals positive
            norm_obs.append((b_idx * 0.05, nv - 0.32))

        if len(norm_obs) < 40:
            return None

        steps = int(round((2.0 * max_shift) / step_s)) + 1
        scores: list[tuple[float, float]] = []
        for s_i in range(steps):
            cand = -max_shift + s_i * step_s
            sc = 0.0
            for t_obs, w_obs in norm_obs:
                t_lyr = t_obs + cand
                b_lyr = int(round(t_lyr * 20.0))
                if b_lyr in active_set:
                    sc += w_obs
                else:
                    sc -= w_obs * 0.45
            scores.append((sc, cand))

        best_sc, best_cand = max(scores, key=lambda it: it[0])
        far_scores = [sc for sc, cand in scores if abs(cand - best_cand) > 0.38]
        if not far_scores:
            return None
        far_max = max(far_scores)
        mean_sc = sum(sc for sc, _ in scores) / len(scores)
        spread = max(1e-6, best_sc - mean_sc)
        if best_sc - far_max < max(1.6, spread * 0.22):
            return None
        # Reject estimates saturated right against the search boundary
        if abs(best_cand) >= max_shift - step_s * 1.5:
            return None
        return best_cand

    def update_auto_sync(
        self,
        raw_pos: float,
        audio_values: list[float],
        lyrics_result: LyricsResult,
        lyrics_times: list[float],
        track_offset_ms: int = 0,
    ) -> None:
        if track_offset_ms != 0 or not APP_SETTINGS.get("auto_sync", True):
            self._auto_sync_target = 0.0
            self.auto_sync_offset = 0.0
            return
        if (
            not lyrics_result.is_synced
            or not lyrics_result.lines
            or lyrics_result.is_word_synced
            or lyrics_result.source in ("spotify-line", "spicy-line")
            or len(audio_values) < 46
        ):
            self._auto_sync_target = 0.0
            self.auto_sync_offset = 0.0
            return

        max_abs = 4.50
        step_s = 0.05

        vocal_e = max(0.0, (sum(audio_values[18:46]) / 28.0) - 0.35 * (sum(audio_values[0:8]) / 8.0))
        self._vocal_hist.append((raw_pos, vocal_e))
        b_idx = int(round(raw_pos * 20.0))
        prev_b = self._vocal_bins.get(b_idx)
        self._vocal_bins[b_idx] = vocal_e if prev_b is None else (prev_b * 0.5 + vocal_e * 0.5)
        if len(self._vocal_bins) > 3600:
            oldest = min(self._vocal_bins)
            self._vocal_bins.pop(oldest, None)

        lines = lyrics_result.lines
        search_span = min(2.2, max_abs)
        n_c = int(round((search_span * 2.0) / 0.025)) + 1
        idx_hi = bisect_right(lyrics_times, raw_pos - (search_span * 0.6 + 0.25)) - 1
        if 0 <= idx_hi < len(lines) and idx_hi not in self._onset_used:
            t_i, txt_i = lines[idx_hi].start, lines[idx_hi].text
            prev_t = lines[idx_hi - 1].start if idx_hi > 0 else 0.0
            prev_end = (lines[idx_hi - 1].end or prev_t) if idx_hi > 0 else 0.0
            prev_txt = lines[idx_hi - 1].text if idx_hi > 0 else ""
            gap_before = t_i - max(prev_t, prev_end)
            if txt_i and ((idx_hi == 0 and t_i >= 0.9) or gap_before >= 0.95 or (t_i - prev_t) >= 2.8 or not prev_txt):
                self._onset_used.add(idx_hi)
                hist = [p for p in self._vocal_hist if t_i - search_span - 0.3 <= p[0] <= t_i + search_span + 0.3]
                if len(hist) >= 32:
                    ht = [p[0] for p in hist]
                    hv = [p[1] for p in hist]
                    curve = [0.0] * n_c
                    for b in range(n_c):
                        tc = t_i + (-search_span + b * 0.025)
                        lo_b = bisect_right(ht, tc - 0.28)
                        hi_b = bisect_right(ht, tc - 0.03)
                        lo_a = bisect_right(ht, tc + 0.01)
                        hi_a = bisect_right(ht, tc + 0.28)
                        if hi_b > lo_b and hi_a > lo_a:
                            e_before = sum(hv[lo_b:hi_b]) / (hi_b - lo_b)
                            e_after = sum(hv[lo_a:hi_a]) / (hi_a - lo_a)
                            curve[b] = max(0.0, e_after - e_before)
                    pk = max(curve)
                    mean_c = sum(curve) / len(curve)
                    if pk > 0.025 and pk > mean_c * 2.5:
                        hit_b = max(range(len(curve)), key=lambda b: curve[b])
                        hit_delta = -search_span + hit_b * 0.025
                        self._onset_deltas.append(hit_delta)
                        self._onset_good_hits += 1
                        if self._onset_good_hits >= 3:
                            sorted_d = sorted(self._onset_deltas)
                            med_d = sorted_d[len(sorted_d) // 2]
                            agree = sum(1 for d in sorted_d if abs(d - med_d) <= 0.14)
                            if agree >= max(3, (len(sorted_d) + 1) // 2):
                                new_tgt = max(-max_abs, min(max_abs, -med_d))
                                if abs(new_tgt - self._auto_sync_target) >= 0.035:
                                    self._auto_sync_target = new_tgt
                                    log.info(
                                        "Auto-sync (onset, %s): %+dms (hits=%d agree=%d)",
                                        lyrics_result.source,
                                        int(round(new_tgt * 1000.0)),
                                        self._onset_good_hits,
                                        agree,
                                    )

        if raw_pos - self._last_xcorr_pos >= 1.1:
            self._last_xcorr_pos = raw_pos
            xc = self._run_xcorr_sync(lyrics_result, max_shift=max_abs, step_s=step_s)
            if xc is not None:
                self._xcorr_candidates.append(xc)
                if len(self._xcorr_candidates) >= 2:
                    s_xc = sorted(self._xcorr_candidates)
                    med_xc = s_xc[len(s_xc) // 2]
                    agree_xc = sum(1 for v in s_xc if abs(v - med_xc) <= 0.12)
                    if agree_xc >= 2 and abs(med_xc - self._auto_sync_target) >= 0.045:
                        self._auto_sync_target = max(-max_abs, min(max_abs, med_xc))
                        log.info(
                            "Auto-sync (xcorr, %s): %+dms (agree=%d/%d)",
                            lyrics_result.source,
                            int(round(self._auto_sync_target * 1000.0)),
                            agree_xc,
                            len(s_xc),
                        )

        self.auto_sync_offset += (self._auto_sync_target - self.auto_sync_offset) * 0.06

    def resolve_frame(
        self,
        *,
        now: float,
        player_pos: float,
        playing: bool,
        lyrics_result: LyricsResult,
        lyrics_times: list[float],
        audio_values: list[float],
        track_label: str,
        track_id: str,
        track_offset_ms: int,
        bar_expanded: bool,
        bar_settings_mode: bool,
        bar_pointer_over: bool,
        bar_interact_t: float,
        paused_at: float | None,
        lyrics_loading: bool,
    ) -> tuple[LyricFrameState, float | None]:
        lines = lyrics_result.lines
        if not playing or not lines:
            if track_label and (bar_expanded or bar_settings_mode):
                if not lines:
                    if bar_settings_mode or bar_pointer_over or lyrics_loading:
                        self.cur_lyric_key = ("idle", track_id)
                        st = _empty_frame(self.cur_lyric_key)
                        st.visible = True
                        return st, paused_at
                    last_t = max(paused_at or 0.0, bar_interact_t)
                    if (now - last_t) < 12.0:
                        self.cur_lyric_key = ("idle", track_id)
                        st = _empty_frame(self.cur_lyric_key)
                        st.visible = True
                        return st, paused_at
            if not playing and track_label and self._last_lyric_snap is not None:
                if bar_settings_mode or bar_pointer_over:
                    return self._last_lyric_snap, paused_at
                if paused_at is None:
                    paused_at = now
                last_t = max(paused_at, bar_interact_t)
                grace = 12.0 if bar_expanded else 4.0
                if (now - last_t) < grace:
                    return self._last_lyric_snap, paused_at
            self.cur_lyric_key = None
            return _empty_frame(), paused_at

        base_lead = self.base_lead_for(lyrics_result, track_offset_ms, self.auto_sync_offset)
        now_pos = (
            player_pos
            + base_lead
            + self.auto_sync_offset
            + ((float(APP_SETTINGS.get("sync_offset_ms", 0)) + track_offset_ms) / 1000.0)
        )
        idx = bisect_right(lyrics_times, now_pos) - 1
        line_changed = idx != self._prev_lyric_idx
        if not lyrics_result.is_word_synced and len(audio_values) >= 46:
            dt_s = max(0.0, min(0.08, now_pos - self._last_synth_pos))
            self._last_synth_pos = now_pos
            v_now = max(0.0, (sum(audio_values[16:46]) / 30.0) - 0.36 * (sum(audio_values[0:8]) / 8.0))
            self._vocal_ema = (self._vocal_ema * 0.96 + v_now * 0.04) if self._vocal_ema > 0.005 else v_now
            if self._vocal_ema > 0.022:
                ratio = v_now / self._vocal_ema
                if ratio < 0.58:
                    tgt_rate = 0.22
                elif ratio < 0.85:
                    tgt_rate = 0.65
                else:
                    tgt_rate = min(1.04, 0.88 + (ratio - 0.85) * 0.32)
            else:
                tgt_rate = 0.96
            if line_changed:
                self._prev_lyric_idx = idx
                line_start = lines[idx].start if (0 <= idx < len(lines)) else now_pos
                self._synth_pos = max(0.0, min(now_pos, line_start))
                self._synth_rate = min(0.75, tgt_rate)
            elif dt_s > 0.0:
                self._synth_rate += (tgt_rate - self._synth_rate) * (1.0 - math.exp(-dt_s * 8.0))
                self._synth_pos += dt_s * self._synth_rate
                err = now_pos - self._synth_pos
                if abs(err) > 0.95:
                    self._synth_pos = now_pos
                elif err > 0.0:
                    pull = 0.22 if tgt_rate < 0.55 else 0.95
                    self._synth_pos += err * (1.0 - math.exp(-dt_s * pull))
                self._synth_pos = min(self._synth_pos, now_pos)
            elif now_pos < self._synth_pos - 0.20:
                self._synth_pos = now_pos
            now_pos_render = max(0.0, self._synth_pos)
        else:
            if line_changed:
                self._prev_lyric_idx = idx
            self._synth_pos = now_pos
            self._synth_rate = 1.0
            self._last_synth_pos = now_pos
            now_pos_render = now_pos

        rom_mode = str(APP_SETTINGS.get("pill_romanize", "off") or "off")

        def _disp_txt(line: LyricLine) -> str:
            if rom_mode == "replace":
                r_txt, _ = get_line_romanization(line)
                return r_txt or line.text
            return line.text

        def next_nonempty(start_i: int) -> tuple[list[str], list[float | None]]:
            out: list[str] = []
            ts: list[float | None] = []
            for j in range(start_i, len(lines)):
                if lines[j].text:
                    out.append(_disp_txt(lines[j]))
                    ts.append(lines[j].start)
                    if len(out) == 3:
                        break
            while len(out) < 3:
                out.append("")
                ts.append(None)
            return out, ts

        def prev_nonempty(end_i: int) -> tuple[list[str], list[float | None]]:
            out: list[str] = []
            ts: list[float | None] = []
            for j in range(end_i, -1, -1):
                if lines[j].text:
                    out.append(_disp_txt(lines[j]))
                    ts.append(lines[j].start)
                    if len(out) == 2:
                        break
            while len(out) < 2:
                out.append("")
                ts.append(None)
            return [out[1], out[0]], [ts[1], ts[0]]

        upcoming, upcoming_ts = next_nonempty(max(0, idx + 1))

        if idx < 0:
            self.cur_line_times = [None, None] + upcoming_ts
            first_t = lyrics_times[0]
            progress = max(0.0, min(1.0, now_pos / max(0.5, first_t)))
            self.cur_lyric_key = ("intro", 0)
            snap = LyricFrameState(
                visible=bool(upcoming[0]),
                now_pos=now_pos,
                line_text="",
                line_words=[],
                progress=progress,
                prevs=["", ""],
                upcoming=upcoming,
                bg_text="",
                bg_words=[],
                bg_progress=0.0,
                lyric_key=self.cur_lyric_key,
                line_times=list(self.cur_line_times),
            )
            self._last_lyric_snap = snap if snap.visible else None
            return snap, paused_at

        ln = lines[idx]
        start_t = ln.start
        end_t = lines[idx + 1].start if (idx + 1 < len(lines)) else (ln.end or (start_t + 4.5))
        prevs, prevs_ts = prev_nonempty(idx - 1)
        self.cur_line_times = prevs_ts + upcoming_ts

        if not ln.text:
            if idx > 0 and (end_t - start_t) < 3.5 and prevs[1]:
                held_idx = next((j for j in range(idx - 1, -1, -1) if lines[j].text), idx - 1)
                held_prevs, held_prevs_ts = prev_nonempty(held_idx - 1)
                self.cur_line_times = held_prevs_ts + upcoming_ts
                held_ln = lines[held_idx]
                held_words = held_ln.words
                held_bg = ""
                held_bg_w: list[WordSpan] = []
                if rom_mode == "replace":
                    r_t, r_w = get_line_romanization(held_ln)
                    if r_t and r_w:
                        held_words = r_w
                elif rom_mode == "sub":
                    r_t, r_w = get_line_romanization(held_ln)
                    if r_t:
                        held_bg = r_t
                        held_bg_w = r_w
                snap = LyricFrameState(
                    visible=True,
                    now_pos=now_pos,
                    line_text=prevs[1],
                    line_words=held_words,
                    progress=1.0,
                    prevs=held_prevs,
                    upcoming=upcoming,
                    bg_text=held_bg,
                    bg_words=held_bg_w,
                    bg_progress=1.0 if held_bg else 0.0,
                    lyric_key=self.cur_lyric_key,
                    line_times=list(self.cur_line_times),
                )
                self._last_lyric_snap = snap
                return snap, paused_at
            if not upcoming[0]:
                self.cur_lyric_key = None
                self._last_lyric_snap = None
                st = _empty_frame()
                st.now_pos = now_pos
                st.upcoming = upcoming
                return st, paused_at
            progress = max(0.0, min(0.99, (now_pos - start_t) / max(0.5, end_t - start_t)))
            self.cur_lyric_key = ("inst", idx)
            snap = LyricFrameState(
                visible=True,
                now_pos=now_pos,
                line_text="",
                line_words=[],
                progress=progress,
                prevs=prevs,
                upcoming=upcoming,
                bg_text="",
                bg_words=[],
                bg_progress=0.0,
                lyric_key=self.cur_lyric_key,
                line_times=list(self.cur_line_times),
            )
            self._last_lyric_snap = snap
            return snap, paused_at

        if idx == len(lines) - 1 and now_pos > end_t + 1.2:
            self.cur_lyric_key = None
            self._last_lyric_snap = None
            st = _empty_frame()
            st.now_pos = now_pos
            st.upcoming = upcoming
            return st, paused_at

        if not lyrics_result.is_synced:
            rom_t, _ = get_line_romanization(ln) if rom_mode != "off" else ("", [])
            disp_t = (rom_t or ln.text) if rom_mode == "replace" else ln.text
            disp_bg = rom_t if (rom_mode == "sub" and rom_t) else ln.bg_text
            self.cur_lyric_key = (idx, start_t, disp_t, rom_mode)
            snap = LyricFrameState(
                visible=True,
                now_pos=now_pos,
                line_text=disp_t,
                line_words=[],
                progress=1.0,
                prevs=prevs,
                upcoming=upcoming,
                bg_text=disp_bg,
                bg_words=[],
                bg_progress=1.0 if disp_bg else 0.0,
                lyric_key=self.cur_lyric_key,
                line_times=list(self.cur_line_times),
            )
            self._last_lyric_snap = snap
            return snap, paused_at

        gap = end_t - start_t
        if idx + 1 < len(lines) and gap > 7.0:
            last_w_end = ln.words[-1].end if ln.words else (ln.end or start_t + 4.0)
            inst_start = min(end_t, last_w_end + 0.6)
            if end_t - inst_start >= 3.5 and now_pos >= inst_start:
                if not upcoming[0]:
                    self.cur_lyric_key = None
                    self._last_lyric_snap = None
                    st = _empty_frame()
                    st.now_pos = now_pos
                    st.upcoming = upcoming
                    return st, paused_at
                progress = max(0.0, min(0.99, (now_pos - inst_start) / (end_t - inst_start)))
                self.cur_lyric_key = ("inst", idx)
                snap = LyricFrameState(
                    visible=True,
                    now_pos=now_pos,
                    line_text="",
                    line_words=[],
                    progress=progress,
                    prevs=[prevs[1], ln.text],
                    upcoming=upcoming,
                    bg_text="",
                    bg_words=[],
                    bg_progress=0.0,
                    lyric_key=self.cur_lyric_key,
                    line_times=list(self.cur_line_times),
                )
                self._last_lyric_snap = snap
                return snap, paused_at

        word_pos = now_pos if ln.has_real_words else now_pos_render
        disp_text = ln.text
        disp_words = ln.words
        disp_bg = ln.bg_text
        disp_bg_words = ln.bg_words
        rom_applied_sub = False
        if rom_mode != "off":
            rom_t, rom_w = get_line_romanization(ln)
            if rom_t:
                if rom_mode == "replace":
                    disp_text = rom_t
                    if rom_w:
                        disp_words = rom_w
                elif rom_mode == "sub":
                    disp_bg = rom_t
                    disp_bg_words = rom_w
                    rom_applied_sub = True

        if disp_words:
            done_chars = 0.0
            total_chars = max(1, len(disp_text))
            for sp in disp_words:
                if word_pos >= sp.end:
                    done_chars += max(1, sp.char_end - sp.char_start)
                elif word_pos > sp.start:
                    done_chars += max(1, sp.char_end - sp.char_start) * sp.progress_at(word_pos)
                    break
                else:
                    break
            progress = max(0.0, min(1.0, done_chars / total_chars))
        else:
            progress = max(0.0, min(1.0, (word_pos - start_t) / max(0.3, end_t - start_t)))

        bg_progress = 0.0
        if disp_bg:
            if disp_bg_words:
                bg_st = disp_bg_words[0].start
                bg_en = disp_bg_words[-1].end
                bg_progress = max(0.0, min(1.0, (word_pos - bg_st) / max(0.2, bg_en - bg_st)))
            elif rom_applied_sub:
                bg_progress = progress
            else:
                bg_progress = max(0.0, min(1.0, (progress - 0.65) / 0.35))

        self.cur_lyric_key = (idx, start_t, disp_text, rom_mode)
        snap = LyricFrameState(
            visible=True,
            now_pos=word_pos,
            line_text=disp_text,
            line_words=disp_words,
            progress=progress,
            prevs=prevs,
            upcoming=upcoming,
            bg_text=disp_bg,
            bg_words=disp_bg_words,
            bg_progress=bg_progress,
            lyric_key=self.cur_lyric_key,
            line_times=list(self.cur_line_times),
        )
        self._last_lyric_snap = snap
        return snap, paused_at
