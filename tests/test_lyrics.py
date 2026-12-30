import time
import unittest
from unittest.mock import patch

from cava_overlay.config import APP_SETTINGS
from cava_overlay.lyrics_fetcher import _meta_title_matches, fetch_synced_lyrics, is_instrumental_title
from cava_overlay.lyrics_models import LyricLine, LyricsResult, WordSpan
from cava_overlay.lyrics_parser import (
    align_lines_to_reference,
    anchor_spans_to_text,
    count_syllables,
    estimate_track_pace,
    line_sing_duration,
    parse_lrc,
    parse_ttml_lyrics,
    pick_lrclib_match,
    strip_corrupted_repeats,
    synthesize_words_for_line,
    text_matches,
    timing_matches_reference,
)


class TestLyricsParsing(unittest.TestCase):
    def test_word_span_progress(self) -> None:
        sp = WordSpan(start=1.0, end=2.0, text="hello", char_start=0, char_end=5)
        self.assertEqual(sp.progress_at(0.5), 0.0)
        self.assertAlmostEqual(sp.progress_at(1.25), 0.25)
        self.assertEqual(sp.progress_at(2.5), 1.0)

    def test_cjk_syllables(self) -> None:
        self.assertGreater(count_syllables("あいうえお"), 4.0)
        self.assertGreater(count_syllables("漢字"), 2.0)
        self.assertEqual(count_syllables("Christmas"), 2.0)

    def test_enhanced_lrc_exact_words(self) -> None:
        lrc = "[00:01.00]<00:01.00>Or <00:01.30>where <00:01.60>to <00:02.00>find <00:02.40>me"
        lines, is_word = parse_lrc(lrc)
        self.assertTrue(is_word)
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0].text, "Or where to find me")
        self.assertTrue(lines[0].has_real_words)
        self.assertEqual(len(lines[0].words), 5)
        self.assertAlmostEqual(lines[0].words[1].start, 1.30)
        self.assertAlmostEqual(lines[0].words[1].end, 1.60)
        self.assertEqual(lines[0].text[lines[0].words[1].char_start : lines[0].words[1].char_end], "where")

    def test_standard_lrc_synthesizes_words(self) -> None:
        lrc = "[00:01.00]Or where to find me\n[00:05.00]When I'm gone"
        lines, is_word = parse_lrc(lrc)
        self.assertFalse(is_word)
        self.assertTrue(lines[0].is_synthetic_words)
        self.assertGreaterEqual(len(lines[0].words), 5)
        self.assertAlmostEqual(lines[0].words[0].start, 1.0)
        self.assertLess(lines[0].words[-1].end, 5.0)

    def test_ttml_word_and_bg_parsing(self) -> None:
        ttml = (
            '<tt xmlns="http://www.w3.org/ns/ttml" xmlns:itunes="http://music.apple.com/lyric-ttml-internal" '
            'xmlns:ttm="http://www.w3.org/ns/ttml#metadata" itunes:timing="Word">'
            '<body dur="0:10.000">'
            '<p begin="1.000" end="4.000">'
            '<span begin="1.000" end="1.500">Or</span> '
            '<span begin="1.500" end="2.100">where</span> '
            '<span begin="2.100" end="2.600">to</span>'
            '<span ttm:role="x-bg"><span begin="2.700" end="3.500">oh</span></span>'
            '</p></body></tt>'
        )
        lines, is_word = parse_ttml_lyrics(ttml, duration_s=10.0)
        self.assertTrue(is_word)
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0].text, "Or where to")
        self.assertEqual(lines[0].bg_text, "(oh)")
        self.assertTrue(lines[0].has_real_words)
        self.assertEqual(len(lines[0].words), 3)
        self.assertEqual(lines[0].words[2].text, "to")
        self.assertAlmostEqual(lines[0].words[2].start, 2.1)
        self.assertAlmostEqual(lines[0].words[2].end, 2.6)

    def test_anchor_multi_syllable_word(self) -> None:
        spans = anchor_spans_to_text([(0.0, 0.2, "be"), (0.2, 0.5, "lieve ")], "believe me")
        self.assertEqual(len(spans), 2)
        self.assertEqual((spans[0].char_start, spans[0].char_end), (0, 2))
        self.assertEqual((spans[1].char_start, spans[1].char_end), (2, 7))

    def test_synthesize_words_monotonic(self) -> None:
        ws = synthesize_words_for_line("I need you now, more than you know", 10.0, 14.5)
        self.assertEqual(len(ws), 8)
        for a, b in zip(ws, ws[1:]):
            self.assertLessEqual(a.end, b.start + 1e-6)

    def test_lrclib_prefers_enhanced_lrc(self) -> None:
        results = [
            {
                "artistName": "Roar",
                "trackName": "Christmas Kids",
                "albumName": "I Can't Handle Change",
                "duration": 135,
                "syncedLyrics": "[00:01.00]Plain synced line",
            },
            {
                "artistName": "Roar",
                "trackName": "Christmas Kids",
                "albumName": "I Can't Handle Change",
                "duration": 135,
                "syncedLyrics": "[00:01.00]<00:01.00>Word <00:01.50>synced",
            },
        ]
        syn, _plain = pick_lrclib_match(results, "Roar", "Christmas Kids", "I Can't Handle Change", 135)
        self.assertIsNotNone(syn)
        self.assertIn("<00:01.00>", syn)

    def test_align_lines_to_spotify_master(self) -> None:
        tp = [
            LyricLine(start=1.0, end=3.0, text="First line here", words=[WordSpan(1.0, 2.0, "First", 0, 5)]),
            LyricLine(start=4.0, end=6.0, text="Second line now", words=[WordSpan(4.0, 5.0, "Second", 0, 6)]),
            LyricLine(start=7.0, end=9.0, text="Third line fades", words=[WordSpan(7.0, 8.0, "Third", 0, 5)]),
            LyricLine(start=10.0, end=12.0, text="Unmatched bridge", words=[WordSpan(10.0, 11.0, "Unmatched", 0, 9)]),
        ]
        ref = [
            LyricLine(start=1.6, text="First line here"),
            LyricLine(start=4.6, text="Second line now"),
            LyricLine(start=7.6, text="Third line fades"),
        ]
        aligned, shift, n_match = align_lines_to_reference(tp, ref)
        self.assertEqual(n_match, 3)
        self.assertAlmostEqual(shift, 0.6, places=2)
        self.assertAlmostEqual(aligned[0].start, 1.6, places=2)
        self.assertAlmostEqual(aligned[0].words[0].start, 1.6, places=2)
        self.assertAlmostEqual(aligned[3].start, 10.6, places=2)

    def test_word_timing_not_perturbed_by_small_spotify_jitter(self) -> None:
        tp = [
            LyricLine(start=1.00, end=3.0, text="First line here", words=[WordSpan(1.00, 2.0, "First", 0, 5)]),
            LyricLine(start=4.00, end=6.0, text="Second line now", words=[WordSpan(4.00, 5.0, "Second", 0, 6)]),
            LyricLine(start=7.00, end=9.0, text="Third line fades", words=[WordSpan(7.00, 8.0, "Third", 0, 5)]),
        ]
        ref = [
            LyricLine(start=1.15, text="First line here"),
            LyricLine(start=4.15, text="Second line now"),
            LyricLine(start=7.15, text="Third line fades"),
        ]
        aligned, shift, _n = align_lines_to_reference(tp, ref, preserve_word_timing=True)
        self.assertIs(aligned, tp)
        self.assertEqual(shift, 0.0)

    def test_short_line_not_stretched_across_long_gap(self) -> None:
        lines = [
            LyricLine(start=0.0, text="One two three four five six seven"),
            LyricLine(start=3.0, text="Alpha beta gamma delta epsilon"),
            LyricLine(start=6.0, text="Another medium vocal line here"),
            LyricLine(start=9.0, text="And one more normal line today"),
            LyricLine(start=12.0, text="Yes"),
            LyricLine(start=18.0, text="Done"),
        ]
        pace = estimate_track_pace(lines)
        self.assertIsNotNone(pace)
        short_dur = line_sing_duration(6.0, "Yes", sec_per_unit=pace)
        self.assertLess(short_dur, 2.0)

    def test_ttml_allows_instrumental_outro(self) -> None:
        ttml = (
            '<tt xmlns="http://www.w3.org/ns/ttml" xmlns:itunes="http://music.apple.com/lyric-ttml-internal" itunes:timing="Word">'
            '<body dur="1:58.995">'
            '<p begin="10.000" end="13.000"><span begin="10.000" end="11.500">East</span> <span begin="11.500" end="13.000">Coast</span></p>'
            '</body></tt>'
        )
        lines, is_word = parse_ttml_lyrics(ttml, duration_s=151.0)
        self.assertTrue(is_word)
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0].text, "East Coast")

    def test_clipped_final_word_is_smoothed(self) -> None:
        ttml = (
            '<tt xmlns="http://www.w3.org/ns/ttml" xmlns:itunes="http://music.apple.com/lyric-ttml-internal" itunes:timing="Word">'
            '<body dur="1:30.000">'
            '<p begin="74.930" end="78.090">'
            '<span begin="77.610" end="78.050">East</span> '
            '<span begin="78.050" end="78.090">Coast</span>'
            '</p>'
            '<p begin="78.800" end="81.000"><span begin="78.800" end="79.400">Next</span></p>'
            '</body></tt>'
        )
        lines, is_word = parse_ttml_lyrics(ttml, duration_s=90.0)
        self.assertTrue(is_word)
        coast = lines[0].words[-1]
        self.assertGreater(coast.end - coast.start, 0.35)
        self.assertLessEqual(coast.end, 78.71)

    def test_timing_validator_rejects_broken_timestamps(self) -> None:
        broken = [
            LyricLine(start=0.40, text="I'mma kill this fool"),
            LyricLine(start=1.67, text="I'mma kill this"),
            LyricLine(start=2.21, text="All I wanted to do"),
            LyricLine(start=3.02, text="Was sit and think about you"),
        ]
        spotify = [
            LyricLine(start=17.60, text="I'mma kill this fool"),
            LyricLine(start=54.51, text="I'mma kill this"),
            LyricLine(start=56.04, text="All I wanted to do"),
            LyricLine(start=58.10, text="Was sit and think about you"),
        ]
        self.assertFalse(timing_matches_reference(broken, spotify))
        good = [
            LyricLine(start=17.75, text="I'mma kill this fool"),
            LyricLine(start=54.66, text="I'mma kill this"),
            LyricLine(start=56.19, text="All I wanted to do"),
            LyricLine(start=58.25, text="Was sit and think about you"),
        ]
        self.assertTrue(timing_matches_reference(good, spotify))

    def test_strip_corrupted_single_word_repeats(self) -> None:
        noisy = [
            LyricLine(start=56.7, end=65.7, text="Time doesn't really exist"),
            LyricLine(start=67.14, end=67.26, text="Time", words=[WordSpan(67.14, 67.26, "Time", 0, 4)]),
            LyricLine(start=68.69, end=68.73, text="Time", words=[WordSpan(68.69, 68.73, "Time", 0, 4)]),
            LyricLine(start=70.19, end=70.28, text="Time", words=[WordSpan(70.19, 70.28, "Time", 0, 4)]),
            LyricLine(start=70.53, end=73.26, text="Time", words=[WordSpan(70.53, 73.26, "Time", 0, 4)]),
        ]
        cleaned = strip_corrupted_repeats(noisy)
        self.assertEqual([ln.text for ln in cleaned], ["Time doesn't really exist"])

        legit = [
            LyricLine(start=1.0, end=1.6, text="Stay", words=[WordSpan(1.0, 1.6, "Stay", 0, 4)]),
            LyricLine(start=2.0, end=2.6, text="Stay", words=[WordSpan(2.0, 2.6, "Stay", 0, 4)]),
            LyricLine(start=3.0, end=3.6, text="Stay", words=[WordSpan(3.0, 3.6, "Stay", 0, 4)]),
        ]
        self.assertEqual(len(strip_corrupted_repeats(legit)), 3)

    def test_instrumental_title_detection(self) -> None:
        self.assertFalse(is_instrumental_title("Karaoke Queen"))
        self.assertFalse(is_instrumental_title("Minus One"))
        self.assertFalse(is_instrumental_title("Normal"))
        self.assertTrue(is_instrumental_title("Children (Instrumental)"))
        self.assertTrue(is_instrumental_title("Track [Karaoke Version]"))
        self.assertTrue(is_instrumental_title("Track - Off Vocal"))
        self.assertTrue(is_instrumental_title("Track - Inst."))
        self.assertTrue(is_instrumental_title("Track (Inst. Ver.)"))

    def test_meta_title_matches(self) -> None:
        self.assertFalse(_meta_title_matches("i hate u so much", "i hate u so much was a lie"))
        self.assertFalse(_meta_title_matches("Stay", "Stay Away"))
        self.assertTrue(_meta_title_matches("Mrs Magic (Strings Version)", "Mrs. Magic (Strings Version)"))
        self.assertTrue(_meta_title_matches("Children - Dream Version", "Children"))
        self.assertFalse(_meta_title_matches("スライド", "スピカ"))
        self.assertTrue(_meta_title_matches("スライド.", "スライド"))
        self.assertTrue(text_matches("スライド.", "スライド"))
        self.assertFalse(text_matches("スライド.", "オルガン。"))

    def test_word_sync_toggle_disables_spicy_and_word_lrc(self) -> None:
        old_val = APP_SETTINGS.get("use_lyricsplus", True)
        APP_SETTINGS["use_lyricsplus"] = False
        word_lrc = LyricsResult(
            lines=[LyricLine(start=1.0, end=3.0, text="Hello world", words=[WordSpan(1.0, 2.0, "Hello", 0, 5)])],
            is_synced=True,
            is_word_synced=True,
            source="lrclib-word",
        )
        try:
            with (
                patch("cava_overlay.lyrics_fetcher._get_spicy_api_key", return_value="fake-key"),
                patch("cava_overlay.lyrics_fetcher.fetch_spotify_official_lyrics", return_value=None),
                patch("cava_overlay.lyrics_fetcher.fetch_spicy_lyrics") as m_spicy,
                patch("cava_overlay.lyrics_fetcher.fetch_betterlyrics") as m_bl,
                patch("cava_overlay.lyrics_fetcher.fetch_lyricsplus") as m_lp,
                patch("cava_overlay.lyrics_fetcher.fetch_lrclib", return_value=(word_lrc, None)),
            ):
                res = fetch_synced_lyrics("Artist", "Song", "", 120.0, "spotify:track:1234567890123456789012")
            m_spicy.assert_not_called()
            m_bl.assert_not_called()
            m_lp.assert_not_called()
            self.assertFalse(res.is_word_synced)
            self.assertEqual(res.source, "lrclib-line")
        finally:
            APP_SETTINGS["use_lyricsplus"] = old_val

    def test_early_return_on_fast_word_sync(self) -> None:
        old_val = APP_SETTINGS.get("use_lyricsplus", True)
        APP_SETTINGS["use_lyricsplus"] = True
        fast_lines = [
            LyricLine(
                start=float(i * 3 + 1),
                end=float(i * 3 + 3),
                text=f"Line number {i}",
                words=[WordSpan(float(i * 3 + 1), float(i * 3 + 2), "Line", 0, 4)],
            )
            for i in range(8)
        ]
        fast_res = LyricsResult(lines=fast_lines, is_synced=True, is_word_synced=True, source="betterlyrics-word")

        def slow_lrclib(*_args, **_kwargs):
            time.sleep(0.9)
            return None, None

        try:
            t0 = time.monotonic()
            with (
                patch("cava_overlay.lyrics_fetcher._get_spicy_api_key", return_value=""),
                patch("cava_overlay.lyrics_fetcher._get_spotify_sp_dc", return_value=""),
                patch("cava_overlay.lyrics_fetcher.fetch_betterlyrics", return_value=fast_res),
                patch("cava_overlay.lyrics_fetcher.fetch_lyricsplus", return_value=None),
                patch("cava_overlay.lyrics_fetcher.fetch_lrclib", side_effect=slow_lrclib),
            ):
                res = fetch_synced_lyrics("Artist", "Song", "", 60.0)
            elapsed = time.monotonic() - t0
            self.assertEqual(res.source, "betterlyrics-word")
            self.assertLess(elapsed, 0.45)
        finally:
            APP_SETTINGS["use_lyricsplus"] = old_val

    def test_lrclib_rejects_plain_when_matching_instrumental_exists(self) -> None:
        from cava_overlay.lyrics_fetcher import fetch_lrclib

        exact_fake = {
            "artistName": "Medasin",
            "trackName": "magic",
            "duration": 357.0,
            "instrumental": False,
            "syncedLyrics": None,
            "plainLyrics": "Fake basque spam lyrics",
        }
        search_res = [
            exact_fake,
            {
                "artistName": "Medasin - Topic",
                "trackName": "magic",
                "duration": 357.0,
                "instrumental": True,
                "syncedLyrics": None,
                "plainLyrics": "",
            },
        ]
        with patch("cava_overlay.lyrics_fetcher._http_get_json", side_effect=[exact_fake, search_res]):
            res, plain = fetch_lrclib("Medasin", "magic", "", 357.0)
        self.assertIsNone(plain)
        self.assertIsNotNone(res)
        self.assertEqual(res.source, "instrumental")
        self.assertEqual(res.lines, [])

    def test_extract_spotify_id_and_player_hint(self) -> None:
        from cava_overlay.lyrics_fetcher import _extract_spotify_id
        from cava_overlay.mpris import (
            is_browser_player,
            is_non_music_video_url,
            normalize_mpris_artist_title,
            normalize_player_hint,
        )

        self.assertEqual(_extract_spotify_id("/com/spotify/track/0zDfpVJpkzj9LTX3RGbG7W"), "0zDfpVJpkzj9LTX3RGbG7W")
        self.assertEqual(_extract_spotify_id("spotify:track:1234567890123456789012"), "1234567890123456789012")
        self.assertEqual(_extract_spotify_id("/org/mpris/MediaPlayer2/TrackList/Track123456789012345678"), "")
        self.assertEqual(normalize_player_hint("org.mpris.MediaPlayer2.spotify"), "spotify")
        self.assertEqual(normalize_player_hint("org.mpris.MediaPlayer2.chromium.instance12345"), "chromium")
        self.assertEqual(normalize_player_hint("org.mpris.MediaPlayer2.mpv"), "mpv")
        self.assertTrue(is_browser_player("firefox"))
        self.assertFalse(is_browser_player("spotify"))
        self.assertTrue(is_non_music_video_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ"))
        self.assertTrue(is_non_music_video_url("https://youtu.be/dQw4w9WgXcQ"))
        self.assertFalse(is_non_music_video_url("https://music.youtube.com/watch?v=RrtiLRRLlAM"))
        self.assertFalse(is_non_music_video_url("https://open.spotify.com/track/0zDfpVJpkzj9LTX3RGbG7W"))
        self.assertEqual(
            normalize_mpris_artist_title("HAUNTED MOUND OFFICIAL ", "SEMATARY - SLAUGHTER HOUSE", "/org/mpris/MediaPlayer2/firefox"),
            ("SEMATARY", "SLAUGHTER HOUSE"),
        )
        self.assertEqual(
            normalize_mpris_artist_title("Channel", "Artist — Song (Official Video)", "/org/mpris/MediaPlayer2/firefox"),
            ("Artist", "Song"),
        )
        # Spotify track names with hyphens must never be split
        self.assertEqual(
            normalize_mpris_artist_title("Птицу ЕМЪ", "Он - Чужой, Он – Плохой", "/com/spotify/track/1234567890123456789012"),
            ("Птицу ЕМЪ", "Он - Чужой, Он – Плохой"),
        )

    def test_early_return_on_line_sync(self) -> None:
        old_val = APP_SETTINGS.get("use_lyricsplus", True)
        APP_SETTINGS["use_lyricsplus"] = True
        line_res = LyricsResult(
            lines=[LyricLine(start=float(i * 3 + 1), end=float(i * 3 + 3), text=f"Line {i}") for i in range(6)],
            is_synced=True,
            is_word_synced=False,
            source="betterlyrics-line",
        )

        def hanging(*_args, **_kwargs):
            time.sleep(3.2)
            return None

        try:
            t0 = time.monotonic()
            with (
                patch("cava_overlay.lyrics_fetcher._get_spicy_api_key", return_value=""),
                patch("cava_overlay.lyrics_fetcher._get_spotify_sp_dc", return_value=""),
                patch("cava_overlay.lyrics_fetcher.fetch_betterlyrics", return_value=line_res),
                patch("cava_overlay.lyrics_fetcher.fetch_lyricsplus", side_effect=hanging),
                patch("cava_overlay.lyrics_fetcher.fetch_lrclib", side_effect=lambda *_a, **_k: (hanging(), None)),
            ):
                res = fetch_synced_lyrics("Artist", "Song", "", 60.0)
            elapsed = time.monotonic() - t0
            self.assertEqual(res.source, "betterlyrics-line")
            self.assertLess(elapsed, 2.2)
        finally:
            APP_SETTINGS["use_lyricsplus"] = old_val

    def test_pick_lrclib_prefers_native_cjk_over_romaji(self) -> None:
        results = [
            {
                "artistName": "Plastic Tree",
                "trackName": "スライド.",
                "albumName": "Single Collection",
                "duration": 261,
                "syncedLyrics": "[00:17.23] Miruku wo nonde furafura no boku wa",
            },
            {
                "artistName": "Plastic Tree",
                "trackName": "スライド.",
                "albumName": "Single Collection",
                "duration": 261,
                "syncedLyrics": "[00:17.48] ミルクを飲んでフラフラの僕は",
            },
        ]
        syn, _ = pick_lrclib_match(results, "Plastic Tree", "スライド.", "Single Collection", 261)
        self.assertIsNotNone(syn)
        self.assertIn("ミルクを飲んで", syn)


if __name__ == "__main__":
    unittest.main()
