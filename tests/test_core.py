import os
import unittest

from cava_overlay.audio import AudioCapture
from cava_overlay.config import APP_SETTINGS, replace_settings
from cava_overlay.equalizer import compute_eq_geometry
from cava_overlay.lyrics_models import LyricLine, LyricsResult, WordSpan
from cava_overlay.lyrics_sync import LyricsSyncEngine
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


if __name__ == "__main__":
    unittest.main()
