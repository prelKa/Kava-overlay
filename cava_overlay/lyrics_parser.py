from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Iterable

from .lyrics_models import LyricLine, WordSpan

LRC_LINE_RE = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\](.*)")
WORD_TAG_RE = re.compile(r"<(\d+):(\d+(?:\.\d+)?)>")
CLEAN_TITLE_RE = re.compile(r"\s*[\(\[].*?[\)\]]|\s*-\s*(remaster|slowed|reverb|live|edit|mix).*$", re.I)
VOWEL_GROUP_RE = re.compile(r"[aeiouyаеёиоуыэюя]+", re.I)
CJK_KANA_RE = re.compile(r"[\u3040-\u30ff\uac00-\ud7af]")
CJK_HAN_RE = re.compile(r"[\u4e00-\u9fff]")
BG_PAREN_RE = re.compile(r"^(.{4,}?)\s*\(([^()]{2,90})\)\s*$")
INST_ONLY_RE = re.compile(r"^[•·.…♪🎵🎶\s\-–—~]+$")
VARIANT_TAG_RE = re.compile(
    r"\b(mixed|remix|live|acoustic|sped\s*up|slowed|reverb|nightcore|edit|instrumental|karaoke)\b",
    re.I,
)
SPEED_MODS = frozenset({"slowed", "sped up", "nightcore"})

_RU_TRANSLIT = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "",
    "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
})


def count_syllables(word: str) -> float:
    syl = len(VOWEL_GROUP_RE.findall(word))
    if syl > 0:
        return float(syl)
    cjk_kana = len(CJK_KANA_RE.findall(word))
    cjk_han = len(CJK_HAN_RE.findall(word))
    if cjk_kana or cjk_han:
        return max(1.0, cjk_kana * 1.0 + cjk_han * 1.5)
    alnum = re.sub(r"[^\wа-яА-ЯёЁ]", "", word)
    return 0.45 if len(alnum) <= 2 else max(1.0, len(alnum) * 0.35)


def build_word_weights(text: str) -> list[tuple[str, int, int, float]]:
    out: list[tuple[str, int, int, float]] = []
    for m in re.finditer(r"\S+", text):
        tok = m.group(0)
        syl = count_syllables(tok)
        chars = len(re.sub(r"[^\wа-яА-ЯёЁ]", "", tok))
        pause = 0.0
        if tok.endswith((",", "、", ";", ":")):
            pause = 0.75
        elif tok.endswith((".", "。", "!", "！", "?", "？", "—", "-")):
            pause = 1.05
        out.append((tok, m.start(), m.end(), syl + chars * 0.10 + 0.25 + pause))
    return out


def line_sing_duration(gap: float, text: str, sec_per_unit: float | None = None) -> float:
    usable = max(0.35, gap - 0.08)
    weights = build_word_weights(text)
    total_w = sum(w for _, _, _, w in weights)
    if sec_per_unit is not None and total_w > 0:
        est = max(0.65, total_w * sec_per_unit)
        return min(usable * 0.94, est)
    if gap <= 7.0:
        if total_w > 0:
            est_cap = max(1.4, total_w * 0.52)
            return min(usable * 0.94, est_cap)
        return max(0.35, usable * 0.94)
    tokens = text.split()
    syls = sum(count_syllables(w) for w in tokens)
    pauses = sum(1 for w in tokens if w.endswith((",", "、", ";", ":", ".", "。", "!", "！", "?", "？", "—", "-")))
    est_sing = max(2.8, syls * 0.42 + pauses * 0.30)
    return min(usable * 0.90, est_sing)


def estimate_track_pace(lines: Iterable[LyricLine]) -> float | None:
    line_list = list(lines)
    rates: list[float] = []
    for i, ln in enumerate(line_list):
        if not ln.text or i + 1 >= len(line_list):
            continue
        gap = line_list[i + 1].start - ln.start
        if not (1.0 <= gap <= 8.0):
            continue
        weights = build_word_weights(ln.text)
        total_w = sum(w for _, _, _, w in weights)
        if total_w >= 4.0:
            rates.append((gap * 0.92) / total_w)
    if len(rates) < 4:
        return None
    rates.sort()
    med = rates[len(rates) // 2]
    return max(0.14, min(0.48, med))


def synthesize_words_for_line(
    text: str,
    start: float,
    end: float,
    sec_per_unit: float | None = None,
) -> list[WordSpan]:
    if not text:
        return []
    weights = build_word_weights(text)
    if not weights:
        return []
    gap = max(0.3, end - start)
    sing_dur = line_sing_duration(gap, text, sec_per_unit=sec_per_unit)
    total_w = sum(w for _, _, _, w in weights) or 1.0
    spans: list[WordSpan] = []
    cur_t = start
    for tok, cs, ce, w in weights:
        wd = sing_dur * (w / total_w)
        spans.append(WordSpan(start=cur_t, end=cur_t + max(0.05, wd), text=tok, char_start=cs, char_end=ce))
        cur_t += wd
    return spans


def split_bg_vocal(text: str) -> tuple[str, str]:
    m = BG_PAREN_RE.match(text)
    if m:
        return m.group(1).strip(), f"({m.group(2).strip()})"
    return text, ""


def anchor_spans_to_text(raw_spans: list[tuple[float, float, str]], full_text: str) -> list[WordSpan]:
    if not raw_spans or not full_text:
        return []
    out: list[WordSpan] = []
    cursor = 0
    n_txt = len(full_text)
    for st, en, seg in raw_spans:
        if not seg:
            continue
        stripped = seg.strip()
        if not stripped:
            idx = full_text.find(seg, cursor)
            if idx != -1:
                cursor = idx + len(seg)
            continue
        idx = full_text.find(stripped, cursor)
        if idx == -1:
            idx = min(cursor, max(0, n_txt - 1))
            end_idx = min(n_txt, idx + len(stripped))
        else:
            end_idx = idx + len(stripped)
            cursor = end_idx
        wt = float(st)
        we = max(wt + 0.04, float(en))
        out.append(WordSpan(start=wt, end=we, text=stripped, char_start=idx, char_end=end_idx))
    return out


def smooth_word_durations(lines: list[LyricLine]) -> None:
    for i, ln in enumerate(lines):
        if not ln.text or not ln.words or ln.is_synthetic_words:
            continue
        next_st = lines[i + 1].start if (i + 1 < len(lines)) else None
        words = ln.words
        n = len(words)
        # Rebalance zero/tiny adjacent syllable spans (e.g. "nev" 0.04s + "er" 0.43s) inside the same word
        for j in range(n - 1):
            cur_w, nxt_w = words[j], words[j + 1]
            cur_d = cur_w.end - cur_w.start
            nxt_d = nxt_w.end - nxt_w.start
            same_word = (cur_w.char_end == nxt_w.char_start)
            if same_word and cur_d < 0.09 and nxt_d > 0.22 and abs(cur_w.end - nxt_w.start) <= 0.02:
                shift = min(0.10, nxt_d - 0.14)
                if shift > 0.01:
                    new_split = cur_w.end + shift
                    words[j] = WordSpan(cur_w.start, new_split, cur_w.text, cur_w.char_start, cur_w.char_end)
                    words[j + 1] = WordSpan(new_split, nxt_w.end, nxt_w.text, nxt_w.char_start, nxt_w.char_end)

        # Extend clipped final word into trailing pause so line endings don't blink/rush
        last = words[-1]
        last_d = last.end - last.start
        target_min = max(0.28, min(0.58, len(last.text.strip()) * 0.08 + 0.12))
        if last_d < target_min:
            ceiling = (next_st - 0.10) if next_st is not None else (last.start + target_min)
            # If the next line is a separate non-empty line far away, or an instrumental break, allow extending
            if i + 1 < len(lines) and not lines[i + 1].text:
                if i + 2 < len(lines):
                    ceiling = lines[i + 2].start - 0.20
                else:
                    ceiling = last.start + target_min
            new_end = min(ceiling, last.start + target_min)
            if new_end > last.end + 0.02:
                words[-1] = WordSpan(last.start, new_end, last.text, last.char_start, last.char_end)
                ln.end = max(ln.end or 0.0, new_end)
                if i + 1 < len(lines) and not lines[i + 1].text and lines[i + 1].start < new_end + 0.10:
                    nxt_brk = lines[i + 1]
                    nxt_brk.start = new_end + 0.10
                    if nxt_brk.end is not None and nxt_brk.end < nxt_brk.start + 0.10:
                        nxt_brk.end = nxt_brk.start + 0.10


def strip_corrupted_repeats(lines: list[LyricLine]) -> list[LyricLine]:
    if len(lines) < 3:
        return lines

    def _raw_dur(ln: LyricLine) -> float | None:
        if ln.words:
            return ln.words[-1].end - ln.words[0].start
        if ln.end is not None:
            return ln.end - ln.start
        return None

    drop: set[int] = set()
    i = 0
    n = len(lines)
    while i < n:
        txt = (lines[i].text or "").strip()
        if not txt or len(txt.split()) != 1:
            i += 1
            continue
        key = norm_text(txt)
        if not key:
            i += 1
            continue
        run_idxs = [i]
        j = i + 1
        while j < n:
            t_j = (lines[j].text or "").strip()
            if not t_j:
                j += 1
                continue
            if len(t_j.split()) == 1 and norm_text(t_j) == key:
                run_idxs.append(j)
                j += 1
            else:
                break
        if len(run_idxs) >= 3:
            short_cnt = sum(
                1 for idx in run_idxs if (d := _raw_dur(lines[idx])) is not None and d < 0.18
            )
            if short_cnt >= 2:
                drop.update(run_idxs)
        i = run_idxs[-1] + 1

    if not drop:
        return lines
    return [ln for idx, ln in enumerate(lines) if idx not in drop]


def finalize_line_durations(lines: list[LyricLine], add_instrumental_breaks: bool = True) -> list[LyricLine]:
    if not lines:
        return []
    lines.sort(key=lambda ln: ln.start)
    lines = strip_corrupted_repeats(lines)
    pace = estimate_track_pace(lines)
    out: list[LyricLine] = []
    for i, ln in enumerate(lines):
        next_st = lines[i + 1].start if i + 1 < len(lines) else None
        if ln.end is None:
            if ln.words:
                ln.end = max(ln.start + 0.3, ln.words[-1].end)
            elif next_st is not None:
                ln.end = max(ln.start + 0.3, next_st)
            else:
                ln.end = ln.start + 4.5
        if ln.text and not ln.words:
            eff_end = next_st if (next_st is not None and next_st > ln.start) else ln.end
            ln.words = synthesize_words_for_line(ln.text, ln.start, eff_end, sec_per_unit=pace)
            ln.is_synthetic_words = True
        if ln.bg_text and not ln.bg_words:
            eff_end = next_st if (next_st is not None and next_st > ln.start) else ln.end
            bg_start = ln.words[-1].start if ln.words else ln.start + (eff_end - ln.start) * 0.55
            ln.bg_words = synthesize_words_for_line(ln.bg_text, min(bg_start, eff_end - 0.3), eff_end, sec_per_unit=pace)
        out.append(ln)
        if add_instrumental_breaks and ln.text and next_st is not None:
            line_end = ln.end
            if line_end is not None and (next_st - line_end) >= 3.6:
                out.append(LyricLine(start=line_end + 0.15, end=next_st, text=""))
    smooth_word_durations(out)
    return out


def align_lines_to_reference(
    lines: list[LyricLine],
    ref_lines: list[LyricLine],
    max_shift: float = 3.5,
    preserve_word_timing: bool = False,
) -> tuple[list[LyricLine], float, int]:
    if not lines or not ref_lines:
        return lines, 0.0, 0

    ref_norm = [(ln.start, norm_text(ln.text)) for ln in ref_lines if ln.text]
    if not ref_norm:
        return lines, 0.0, 0

    deltas: list[float] = []
    local_shift: dict[int, float] = {}
    for idx, ln in enumerate(lines):
        if not ln.text:
            continue
        nt = norm_text(ln.text)
        if len(nt) < 4:
            continue
        best_dt: float | None = None
        best_abs = 999.0
        for rt, rnt in ref_norm:
            if rnt == nt or (len(nt) >= 8 and (nt in rnt or rnt in nt)):
                dt = rt - ln.start
                if abs(dt) <= max_shift and abs(dt) < best_abs:
                    best_abs = abs(dt)
                    best_dt = dt
        if best_dt is not None:
            local_shift[idx] = best_dt
            deltas.append(best_dt)

    if len(deltas) < 3:
        return lines, 0.0, len(deltas)

    deltas.sort()
    med_dt = deltas[len(deltas) // 2]
    inliers = [d for d in deltas if abs(d - med_dt) <= 0.30]
    if len(inliers) < max(2, int(len(deltas) * 0.45)):
        return lines, 0.0, len(deltas)

    med_dt = sum(inliers) / len(inliers)
    min_global = 0.45 if preserve_word_timing else 0.08
    if abs(med_dt) < min_global:
        return lines, 0.0, len(inliers)

    aligned: list[LyricLine] = []
    prev_start = -1e9
    for idx, ln in enumerate(lines):
        if preserve_word_timing:
            shift = med_dt
        else:
            loc = local_shift.get(idx)
            shift = loc if (loc is not None and abs(loc - med_dt) <= 0.65) else med_dt
        new_st = max(0.0, ln.start + shift)
        if new_st < prev_start + 0.02:
            shift = (prev_start + 0.02) - ln.start
            new_st = prev_start + 0.02
        prev_start = new_st
        new_en = max(new_st + 0.05, ln.end + shift) if ln.end is not None else None
        sw = [
            WordSpan(max(0.0, w.start + shift), max(0.04, w.end + shift), w.text, w.char_start, w.char_end)
            for w in ln.words
        ]
        sbw = [
            WordSpan(max(0.0, w.start + shift), max(0.04, w.end + shift), w.text, w.char_start, w.char_end)
            for w in ln.bg_words
        ]
        srw = [
            WordSpan(max(0.0, w.start + shift), max(0.04, w.end + shift), w.text, w.char_start, w.char_end)
            for w in ln.roman_words
        ]
        aligned.append(
            LyricLine(
                start=new_st,
                end=new_en,
                text=ln.text,
                words=sw,
                bg_text=ln.bg_text,
                bg_words=sbw,
                is_synthetic_words=ln.is_synthetic_words,
                roman_text=ln.roman_text,
                roman_words=srw,
            )
        )
    for i in range(len(aligned) - 1):
        if aligned[i].end is not None and aligned[i].end > aligned[i + 1].start:
            aligned[i].end = max(aligned[i].start + 0.05, aligned[i + 1].start)
    smooth_word_durations(aligned)
    return aligned, med_dt, len(inliers)


def scale_lines(lines: list[LyricLine], factor: float) -> list[LyricLine]:
    if abs(factor - 1.0) <= 0.04:
        return lines
    scaled: list[LyricLine] = []
    for ln in lines:
        sw = [
            WordSpan(w.start * factor, w.end * factor, w.text, w.char_start, w.char_end)
            for w in ln.words
        ]
        sbw = [
            WordSpan(w.start * factor, w.end * factor, w.text, w.char_start, w.char_end)
            for w in ln.bg_words
        ]
        srw = [
            WordSpan(w.start * factor, w.end * factor, w.text, w.char_start, w.char_end)
            for w in ln.roman_words
        ]
        scaled.append(
            LyricLine(
                start=ln.start * factor,
                end=(ln.end * factor) if ln.end is not None else None,
                text=ln.text,
                words=sw,
                bg_text=ln.bg_text,
                bg_words=sbw,
                is_synthetic_words=ln.is_synthetic_words,
                roman_text=ln.roman_text,
                roman_words=srw,
            )
        )
    return scaled


def norm_text(s: str) -> str:
    return re.sub(r"[\W_]+", "", (s or "").lower())


def norm_lat(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower().translate(_RU_TRANSLIT))


def text_matches(target: str, candidate: str, min_sub: int = 4) -> bool:
    t_n, c_n = norm_text(target), norm_text(candidate)
    if not t_n or not c_n:
        return False
    if t_n == c_n or (len(t_n) >= min_sub and len(c_n) >= min_sub and (t_n in c_n or c_n in t_n)):
        return True
    t_l, c_l = norm_lat(target), norm_lat(candidate)
    return bool(t_l and c_l) and (t_l == c_l or (len(t_l) >= min_sub and len(c_l) >= min_sub and (t_l in c_l or c_l in t_l)))


def artist_matches(artist: str, item_artist: str) -> bool:
    if text_matches(artist, item_artist, min_sub=3):
        return True
    parts = [p.strip() for p in re.split(r"[,&/]|\b(?:feat\.?|ft\.?|x)\b", artist, flags=re.I) if p.strip()]
    return any(text_matches(p, item_artist, min_sub=3) for p in parts)


def timing_matches_reference(
    lines: Iterable[LyricLine],
    ref_lines: Iterable[LyricLine],
    max_global_offset: float = 4.0,
    max_spread: float = 2.0,
) -> bool:
    src = [ln for ln in lines if ln.text]
    ref = [(ln.start, norm_text(ln.text)) for ln in ref_lines if ln.text]
    if len(src) < 3 or len(ref) < 3:
        return True

    deltas: list[float] = []
    for ln in src:
        nt = norm_text(ln.text)
        if len(nt) < 4:
            continue
        best_dt: float | None = None
        best_abs = 1e9
        for rt, rnt in ref:
            if rnt == nt or (len(nt) >= 8 and (nt in rnt or rnt in nt)):
                dt = rt - ln.start
                if abs(dt) < best_abs:
                    best_abs = abs(dt)
                    best_dt = dt
        if best_dt is not None:
            deltas.append(best_dt)

    if len(deltas) < 3:
        return False

    deltas.sort()
    med = deltas[len(deltas) // 2]
    if abs(med) > max_global_offset:
        return False
    inliers = sum(1 for d in deltas if abs(d - med) <= max_spread)
    return inliers >= max(3, int(len(deltas) * 0.6))


def lines_text_match(a_lines: Iterable[LyricLine], b_lines: Iterable[LyricLine]) -> bool:
    def _words(lines: Iterable[LyricLine]) -> set[str]:
        out: set[str] = set()
        for idx, ln in enumerate(lines):
            if idx >= 12:
                break
            for tok in re.findall(r"[^\W_]{3,}", (ln.text or "").lower()):
                out.add(tok)
        return out

    wa, wb = _words(a_lines), _words(b_lines)
    if not wa or not wb:
        return True
    return (len(wa & wb) / max(1, min(len(wa), len(wb)))) >= 0.25


def _has_cjk_chars(text: str) -> bool:
    return bool(text and (CJK_KANA_RE.search(text) or CJK_HAN_RE.search(text)))


def _is_interleaved_bilingual_lrc(lrc_text: str) -> bool:
    pairs: list[tuple[float, bool]] = []
    for raw_line in lrc_text.splitlines():
        m = LRC_LINE_RE.match(raw_line.strip())
        if not m:
            continue
        body = WORD_TAG_RE.sub("", m.group(3)).strip()
        if not body or INST_ONLY_RE.match(body):
            continue
        t = int(m.group(1)) * 60.0 + float(m.group(2))
        pairs.append((t, _has_cjk_chars(body)))
        if len(pairs) >= 16:
            break
    if len(pairs) < 6:
        return False
    pairs.sort(key=lambda x: x[0])
    mixed_close = sum(
        1 for i in range(len(pairs) - 1)
        if abs(pairs[i + 1][0] - pairs[i][0]) <= 0.18 and pairs[i + 1][1] != pairs[i][1]
    )
    return mixed_close >= 2


def pick_lrclib_match(
    results: list[dict],
    artist: str,
    clean_title: str,
    album: str,
    duration_s: float,
    max_dur_diff: float = 8.0,
    allow_unique_dur: bool = False,
    prefer_cjk: bool | None = None,
) -> tuple[str | None, str | None]:
    want_cjk = _has_cjk_chars(clean_title) or _has_cjk_chars(artist) if prefer_cjk is None else bool(prefer_cjk)
    album_norm = norm_text(album or "")
    plain_fb: str | None = None
    best_enhanced: tuple[float, str] | None = None
    best_synced: tuple[float, str] | None = None
    unique_candidates: list[dict] = []
    title_norm = norm_text(clean_title)

    def _score_sync(item: dict, syn: str) -> float:
        score = 0.0
        item_dur = float(item.get("duration") or 0)
        if duration_s > 0 and item_dur > 0:
            score -= abs(item_dur - duration_s) * 2.5
        if album_norm and norm_text(item.get("albumName") or "") == album_norm:
            score += 12.0
        if want_cjk:
            has_cjk_body = _has_cjk_chars(syn)
            if has_cjk_body:
                score += 40.0
                if _is_interleaved_bilingual_lrc(syn):
                    score -= 18.0
            else:
                score -= 20.0
        return score

    for item in results:
        item_artist = item.get("artistName") or ""
        item_title_raw = CLEAN_TITLE_RE.sub("", item.get("trackName") or "").strip()
        item_dur = float(item.get("duration") or 0)
        title_ok = text_matches(clean_title, item_title_raw, min_sub=4)
        dur_ok = (duration_s == 0) or (abs(item_dur - duration_s) <= max_dur_diff)
        if not (title_ok and dur_ok):
            continue
        if artist_matches(artist, item_artist):
            syn = item.get("syncedLyrics")
            if syn:
                sc = _score_sync(item, syn)
                if WORD_TAG_RE.search(syn):
                    if best_enhanced is None or sc > best_enhanced[0]:
                        best_enhanced = (sc, syn)
                else:
                    if best_synced is None or sc > best_synced[0]:
                        best_synced = (sc, syn)
            elif not plain_fb and item.get("plainLyrics"):
                plain_fb = item["plainLyrics"]
        elif allow_unique_dur and duration_s > 0 and item.get("syncedLyrics"):
            if norm_text(item_title_raw) == title_norm and abs(item_dur - duration_s) <= 3:
                unique_candidates.append(item)
    if best_enhanced:
        return best_enhanced[1], None
    if best_synced:
        return best_synced[1], None
    if allow_unique_dur and unique_candidates:
        distinct_artists = {norm_lat(c.get("artistName") or "") for c in unique_candidates}
        if len(distinct_artists) == 1:
            return unique_candidates[0]["syncedLyrics"], None
    return None, plain_fb


def parse_lrc(lrc_text: str) -> tuple[list[LyricLine], bool]:
    raw_items: list[tuple[float, str, list[tuple[float, float, str]] | None, str]] = []
    has_word = False
    for raw_line in lrc_text.splitlines():
        m = LRC_LINE_RE.match(raw_line.strip())
        if not m:
            continue
        line_t = int(m.group(1)) * 60.0 + float(m.group(2))
        raw_body = m.group(3).strip()
        tags = list(WORD_TAG_RE.finditer(raw_body))
        if tags:
            has_word = True
            clean_text = WORD_TAG_RE.sub("", raw_body).strip()
            main_txt, bg_txt = split_bg_vocal(clean_text)
            if INST_ONLY_RE.match(main_txt):
                main_txt, bg_txt = "", ""
            raw_words: list[tuple[float, float, str]] = []
            for idx_t, tm in enumerate(tags):
                wt = int(tm.group(1)) * 60.0 + float(tm.group(2))
                start_pos = tm.end()
                end_pos = tags[idx_t + 1].start() if idx_t + 1 < len(tags) else len(raw_body)
                wtxt = raw_body[start_pos:end_pos]
                if not wtxt.strip():
                    continue
                if idx_t + 1 < len(tags):
                    nt = tags[idx_t + 1]
                    wend = max(wt + 0.05, int(nt.group(1)) * 60.0 + float(nt.group(2)))
                else:
                    wend = wt + max(0.25, min(1.5, len(wtxt.strip()) * 0.08 + 0.2))
                raw_words.append((wt, wend, wtxt))
            raw_items.append((line_t, main_txt, raw_words if main_txt else None, bg_txt))
        else:
            main_txt, bg_txt = split_bg_vocal(raw_body)
            if INST_ONLY_RE.match(main_txt):
                main_txt, bg_txt = "", ""
            raw_items.append((line_t, main_txt, None, bg_txt))

    raw_items.sort(key=lambda x: x[0])
    merged: list[LyricLine] = []
    for t, txt, rwords, bg in raw_items:
        if merged and txt and not merged[-1].bg_text and abs(t - merged[-1].start) <= 0.08 and merged[-1].text:
            merged[-1].bg_text = txt
            if rwords:
                merged[-1].bg_words = anchor_spans_to_text(rwords, txt)
        else:
            words = anchor_spans_to_text(rwords, txt) if (rwords and txt) else []
            merged.append(LyricLine(start=t, text=txt, words=words, bg_text=bg))
    return finalize_line_durations(merged, add_instrumental_breaks=True), has_word


def plain_to_lines(plain_text: str, duration_s: float) -> list[LyricLine]:
    raw_lines = [ln.strip() for ln in plain_text.splitlines() if ln.strip()]
    if not raw_lines:
        return []
    dur = float(duration_s) if duration_s and duration_s > 15 else max(30.0, len(raw_lines) * 3.2)
    intro = min(10.0, dur * 0.06)
    span = max(12.0, dur * 0.92 - intro)
    weights = [max(4.0, len(ln) + 6.0) for ln in raw_lines]
    total_w = sum(weights) or 1.0
    out: list[LyricLine] = []
    acc = 0.0
    for ln, w in zip(raw_lines, weights):
        t = intro + (acc / total_w) * span
        main_txt, bg_txt = split_bg_vocal(ln)
        out.append(LyricLine(start=t, text=main_txt, bg_text=bg_txt))
        acc += w
    return finalize_line_durations(out, add_instrumental_breaks=False)


def parse_ttml_time(ts: str | None) -> float | None:
    s = (ts or "").strip()
    if not s:
        return None
    try:
        parts = s.split(":")
        if len(parts) == 3:
            return float(parts[0]) * 3600.0 + float(parts[1]) * 60.0 + float(parts[2])
        if len(parts) == 2:
            return float(parts[0]) * 60.0 + float(parts[1])
        return float(s)
    except ValueError:
        return None


def parse_ttml_lyrics(ttml: str, duration_s: float = 0.0) -> tuple[list[LyricLine], bool]:
    if not ttml:
        return [], False
    try:
        root = ET.fromstring(ttml)
    except ET.ParseError:
        return [], False

    timing_attr = ""
    for k, v in root.attrib.items():
        if k.endswith("timing") or k == "timing":
            timing_attr = (v or "").lower()
            break
    is_word = timing_attr == "word"

    body = next((el for el in root.iter() if el.tag.endswith("body")), None)
    if body is None:
        return [], False
    bdur = parse_ttml_time(body.attrib.get("dur"))
    if duration_s and bdur:
        dur_f = float(duration_s)
        if bdur > dur_f + 12 or bdur < dur_f * 0.45:
            return [], False

    # Optional Apple Music / BetterLyrics <transliterations><text for="L...">
    translit_map: dict[str, tuple[str, list[tuple[float, float, str]]]] = {}
    for el in root.iter():
        if el.tag.endswith("transliteration"):
            for tel in el:
                if not tel.tag.endswith("text"):
                    continue
                fkey = tel.attrib.get("for") or ""
                if not fkey or fkey in translit_map:
                    continue
                t_parts: list[str] = []
                t_raw: list[tuple[float, float, str]] = []
                if tel.text and tel.text.strip():
                    t_parts.append(tel.text)
                sub_spans = [c for c in tel if c.tag.endswith("span")]
                if sub_spans:
                    for sp in sub_spans:
                        wt = parse_ttml_time(sp.attrib.get("begin"))
                        we = parse_ttml_time(sp.attrib.get("end"))
                        inner = sp.text or ""
                        tail = sp.tail or ""
                        if inner or tail:
                            t_parts.append(inner + tail)
                            if wt is not None and inner.strip():
                                t_raw.append((wt, max(wt + 0.04, we or (wt + 0.2)), inner))
                else:
                    plain_t = "".join(tel.itertext())
                    if plain_t.strip():
                        t_parts.append(plain_t)
                joined_t = re.sub(r"[ \t]{2,}", " ", "".join(t_parts)).strip()
                if joined_t:
                    translit_map[fkey] = (joined_t, t_raw)

    lines: list[LyricLine] = []
    for p in body.iter():
        if not p.tag.endswith("p"):
            continue
        st = parse_ttml_time(p.attrib.get("begin"))
        en = parse_ttml_time(p.attrib.get("end"))
        if st is None:
            continue
        eff_en = max(st + 0.3, en) if en is not None else st + 2.5
        pkey = ""
        for ak, av in p.attrib.items():
            if ak.endswith("key") or ak == "key":
                pkey = av or ""
                break
        rom_entry = translit_map.get(pkey) if pkey else None
        rom_txt = rom_entry[0] if rom_entry else ""
        rom_raw = rom_entry[1] if rom_entry else []

        spans = [c for c in p if c.tag.endswith("span")]
        if not spans:
            raw_txt = "".join(p.itertext()).strip()
            main_txt, bg_txt = split_bg_vocal(raw_txt)
            if INST_ONLY_RE.match(main_txt):
                main_txt, bg_txt = "", ""
            if rom_txt == main_txt:
                rom_txt = ""
            rom_words = anchor_spans_to_text(rom_raw, rom_txt) if (is_word and rom_txt and rom_raw) else []
            lines.append(LyricLine(start=st, end=eff_en, text=main_txt, bg_text=bg_txt, roman_text=rom_txt, roman_words=rom_words))
            continue

        main_parts: list[str] = []
        bg_parts: list[str] = []
        main_raw: list[tuple[float, float, str]] = []
        bg_raw: list[tuple[float, float, str]] = []
        if p.text and p.text.strip():
            main_parts.append(p.text)

        for sp in spans:
            role = ""
            for ak, av in sp.attrib.items():
                if ak.endswith("role"):
                    role = (av or "").lower()
                    break
            if role == "x-bg":
                sub_spans = [sc for sc in sp if sc.tag.endswith("span")]
                if sub_spans:
                    for sc in sub_spans:
                        wt = parse_ttml_time(sc.attrib.get("begin")) or st
                        we = parse_ttml_time(sc.attrib.get("end")) or (wt + 0.2)
                        txt = (sc.text or "") + (sc.tail or "")
                        if txt:
                            bg_parts.append(txt)
                            bg_raw.append((wt, max(wt + 0.04, we), sc.text or txt))
                else:
                    txt = "".join(sp.itertext())
                    if txt.strip():
                        bg_parts.append(txt)
            else:
                wt = parse_ttml_time(sp.attrib.get("begin"))
                we = parse_ttml_time(sp.attrib.get("end"))
                inner = sp.text or ""
                tail = sp.tail or ""
                if inner or tail:
                    main_parts.append(inner + tail)
                    if wt is not None and inner.strip():
                        main_raw.append((wt, max(wt + 0.04, we or (wt + 0.2)), inner))

        full_main = re.sub(r"[ \t]{2,}", " ", "".join(main_parts)).strip()
        bg_txt = re.sub(r"[ \t]{2,}", " ", "".join(bg_parts)).strip()
        if bg_txt and not (bg_txt.startswith("(") and bg_txt.endswith(")")):
            bg_txt = f"({bg_txt})"
        if not bg_txt:
            full_main, bg_txt = split_bg_vocal(full_main)
        if INST_ONLY_RE.match(full_main):
            full_main, bg_txt = "", ""

        words = anchor_spans_to_text(main_raw, full_main) if (is_word and main_raw and full_main) else []
        bg_words = anchor_spans_to_text(bg_raw, bg_txt) if (is_word and bg_raw and bg_txt) else []
        if rom_txt == full_main:
            rom_txt = ""
        rom_words = anchor_spans_to_text(rom_raw, rom_txt) if (is_word and rom_txt and rom_raw) else []
        if words:
            eff_en = max(eff_en, words[-1].end)
        lines.append(
            LyricLine(
                start=st,
                end=eff_en,
                text=full_main,
                words=words,
                bg_text=bg_txt,
                bg_words=bg_words,
                roman_text=rom_txt,
                roman_words=rom_words,
            )
        )

    if not lines:
        return [], False
    has_word = is_word or any(ln.has_real_words for ln in lines)
    return finalize_line_durations(lines, add_instrumental_breaks=True), has_word
