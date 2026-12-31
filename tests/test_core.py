import os
import unittest

from unittest.mock import patch

from cava_overlay.audio import AudioCapture
from cava_overlay.config import APP_SETTINGS, get_track_sync_offset_ms, replace_settings, set_track_sync_offset_ms
from cava_overlay.equalizer import compute_eq_geometry
from cava_overlay.lyrics_models import LyricLine, LyricsResult, WordSpan
from cava_overlay.lyrics_parser import parse_ttml_lyrics
from cava_overlay.lyrics_sync import LyricsSyncEngine
from cava_overlay.romanize import romanize_text
from cava_overlay.themes import PILL_STYLE_KEYS, PILL_STYLE_PRESETS
from cava_overlay.ui_cairo import pill_ink_colors


class TestCoreRefactor(unittest.TestCase):
    def test_pill_styles_and_presets_consistent(self) -> None:
        for style in PILL_STYLE_KEYS:
            self.assertIn(style, PILL_STYLE_PRESETS)
            fg, dark, custom_fg = pill_ink_colors(style, 0.0)
            self.assertEqual(len(fg), 3)
            self.assertIsInstance(dark, bool)
            if style != "custom":
                self.assertIsNone(custom_fg)
            else:
                self.assertIsNotNone(custom_fg)

    def test_compute_eq_geometry_all_edges(self) -> None:
        x, y, w, h, tm, bm, lm, rm = compute_eq_geometry(1920, 1080, "bottom", 200, 0.5, 0.5, 10)
        self.assertEqual((w, h), (960, 200))
        self.assertEqual(y, 1080 - 200 - 10)
        self.assertEqual(lm, 480)
        self.assertEqual(rm, 480)
        self.assertEqual(bm, 10)
        self.assertEqual(tm, 0)

        x, y, w, h, tm, bm, lm, rm = compute_eq_geometry(1920, 1080, "left", 180, 0.5, 0.5, 12)
        self.assertEqual((w, h), (180, 540))
        self.assertEqual(x, 12)
        self.assertEqual(lm, 12)
        self.assertEqual(tm, 270)
        self.assertEqual(bm, 270)

    def test_audio_capture_partial_pipe_framing(self) -> None:
        cap = AudioCapture(bars=4)
        r_fd, w_fd = os.pipe()
        os.set_blocking(r_fd, False)

        class _FakeProc:
            def __init__(self, fd: int) -> None:
                self.stdout = os.fdopen(fd, "rb", buffering=0)

            def poll(self):
                return None

            def terminate(self) -> None:
                pass

            def wait(self, timeout=None) -> int:
                return 0

        cap.proc = _FakeProc(r_fd)  # type: ignore[assignment]
        try:
            # Write half of frame 1 (2 bytes of 4)
            os.write(w_fd, bytes([51, 102]))
            self.assertFalse(cap.read_latest())
            # Write remaining 2 bytes of frame 1 + full frame 2 + 1 byte of frame 3
            os.write(w_fd, bytes([153, 204, 255, 0, 128, 64, 99]))
            self.assertTrue(cap.read_latest())
            self.assertAlmostEqual(cap.values[0], 1.0, places=3)
            self.assertAlmostEqual(cap.values[1], 0.0, places=3)
            self.assertAlmostEqual(cap.values[2], 128 / 255.0, places=3)
            self.assertAlmostEqual(cap.values[3], 64 / 255.0, places=3)
            # Finish frame 3 (3 bytes remaining)
            os.write(w_fd, bytes([10, 20, 30]))
            self.assertTrue(cap.read_latest())
            self.assertAlmostEqual(cap.values[0], 99 / 255.0, places=3)
            self.assertAlmostEqual(cap.values[3], 30 / 255.0, places=3)
        finally:
            try:
                os.close(w_fd)
            except OSError:
                pass
            cap.stop()

    def test_lyrics_sync_engine_resolution_and_reset(self) -> None:
        eng = LyricsSyncEngine()
        lines = [
            LyricLine(start=2.0, end=5.0, text="Hello world", words=[WordSpan(2.0, 3.0, "Hello", 0, 5), WordSpan(3.1, 4.5, "world", 6, 11)]),
            LyricLine(start=6.0, end=9.0, text="Second line"),
        ]
        res = LyricsResult(lines=lines, is_synced=True, is_word_synced=True, source="betterlyrics-word")
        times = [ln.start for ln in lines]

        frame, _ = eng.resolve_frame(
            now=100.0,
            player_pos=3.8,
            playing=True,
            lyrics_result=res,
            lyrics_times=times,
            audio_values=[0.0] * 72,
            track_label="Artist — Song",
            track_id="t1",
            track_offset_ms=0,
            bar_expanded=False,
            bar_settings_mode=False,
            bar_pointer_over=False,
            bar_interact_t=99.0,
            paused_at=None,
            lyrics_loading=False,
        )
        self.assertTrue(frame.visible)
        self.assertEqual(frame.line_text, "Hello world")
        self.assertEqual(eng._prev_lyric_idx, 0)

        eng.reset_for_track()
        self.assertEqual(eng._prev_lyric_idx, -1)
        self.assertIsNone(eng._last_lyric_snap)

    def test_auto_sync_xcorr_and_tap_offset(self) -> None:
        self.assertEqual(LyricsSyncEngine.compute_tap_offset_ms(12.40, 14.15, global_offset_ms=150), 1600)

        eng = LyricsSyncEngine()
        lines = [
            LyricLine(start=4.0, end=7.0, text="Line one singing"),
            LyricLine(start=9.0, end=12.0, text="Line two singing"),
            LyricLine(start=14.0, end=17.0, text="Line three singing"),
            LyricLine(start=19.0, end=22.0, text="Line four singing"),
        ]
        res = LyricsResult(lines=lines, is_synced=True, is_word_synced=False, source="lrclib-line")
        times = [ln.start for ln in lines]

        # Simulate vocals actually starting +0.85s earlier in player_pos than timestamps
        # (i.e. audio sings during [3.15..6.15], [8.15..11.15], [13.15..16.15], ...)
        # So expected auto_sync_offset is +0.85s.
        true_offset = 0.85
        silent_vec = [0.02] * 72
        vocal_vec = [0.05] * 16 + [0.65] * 32 + [0.10] * 24
        t = 0.5
        while t <= 20.5:
            pos_shifted = t + true_offset
            singing = any(ln.start <= pos_shifted <= (ln.end or ln.start) for ln in lines)
            eng.update_auto_sync(t, vocal_vec if singing else silent_vec, res, times, track_offset_ms=0)
            t += 0.05

        self.assertGreater(eng._auto_sync_target, 0.55)
        self.assertLess(eng._auto_sync_target, 1.15)

        # Manual track offset locks out auto-sync
        eng.update_auto_sync(21.0, vocal_vec, res, times, track_offset_ms=250)
        self.assertEqual(eng.auto_sync_offset, 0.0)

    def test_romanization_and_ttml_transliteration(self) -> None:
        self.assertEqual(romanize_text("사랑해"), "saranghae")
        self.assertEqual(romanize_text("안녕"), "annyeong")
        self.assertEqual(romanize_text("ふたつある"), "futatsuaru")
        self.assertEqual(romanize_text("スーパー"), "suupaa")
        self.assertEqual(romanize_text("やって"), "yatte")
        self.assertEqual(romanize_text("のテント"), "no tento")
        self.assertEqual(romanize_text("Already English"), "")

        ttml = """<?xml version="1.0" encoding="utf-8"?>
<tt xmlns="http://www.w3.org/ns/ttml" xmlns:itunes="http://music.apple.com/lyric-ttml-internal" itunes:timing="Word">
  <head><metadata><iTunesMetadata>
    <transliterations><transliteration xml:lang="ko-Latn">
      <text for="L1"><span begin="1.000" end="1.500">Sa</span><span begin="1.500" end="2.200">ranghae</span></text>
    </transliteration></transliterations>
  </iTunesMetadata></metadata></head>
  <body><div>
    <p begin="1.000" end="2.500" itunes:key="L1"><span begin="1.000" end="2.200">사랑해</span></p>
  </div></body>
</tt>"""
        lines, is_word = parse_ttml_lyrics(ttml)
        self.assertTrue(is_word)
        self.assertEqual(lines[0].text, "사랑해")
        self.assertEqual(lines[0].roman_text, "Saranghae")
        self.assertEqual(len(lines[0].roman_words), 2)

        saved_rom = APP_SETTINGS.get("pill_romanize")
        try:
            eng = LyricsSyncEngine()
            res = LyricsResult(lines=lines, is_synced=True, is_word_synced=True, source="betterlyrics-word")
            times = [ln.start for ln in lines]

            APP_SETTINGS["pill_romanize"] = "sub"
            f_sub, _ = eng.resolve_frame(
                now=10.0, player_pos=1.6, playing=True, lyrics_result=res, lyrics_times=times,
                audio_values=[0.0] * 72, track_label="A — B", track_id="t_rom", track_offset_ms=0,
                bar_expanded=False, bar_settings_mode=False, bar_pointer_over=False, bar_interact_t=9.0,
                paused_at=None, lyrics_loading=False,
            )
            self.assertEqual(f_sub.line_text, "사랑해")
            self.assertEqual(f_sub.bg_text, "Saranghae")

            APP_SETTINGS["pill_romanize"] = "replace"
            f_rep, _ = eng.resolve_frame(
                now=10.1, player_pos=1.6, playing=True, lyrics_result=res, lyrics_times=times,
                audio_values=[0.0] * 72, track_label="A — B", track_id="t_rom", track_offset_ms=0,
                bar_expanded=False, bar_settings_mode=False, bar_pointer_over=False, bar_interact_t=9.0,
                paused_at=None, lyrics_loading=False,
            )
            self.assertEqual(f_rep.line_text, "Saranghae")
            self.assertEqual(f_rep.bg_text, "")
        finally:
            APP_SETTINGS["pill_romanize"] = saved_rom or "off"

    def test_replace_settings_preserves_dict_identity(self) -> None:
        orig_id = id(APP_SETTINGS)
        saved = dict(APP_SETTINGS)
        try:
            APP_SETTINGS["__temp_stale__"] = 123
            new_cfg = dict(saved)
            replace_settings(new_cfg)
            self.assertEqual(id(APP_SETTINGS), orig_id)
            self.assertNotIn("__temp_stale__", APP_SETTINGS)
        finally:
            replace_settings(saved)

    def test_scoped_track_offsets_ignore_poisoned_legacy(self) -> None:
        import tempfile
        import cava_overlay.config as cfg

        with tempfile.TemporaryDirectory() as td:
            off_path = os.path.join(td, "sync_offsets.json")
            with (
                patch.object(cfg, "TRACK_OFFSETS_PATH", off_path),
                patch.object(cfg, "_track_offsets_cache", None),
            ):
                # Seed legacy poisoned giant offset (>2500ms) and small valid offset
                with open(off_path, "w", encoding="utf-8") as f:
                    f.write('{"t_bad": 7681, "t_ok": -450}')
                self.assertEqual(get_track_sync_offset_ms("t_bad", "lrclib-line"), 0)
                self.assertEqual(get_track_sync_offset_ms("t_ok", "lrclib-line"), -450)

                set_track_sync_offset_ms("t_bad", 320, source="lrclib-line")
                self.assertEqual(get_track_sync_offset_ms("t_bad", "lrclib-line"), 320)
                self.assertEqual(get_track_sync_offset_ms("t_bad", "lyricsplus-word"), 0)

    def test_auto_sync_handles_large_lrclib_shift(self) -> None:
        eng = LyricsSyncEngine()
        lines = [
            LyricLine(start=6.0, end=9.0, text="Line one singing"),
            LyricLine(start=11.0, end=14.0, text="Line two singing"),
            LyricLine(start=16.0, end=19.0, text="Line three singing"),
            LyricLine(start=21.0, end=24.0, text="Line four singing"),
        ]
        res = LyricsResult(lines=lines, is_synced=True, is_word_synced=False, source="lrclib-line")
        times = [ln.start for ln in lines]

        true_offset = 3.20
        silent_vec = [0.02] * 72
        vocal_vec = [0.05] * 16 + [0.65] * 32 + [0.10] * 24
        t = 0.5
        while t <= 22.5:
            pos_shifted = t + true_offset
            singing = any(ln.start <= pos_shifted <= (ln.end or ln.start) for ln in lines)
            eng.update_auto_sync(t, vocal_vec if singing else silent_vec, res, times, track_offset_ms=0)
            t += 0.05

        self.assertGreater(eng._auto_sync_target, 2.8)
        self.assertLess(eng._auto_sync_target, 3.6)

    def test_pause_during_waiting_break_keeps_waiting_state(self) -> None:
        eng = LyricsSyncEngine()
        lines = [
            LyricLine(start=2.0, end=5.0, text="Old lyric line"),
            LyricLine(start=6.0, end=14.0, text=""),
            LyricLine(start=14.0, end=18.0, text="Next lyric line"),
        ]
        res = LyricsResult(lines=lines, is_synced=True, is_word_synced=False, source="lrclib-line")
        times = [ln.start for ln in lines]

        # Active lyric line
        f1, p1 = eng.resolve_frame(
            now=100.0, player_pos=3.0, playing=True, lyrics_result=res, lyrics_times=times,
            audio_values=[0.0] * 72, track_label="A — B", track_id="t_wait", track_offset_ms=0,
            bar_expanded=False, bar_settings_mode=False, bar_pointer_over=False, bar_interact_t=99.0,
            paused_at=None, lyrics_loading=False,
        )
        self.assertEqual(f1.line_text, "Old lyric line")

        # Enter instrumental waiting break
        f2, p2 = eng.resolve_frame(
            now=105.0, player_pos=8.0, playing=True, lyrics_result=res, lyrics_times=times,
            audio_values=[0.0] * 72, track_label="A — B", track_id="t_wait", track_offset_ms=0,
            bar_expanded=False, bar_settings_mode=False, bar_pointer_over=False, bar_interact_t=99.0,
            paused_at=p1, lyrics_loading=False,
        )
        self.assertTrue(f2.visible)
        self.assertEqual(f2.line_text, "")

        # Pause during waiting break -> must stay in waiting dots, never resurrect old lyric line
        f3, _ = eng.resolve_frame(
            now=106.0, player_pos=8.0, playing=False, lyrics_result=res, lyrics_times=times,
            audio_values=[0.0] * 72, track_label="A — B", track_id="t_wait", track_offset_ms=0,
            bar_expanded=False, bar_settings_mode=False, bar_pointer_over=False, bar_interact_t=99.0,
            paused_at=p2, lyrics_loading=False,
        )
        self.assertTrue(f3.visible)
        self.assertEqual(f3.line_text, "")

    def test_waiting_approach_ramp_and_render(self) -> None:
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        import cava_overlay.pill as pill_mod
        from cava_overlay.config import APP_SETTINGS
        from cava_overlay.pill import LyricsBar, rounded_rect

        try:
            import cairo
        except ImportError:
            cairo = None

        dummy = SimpleNamespace(
            _line_times=[None, None, 40.0, None, None],
            now_pos=28.0,
            display_progress=0.75,
            is_playing=True,
            energy=0.45,
            mini_bars=[0.5, 0.4, 0.3, 0.2, 0.1],
            stops=[[0.3, 0.7, 1.0], [0.6, 0.5, 1.0], [1.0, 0.4, 0.8]],
            accent_rgb=[0.5, 0.7, 1.0],
            _wait_cycle_idx=0,
            settings_panel=SimpleNamespace(draw_rounded_rect=rounded_rect),
        )
        dummy._resolved_wait_style = LyricsBar._resolved_wait_style.__get__(dummy)
        dummy._resolved_wait_morph = LyricsBar._resolved_wait_morph.__get__(dummy)
        dummy._soft_ember_rgb = LyricsBar._soft_ember_rgb
        dummy._draw_ember_spark = LyricsBar._draw_ember_spark
        dummy._wait_approach_ramp = LyricsBar._wait_approach_ramp.__get__(dummy)
        dummy.waiting_shape_deltas = LyricsBar.waiting_shape_deltas.__get__(dummy)
        dummy.draw_embers = LyricsBar.draw_embers.__get__(dummy)

        # Long break with 12s still remaining -> stays calm despite p=0.75
        self.assertEqual(dummy._wait_approach_ramp(0.75), 0.0)
        # Last 1.6s before next line -> strong approach ramp
        dummy.now_pos = 38.4
        self.assertGreater(dummy._wait_approach_ramp(0.92), 0.45)
        # No timestamp (editor preview) -> follows progress ramp
        dummy._line_times = []
        self.assertGreater(dummy._wait_approach_ramp(0.90), 0.60)

        old_style = APP_SETTINGS.get("pill_wait_style")
        old_morph = APP_SETTINGS.get("pill_wait_morph")
        old_pill_cairo = pill_mod.cairo
        try:
            if cairo is not None:
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 160, 60)
                cr = cairo.Context(surf)
            else:
                pill_mod.cairo = MagicMock()
                cr = MagicMock()
            for m in ("breath", "liquid", "beat", "steady"):
                APP_SETTINGS["pill_wait_morph"] = m
                deltas = dummy.waiting_shape_deltas(1.2, 1.0)
                self.assertEqual(len(deltas), 5)
            for st in ("dots", "wave", "bars", "orb"):
                APP_SETTINGS["pill_wait_style"] = st
                dummy.draw_embers(cr, 80.0, 30.0, 1.0, dot_spread=18.0)
        finally:
            pill_mod.cairo = old_pill_cairo
            if old_style is not None:
                APP_SETTINGS["pill_wait_style"] = old_style
            if old_morph is not None:
                APP_SETTINGS["pill_wait_morph"] = old_morph


if __name__ == "__main__":
    unittest.main()
