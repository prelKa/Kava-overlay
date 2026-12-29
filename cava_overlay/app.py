from __future__ import annotations

from bisect import bisect_right
from collections import deque
import json
import math
import os
import random
import shutil
import signal
import sys
import threading
import time

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gio", "2.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GLib, Gtk, GtkLayerShell  # noqa: E402

from .config import (  # noqa: E402
    APP_SETTINGS,
    BARS,
    DEFAULT_STOPS,
    EQ_HEIGHT,
    GAP_RATIO,
    PALETTE_PATH,
    SETTINGS_PATH,
    TRANSITION_MS,
    WALLPAPER_DIR,
    get_last_written_mtime,
    get_track_sync_offset_ms,
    load_settings,
    log,
    set_track_sync_offset_ms,
    setup_logging,
    to_pastel,
)
from .ide_sync import broadcast_eq, broadcast_ide_prefs, has_ws_clients, sync_vscodium_doki_theme  # noqa: E402
from .i18n import tr  # noqa: E402
from .lyrics_fetcher import fetch_synced_lyrics
from .lyrics_models import LyricsResult  # noqa: E402
from .audio import AudioCapture
from .mpris import (  # noqa: E402
    MprisWatcher,
    is_browser_player,
    is_non_music_video_url,
    normalize_mpris_artist_title,
)
from .spotify import detect_persona_mode, fetch_track_year  # noqa: E402
from .pill import LyricsBar  # noqa: E402
from .equalizer import TopEqualizerOverlay, draw_equalizer_bars
from .layout_editor import LayoutEditor
from .transitions import draw_wallpaper_transition
from .wallpaper import (
    apply_wallpaper,
    extract_palette,
    load_cover_surface,
    make_blurred_top_surface,
    pick_matching_wallpaper,
)


def _format_source_label(source: str) -> str:
    w = tr("src_word")
    return {
        "spicy-word": f"Spicy · {w}",
        "spicy-line": "Spicy",
        "betterlyrics-word": f"BetterLyrics · {w}",
        "betterlyrics-line": "BetterLyrics",
        "lyricsplus-word": f"LyricsPlus · {w}",
        "lyricsplus-line": "LyricsPlus",
        "lrclib-word": f"LRCLIB · {w}",
        "lrclib-line": "LRCLIB",
        "lrclib-scaled": f"LRCLIB · {tr('src_tempo')}",
        "spotify-line": "Spotify",
        "lrclib-plain": tr("src_plain"),
        "spotify-plain": tr("src_plain"),
    }.get(source, "")


class CavaOverlay(Gtk.Window):
    def __init__(self, script_path: str) -> None:
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self._script_path = script_path

        self.audio = AudioCapture(BARS)
        self.smooth = [0.0] * BARS
        self.eq_vis_main = 0.0
        self.eq_vis_sec = 0.0
        self.cur_stops = [list(c) for c in DEFAULT_STOPS]
        self.target_stops = [list(c) for c in DEFAULT_STOPS]

        self.art_cache: dict = {}
        self.lyrics_cache: dict[tuple[str, int], LyricsResult] = {}
        self.year_cache: dict[str, str] = {}
        self.lyrics_result = LyricsResult(lines=[], is_synced=True)
        self.lyrics_times: list[float] = []

        self.auto_sync_offset = 0.0
        self._auto_sync_target = 0.0
        self._vocal_hist: deque[tuple[float, float]] = deque(maxlen=900)
        self._onset_bins = [0.0] * 65
        self._onset_used: set[int] = set()
        self._onset_deltas: list[float] = []
        self._onset_good_hits = 0
        self.track_sync_offset_ms = 0
        self._vocal_ema = 0.0
        self._synth_lag = 0.0
        self._synth_pos = 0.0
        self._synth_rate = 1.0
        self._last_synth_pos = 0.0
        self._paused_at: float | None = None
        self._last_lyric_snap = None
        self._lyrics_loading = False

        self.current_track_label = ""
        self.current_track_id = ""
        self.current_track_key = None
        self.current_persona_mode: str | None = None
        self.recent_wallpapers: deque[str] = deque(maxlen=40)
        self.current_wp_name = ""

        self.last_pos_poll = 0.0
        self._last_cfg_check = 0.0
        self._cfg_mtime = 0.0
        self._ws_eq_tick = 0
        self._cur_lyric_key = None
        self._cur_line_times: list[float | None] = [None, None, None, None, None]

        self.mon_w = 1920
        self.mon_h = 1080
        self.old_wp_surf = None
        self.new_wp_surf = None
        self.last_wp_surf = None
        self.trans_start = 0.0
        self.trans_active = False
        self.plasma_ready = True
        self.trans_mode = "parallax_left"
        self.trans_dir = 1.0
        self.trans_angle = -0.32
        self._need_full_redraw = True
        self._last_eq_nonzero = False
        self._prev_dirty_eq_h = 0
        self._sec_dirty_h = 0
        self._eq_tick = 0

        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.set_visual(visual)
        self.set_app_paintable(True)
        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(False)

        GtkLayerShell.init_for_window(self)
        display = Gdk.Display.get_default()
        primary_mon = None
        if display is not None and display.get_n_monitors() > 0:
            mons = [display.get_monitor(i) for i in range(display.get_n_monitors())]
            primary_mon = display.get_primary_monitor()
            if primary_mon is None:
                primary_mon = next((m for m in mons if m.is_primary()), None)
            if primary_mon is None:
                primary_mon = next((m for m in mons if m.get_geometry().x == 0 and m.get_geometry().y == 0), None)
            if primary_mon is None:
                primary_mon = max(mons, key=lambda m: m.get_geometry().width * m.get_geometry().height)
            GtkLayerShell.set_monitor(self, primary_mon)
            geom = primary_mon.get_geometry()
            self.mon_w, self.mon_h = geom.width, geom.height
        GtkLayerShell.set_layer(self, GtkLayerShell.Layer.BOTTOM)
        GtkLayerShell.set_namespace(self, "cava-overlay")
        GtkLayerShell.set_exclusive_zone(self, -1)
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.NONE)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, True)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.BOTTOM, True)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.LEFT, True)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.RIGHT, True)

        self._primary_mon = primary_mon
        self._layout_editor: LayoutEditor | None = None
        self.lyrics_bar = LyricsBar(primary_mon)
        self.lyrics_bar.parent_overlay = self
        self.lyrics_bar.show_all()

        pri_geom = primary_mon.get_geometry() if primary_mon is not None else None
        self.main_eq = (
            TopEqualizerOverlay(self, primary_mon, pri_geom, from_top=False, is_primary=True)
            if primary_mon is not None
            else None
        )
        if self.main_eq is not None:
            self.main_eq.show_all()

        self.secondary_overlays: list[TopEqualizerOverlay] = []
        if display is not None and display.get_n_monitors() > 1:
            for i in range(display.get_n_monitors()):
                mon = display.get_monitor(i)
                if mon is not None and mon != primary_mon:
                    sec = TopEqualizerOverlay(self, mon, pri_geom)
                    sec.show_all()
                    self.secondary_overlays.append(sec)
        self.lyrics_bar.has_secondary_mon = bool(self.secondary_overlays)

        self.connect("draw", self.on_draw)
        self.connect("realize", self.apply_click_through)
        self.connect("map-event", self.apply_click_through)
        self.connect("size-allocate", self.apply_click_through)
        self.connect("destroy", self.on_destroy)

        self.spotify = MprisWatcher(
            on_status=self._on_playback_status,
            on_metadata=self.update_metadata,
            on_seek=self._on_seek,
            on_vanished=self._on_spotify_vanished,
        )
        self.spotify.refresh_state()

        self._reexec_timer: int | None = None
        if display is not None:
            display.connect("monitor-added", self._schedule_reexec)
            display.connect("monitor-removed", self._schedule_reexec)
        self._tick_ms = 16
        GLib.timeout_add(self._tick_ms, self.on_tick)

    def _schedule_reexec(self, *_args) -> None:
        if self._reexec_timer is not None:
            GLib.source_remove(self._reexec_timer)
        self._reexec_timer = GLib.timeout_add(1000, self._do_reexec)

    def _do_reexec(self) -> bool:
        self._reexec_timer = None
        self.audio.stop()
        os.execv(sys.executable, [sys.executable, os.path.abspath(self._script_path)])
        return False

    def apply_click_through(self, *_args) -> bool:
        empty = cairo.Region()
        self.input_shape_combine_region(empty)
        gdk_win = self.get_window()
        if gdk_win is not None:
            gdk_win.input_shape_combine_region(empty, 0, 0)
        return False

    def _on_playback_status(self, playing: bool) -> None:
        if playing:
            self._paused_at = None
            self.audio.start()
        else:
            if self._paused_at is None:
                self._paused_at = time.monotonic()
            self.audio.values = [0.0] * BARS
        self.lyrics_bar.mark_dirty()

    def _on_seek(self, _pos_s: float) -> None:
        self._vocal_hist.clear()
        self._synth_pos = float(_pos_s)
        self._synth_rate = 1.0
        self._last_synth_pos = float(_pos_s)
        self.lyrics_bar.mark_dirty()

    def _on_spotify_vanished(self) -> None:
        self.lyrics_result = LyricsResult(lines=[], is_synced=True)
        self.lyrics_times = []
        self.current_track_label = ""
        self._paused_at = None
        self._last_lyric_snap = None
        self.audio.stop()
        self.lyrics_bar.mark_dirty()

    def media_control(self, action: str) -> None:
        self.spotify.media_control(action)

    def seek_to_sec(self, sec: float) -> None:
        self.spotify.seek_to_sec(sec)

    def apply_layout_live(self) -> None:
        GtkLayerShell.set_layer(
            self.lyrics_bar,
            GtkLayerShell.Layer.TOP if APP_SETTINGS.get("lyrics_on_top", False) else GtkLayerShell.Layer.BOTTOM,
        )
        self.lyrics_bar.apply_layout()
        if self.main_eq is not None:
            self.main_eq.apply_layout()
        for sec in self.secondary_overlays:
            sec.apply_layout()

    def _layout_monitors(self) -> list:
        mons = []
        if self._primary_mon is not None:
            mons.append(self._primary_mon)
        for sec in self.secondary_overlays:
            if sec._monitor is not None:
                mons.append(sec._monitor)
        return mons

    def open_layout_editor(self, monitor_idx: int = 0, initial_panel: str | None = None, initial_pill_tab: str | None = None, open_fonts: bool = False) -> None:
        if self._layout_editor is not None:
            return
        mons = self._layout_monitors()
        if not mons:
            return
        idx = max(0, min(len(mons) - 1, int(monitor_idx)))
        if idx == 0:
            if self.main_eq is not None:
                self.main_eq.hide()
            self.lyrics_bar.hide()
        else:
            if idx - 1 < len(self.secondary_overlays):
                self.secondary_overlays[idx - 1].hide()
        ed = LayoutEditor(self, mons[idx], monitor_idx=idx, n_monitors=len(mons))
        if initial_panel in ("themes", "pill", "eq"):
            ed._inspector_target = initial_panel
            ed._inspector_open = True
            if initial_pill_tab in ("look", "font", "sync"):
                ed._pill_tab = initial_pill_tab
            if open_fonts and initial_panel == "pill":
                ed._open_font_picker()
            ed._panel_target_xy = [(ed.mon_w - ed.PANEL_W) * 0.5, 66.0]
            ed._panel_xy = list(ed._panel_target_xy)
        self._layout_editor = ed
        self._layout_editor.show_all()

    def switch_layout_editor_monitor(self, monitor_idx: int) -> None:
        mons = self._layout_monitors()
        if not mons:
            return
        idx = max(0, min(len(mons) - 1, int(monitor_idx)))
        if self._layout_editor is not None and self._layout_editor.monitor_idx == idx:
            return
        if getattr(self, "_mon_switch_tid", None) is not None:
            GLib.source_remove(self._mon_switch_tid)

        def _do_switch() -> bool:
            self._mon_switch_tid = None
            old_idx = self._layout_editor.monitor_idx if self._layout_editor is not None else -1
            if self._layout_editor is not None:
                ed = self._layout_editor
                self._layout_editor = None
                ed.destroy()
            self.apply_layout_live()
            if old_idx == 0:
                if self.main_eq is not None:
                    self.main_eq.show_all()
                if self.lyrics_bar.target_open > 0.0:
                    self.lyrics_bar.show()
                    self.lyrics_bar.mark_dirty()
            elif 0 < old_idx <= len(self.secondary_overlays):
                self.secondary_overlays[old_idx - 1].show_all()
            self.open_layout_editor(idx)
            return False

        self._mon_switch_tid = GLib.idle_add(_do_switch)

    def close_layout_editor(self) -> None:
        if self._layout_editor is not None:
            ed = self._layout_editor
            self._layout_editor = None
            ed.destroy()
        self.apply_layout_live()
        if self.main_eq is not None:
            self.main_eq.show_all()
        for sec in self.secondary_overlays:
            sec.show_all()
        if self.lyrics_bar.target_open > 0.0:
            self.lyrics_bar.show()
            self.lyrics_bar.mark_dirty()

    def nudge_track_sync(self, delta_ms: int) -> int:
        if not self.current_track_id:
            return 0
        new_val = set_track_sync_offset_ms(self.current_track_id, self.track_sync_offset_ms + delta_ms)
        self.track_sync_offset_ms = new_val
        log.info("Per-track sync offset for %s: %+dms", self.current_track_id, new_val)
        self.lyrics_bar.mark_dirty()
        return new_val

    def update_metadata(self, meta: dict) -> None:
        art_url = meta.get("mpris:artUrl") or ""
        raw_artist = (meta.get("xesam:artist") or [""])[0]
        raw_title = meta.get("xesam:title", "")
        album = meta.get("xesam:album", "")
        length_s = int((meta.get("mpris:length") or 0) / 1_000_000)
        track_id = meta.get("mpris:trackid") or f"{raw_artist}-{raw_title}"
        is_spotify = "spotify" in str(track_id).lower()
        artist, title = normalize_mpris_artist_title(raw_artist, raw_title, track_id)
        sync_id = track_id if is_spotify else f"{artist}—{title}"
        track_key = (track_id, art_url) if is_spotify else (track_id, artist, title, art_url)
        if (not title and not artist) or (is_spotify and not art_url) or track_key == self.current_track_key:
            return
        self.current_track_key = track_key
        self.current_track_id = sync_id
        self.current_track_duration = float(length_s)
        self.track_sync_offset_ms = get_track_sync_offset_ms(sync_id)
        self.spotify.current_track_id = track_id
        self.current_persona_mode = detect_persona_mode(artist, title, album)
        base_label = f"{artist} — {title}" if artist else title
        cached_year = self.year_cache.get(sync_id)
        self.current_track_label = f"{base_label} · {cached_year}" if cached_year else base_label
        self.spotify.pos_sec = 0.0
        self.spotify.pos_updated_at = time.monotonic()
        self.spotify.poll_position()

        if sync_id not in self.year_cache:
            def year_worker() -> None:
                yr = fetch_track_year(meta, track_id)
                self.year_cache[sync_id] = yr
                if yr and self.current_track_key == track_key:
                    GLib.idle_add(self._set_track_year, track_key, base_label, yr)

            threading.Thread(target=year_worker, daemon=True, name="track-year").start()

        lyrics_key = (track_id, artist, title, length_s)
        if lyrics_key in self.lyrics_cache:
            self._lyrics_loading = False
            self.set_lyrics(self.lyrics_cache[lyrics_key])
        else:
            self._lyrics_loading = True
            self.set_lyrics(LyricsResult(lines=[], is_synced=True))

            def lyrics_worker() -> None:
                time.sleep(0.12)
                if self.current_track_key != track_key:
                    return
                res = fetch_synced_lyrics(artist, title, album, length_s, track_id=track_id)
                self.lyrics_cache[lyrics_key] = res
                if self.current_track_key == track_key:
                    def _apply(r=res) -> bool:
                        if self.current_track_key == track_key:
                            self._lyrics_loading = False
                            self.set_lyrics(r)
                        return False
                    GLib.idle_add(_apply)

            threading.Thread(target=lyrics_worker, daemon=True, name="lyrics-fetch").start()

        url_str = str(meta.get("xesam:url") or "")
        player_hint = self.spotify.active_player_hint

        def wp_worker() -> None:
            if not art_url or is_non_music_video_url(url_str):
                if not art_url:
                    GLib.idle_add(self.set_target_palette, DEFAULT_STOPS)
                return
            try:
                # Ignore brief browser hover previews before switching wallpapers or IDE themes.
                delay = 1.2 if is_browser_player(player_hint) else 0.15
                time.sleep(delay)
                if self.current_track_key != track_key:
                    return
                if is_browser_player(player_hint) and not self.spotify.playing:
                    return
                if art_url in self.art_cache:
                    raw, pastel, cover_lum = self.art_cache[art_url]
                else:
                    raw, cover_lum = extract_palette(art_url, return_luma=True)
                    pastel = [to_pastel(c) for c in raw]
                    self.art_cache[art_url] = (raw, pastel, cover_lum)
                if self.current_track_key != track_key:
                    return
                GLib.idle_add(self.set_target_palette, pastel)
                if (
                    APP_SETTINGS.get("codium_doki_sync", True)
                    or APP_SETTINGS.get("ide_wp_enabled", True)
                    or APP_SETTINGS.get("ide_sticker_enabled", True)
                ):
                    t_mode = self.current_persona_mode or APP_SETTINGS.get("wp_trans_mode", "random")
                    t_ms = int(APP_SETTINGS.get("wp_trans_ms", TRANSITION_MS))
                    sync_vscodium_doki_theme(raw, cover_lum=cover_lum, trans_mode=t_mode, trans_ms=t_ms)
                if not APP_SETTINGS.get("wp_enabled", True) or self.current_track_key != track_key:
                    return
                wp_path = pick_matching_wallpaper(raw, self.recent_wallpapers, cover_lum=cover_lum)
                if wp_path and self.current_track_key == track_key:
                    self.recent_wallpapers.append(wp_path)
                    new_surf = load_cover_surface(wp_path, self.mon_w, self.mon_h)
                    blur_surf = make_blurred_top_surface(wp_path, self.mon_w, self.mon_h)
                    if self.current_track_key == track_key:
                        GLib.idle_add(self.lyrics_bar.set_blur_surface, blur_surf, self.mon_w)
                        GLib.idle_add(self.start_wallpaper_transition, new_surf, wp_path)
            except Exception as exc:
                log.debug("Wallpaper/palette worker failed: %s", exc)
                if self.current_track_key == track_key:
                    GLib.idle_add(self.set_target_palette, DEFAULT_STOPS)

        threading.Thread(target=wp_worker, daemon=True, name="wp-worker").start()

    def _set_track_year(self, track_key, base_label: str, year: str) -> bool:
        if self.current_track_key == track_key and year:
            self.current_track_label = f"{base_label} · {year}"
            self.lyrics_bar.mark_dirty()
        return False

    def set_lyrics(self, res: LyricsResult) -> bool:
        lines = res.lines
        if lines and lines[0].start <= 3.0 and " — " in self.current_track_label:
            parts = [p.strip().lower() for p in self.current_track_label.split(" — ", 1)]
            first_l = (lines[0].text or "").strip().lower()
            if (
                len(parts) == 2
                and parts[0]
                and parts[1]
                and parts[0] in first_l
                and parts[1] in first_l
                and ("-" in first_l or "—" in first_l)
            ):
                lines = lines[1:]
        self.lyrics_result = LyricsResult(
            lines=lines,
            is_synced=res.is_synced,
            is_word_synced=res.is_word_synced,
            source=res.source,
        )
        self.lyrics_times = [ln.start for ln in lines]
        self.auto_sync_offset = 0.0
        self._auto_sync_target = 0.0
        self._vocal_hist.clear()
        self._onset_bins = [0.0] * 65
        self._onset_used.clear()
        self._onset_deltas.clear()
        self._onset_good_hits = 0
        self._vocal_ema = 0.0
        self._synth_lag = 0.0
        self._synth_pos = 0.0
        self._synth_rate = 1.0
        self._last_synth_pos = 0.0
        self._paused_at: float | None = None
        self._last_lyric_snap = None
        self.lyrics_bar.mark_dirty()
        return False

    def set_target_palette(self, pal) -> bool:
        self.target_stops = [list(c) for c in pal]
        try:
            os.makedirs(os.path.dirname(PALETTE_PATH), exist_ok=True)
            tmp = PALETTE_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.target_stops, f)
            os.replace(tmp, PALETTE_PATH)
        except OSError as exc:
            log.debug("Failed to save palette.json: %s", exc)
        return False

    def get_wallpaper_list(self) -> list[str]:
        try:
            exts = (".jpg", ".jpeg", ".png", ".webp")
            return sorted(f for f in os.listdir(WALLPAPER_DIR) if f.lower().endswith(exts))
        except OSError:
            return []

    def apply_manual_wallpaper(self, wp_path: str) -> None:
        def worker() -> None:
            try:
                new_surf = load_cover_surface(wp_path, self.mon_w, self.mon_h)
                blur_surf = make_blurred_top_surface(wp_path, self.mon_w, self.mon_h)
                GLib.idle_add(self.lyrics_bar.set_blur_surface, blur_surf, self.mon_w)
                GLib.idle_add(self.start_wallpaper_transition, new_surf, wp_path)
            except Exception as exc:
                log.warning("Failed to apply wallpaper %s: %s", wp_path, exc)

        threading.Thread(target=worker, daemon=True, name="wp-manual").start()

    def step_manual_wallpaper(self, action: str) -> None:
        files = self.get_wallpaper_list()
        if not files:
            return
        cur = self.current_wp_name
        if action == "rand":
            pool = [f for f in files if f != cur] or files
            chosen = random.choice(pool)
        else:
            delta = -1 if action == "prev" else 1
            idx = (files.index(cur) + delta) % len(files) if cur in files else 0
            chosen = files[idx]
        self.apply_manual_wallpaper(os.path.join(WALLPAPER_DIR, chosen))

    def choose_wallpaper_file(self) -> None:
        dlg = Gtk.FileChooserDialog(title=tr("choose_wallpaper"), action=Gtk.FileChooserAction.OPEN)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        flt = Gtk.FileFilter()
        flt.set_name(tr("images"))
        for pat in ("*.png", "*.jpg", "*.jpeg", "*.webp", "*.PNG", "*.JPG", "*.JPEG", "*.WEBP"):
            flt.add_pattern(pat)
        dlg.add_filter(flt)
        if os.path.isdir(WALLPAPER_DIR):
            dlg.set_current_folder(WALLPAPER_DIR)
        resp = dlg.run()
        src = dlg.get_filename() if resp == Gtk.ResponseType.OK else None
        dlg.destroy()
        if not src:
            return
        os.makedirs(WALLPAPER_DIR, exist_ok=True)
        dest = os.path.join(WALLPAPER_DIR, os.path.basename(src))
        if os.path.abspath(src) != os.path.abspath(dest):
            try:
                shutil.copy2(src, dest)
            except OSError:
                dest = src
        self.apply_manual_wallpaper(dest)

    def start_wallpaper_transition(self, new_surf, wp_path: str) -> bool:
        self.current_wp_name = os.path.basename(wp_path)
        self.old_wp_surf = self.last_wp_surf
        self.new_wp_surf = new_surf
        self.last_wp_surf = new_surf
        mode_cfg = APP_SETTINGS.get("wp_trans_mode", "random")
        if self.current_persona_mode in ("p3_wipe", "p5_cut"):
            self.trans_mode = self.current_persona_mode
        elif mode_cfg == "parallax":
            self.trans_mode = random.choice(["parallax_left", "parallax_right"])
        elif mode_cfg in ("parallax_up", "keynote_zoom", "fade", "p3_wipe", "p5_cut"):
            self.trans_mode = mode_cfg
        else:
            self.trans_mode = random.choice(["parallax_left", "parallax_right", "parallax_up", "keynote_zoom", "p3_wipe", "p5_cut"])
        self.trans_dir = random.choice([-1.0, 1.0])
        self.trans_angle = random.choice([-0.44, -0.26, 0.26, 0.44, -0.78, 0.78])
        self.trans_start = time.monotonic()
        self.trans_active = True
        self.plasma_ready = False
        self._need_full_redraw = True
        if not self.get_visible():
            self.show()
        self.queue_draw()

        def apply_and_mark() -> None:
            apply_wallpaper(wp_path)
            time.sleep(0.35)
            GLib.idle_add(self._mark_plasma_ready)

        threading.Thread(target=apply_and_mark, daemon=True, name="wp-apply").start()
        return False

    def _mark_plasma_ready(self) -> bool:
        self.plasma_ready = True
        return False

    def on_destroy(self, _widget) -> None:
        self.audio.stop()
        Gtk.main_quit()

    def _sync_settings(self, now: float) -> None:
        if now - self._last_cfg_check < 0.5:
            return
        self._last_cfg_check = now
        try:
            mtime = os.path.getmtime(SETTINGS_PATH)
        except OSError:
            mtime = 0.0
        if mtime == self._cfg_mtime:
            return
        self._cfg_mtime = mtime
        if mtime == get_last_written_mtime():
            if has_ws_clients():
                broadcast_ide_prefs()
            return
        old_ts = APP_SETTINGS.get("clear_cache_ts", 0)
        old_top = APP_SETTINGS.get("lyrics_on_top", False)
        old_lp = APP_SETTINGS.get("use_lyricsplus", True)
        old_eq_h = int(APP_SETTINGS.get("eq_height", EQ_HEIGHT))
        APP_SETTINGS.clear()
        APP_SETTINGS.update(load_settings())
        new_eq_h = max(80, int(APP_SETTINGS.get("eq_height", EQ_HEIGHT)))
        if new_eq_h != old_eq_h:
            targets = ([self.main_eq] if self.main_eq is not None else []) + self.secondary_overlays
            for ov in targets:
                ov.apply_layout()
        new_top = APP_SETTINGS.get("lyrics_on_top", False)
        if new_top != old_top:
            GtkLayerShell.set_layer(
                self.lyrics_bar,
                GtkLayerShell.Layer.TOP if new_top else GtkLayerShell.Layer.BOTTOM,
            )
        if APP_SETTINGS.get("clear_cache_ts", 0) != old_ts or APP_SETTINGS.get("use_lyricsplus", True) != old_lp:
            self.lyrics_cache.clear()
            self.current_track_key = None
            self.spotify.refresh_state()
        if has_ws_clients():
            broadcast_ide_prefs()
        self.lyrics_bar.mark_dirty()
        self._need_full_redraw = True
        self.queue_draw()

    def _update_auto_sync(self, raw_pos: float) -> None:
        if (
            not self.lyrics_result.is_synced
            or not self.lyrics_result.lines
            or self.lyrics_result.is_word_synced
            or self.lyrics_result.source == "spotify-line"
        ):
            return
        min_hits = 3
        max_abs = 0.30

        vals = self.audio.values
        vocal_e = max(0.0, (sum(vals[20:46]) / 26.0) - 0.35 * (sum(vals[0:10]) / 10.0))
        self._vocal_hist.append((raw_pos, vocal_e))
        if len(self._vocal_hist) < 40:
            self.auto_sync_offset += (self._auto_sync_target - self.auto_sync_offset) * 0.04
            return

        lines = self.lyrics_result.lines
        idx_hi = bisect_right(self.lyrics_times, raw_pos - 0.85) - 1
        if 0 <= idx_hi < len(lines) and idx_hi not in self._onset_used:
            t_i, txt_i = lines[idx_hi].start, lines[idx_hi].text
            prev_t = lines[idx_hi - 1].start if idx_hi > 0 else 0.0
            prev_txt = lines[idx_hi - 1].text if idx_hi > 0 else ""
            if txt_i and ((idx_hi == 0 and t_i >= 1.5) or (t_i - prev_t >= 4.0) or not prev_txt):
                self._onset_used.add(idx_hi)
                hist = [p for p in self._vocal_hist if t_i - 1.10 <= p[0] <= t_i + 1.05]
                if len(hist) >= 35:
                    ht = [p[0] for p in hist]
                    hv = [p[1] for p in hist]
                    curve = [0.0] * 65
                    for b in range(65):
                        tc = t_i + (-0.80 + b * 0.025)
                        lo_b = bisect_right(ht, tc - 0.25)
                        hi_b = bisect_right(ht, tc - 0.03)
                        lo_a = bisect_right(ht, tc)
                        hi_a = bisect_right(ht, tc + 0.22)
                        if hi_b > lo_b and hi_a > lo_a:
                            e_before = sum(hv[lo_b:hi_b]) / (hi_b - lo_b)
                            e_after = sum(hv[lo_a:hi_a]) / (hi_a - lo_a)
                            curve[b] = max(0.0, e_after - e_before)
                    pk = max(curve)
                    mean_c = sum(curve) / 65.0
                    if pk > 0.03 and pk > mean_c * 2.8:
                        hit_b = max(range(65), key=lambda b: curve[b])
                        hit_delta = -0.80 + hit_b * 0.025
                        self._onset_deltas.append(hit_delta)
                        for b in range(65):
                            self._onset_bins[b] += curve[b] / pk
                        self._onset_good_hits += 1
                        if self._onset_good_hits >= min_hits:
                            sorted_d = sorted(self._onset_deltas)
                            med_d = sorted_d[len(sorted_d) // 2]
                            agree = sum(1 for d in sorted_d if abs(d - med_d) <= 0.16)
                            if agree >= max(3, (len(sorted_d) + 1) // 2):
                                new_tgt = max(-max_abs, min(0.08, -med_d))
                                if abs(new_tgt - self._auto_sync_target) >= 0.04:
                                    self._auto_sync_target = new_tgt
                                    log.info(
                                        "Auto-sync adjusted (%s): %+dms (hits=%d agree=%d)",
                                        self.lyrics_result.source,
                                        int(round(new_tgt * 1000.0)),
                                        self._onset_good_hits,
                                        agree,
                                    )

        self.auto_sync_offset += (self._auto_sync_target - self.auto_sync_offset) * 0.04

    def _current_lyric_info(self, now: float):
        lines = self.lyrics_result.lines
        if not self.spotify.playing or not lines:
            bar = self.lyrics_bar
            if self.current_track_label and (bar.expanded or bar.settings_mode):
                if not lines:
                    if bar.settings_mode or bar._pointer_over or self._lyrics_loading:
                        self._cur_lyric_key = ("idle", self.current_track_id)
                        return True, 0.0, "", [], 0.0, ["", ""], ["", "", ""], "", [], 0.0
                    last_t = max(self._paused_at or 0.0, getattr(bar, "_last_interact_t", 0.0))
                    if (now - last_t) < 12.0:
                        self._cur_lyric_key = ("idle", self.current_track_id)
                        return True, 0.0, "", [], 0.0, ["", ""], ["", "", ""], "", [], 0.0
            if not self.spotify.playing and self.current_track_label and self._last_lyric_snap is not None:
                if bar.settings_mode or bar._pointer_over:
                    return self._last_lyric_snap
                if self._paused_at is None:
                    self._paused_at = now
                last_t = max(self._paused_at, getattr(bar, "_last_interact_t", 0.0))
                grace = 12.0 if bar.expanded else 4.0
                if (now - last_t) < grace:
                    return self._last_lyric_snap
            self._cur_lyric_key = None
            return False, 0.0, "", [], 0.0, ["", ""], ["", "", ""], "", [], 0.0

        base_lead = 0.0 if self.lyrics_result.is_word_synced else -0.18
        now_pos = (
            self.spotify.current_position(now)
            + base_lead
            + self.auto_sync_offset
            + ((float(APP_SETTINGS.get("sync_offset_ms", 0)) + self.track_sync_offset_ms) / 1000.0)
        )
        idx = bisect_right(self.lyrics_times, now_pos) - 1
        line_changed = idx != getattr(self, "_prev_lyric_idx", -1)
        if not self.lyrics_result.is_word_synced and self.audio.values:
            dt_s = max(0.0, min(0.08, now_pos - self._last_synth_pos))
            self._last_synth_pos = now_pos
            vals = self.audio.values
            v_now = max(0.0, (sum(vals[16:46]) / 30.0) - 0.36 * (sum(vals[0:8]) / 8.0))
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
            self._synth_lag = 0.0
            self._synth_pos = now_pos
            self._synth_rate = 1.0
            self._last_synth_pos = now_pos
            now_pos_render = now_pos

        def next_nonempty(start_i: int):
            out, ts = [], []
            for j in range(start_i, len(lines)):
                if lines[j].text:
                    out.append(lines[j].text)
                    ts.append(lines[j].start)
                    if len(out) == 3:
                        break
            while len(out) < 3:
                out.append("")
                ts.append(None)
            return out, ts

        def prev_nonempty(end_i: int):
            out, ts = [], []
            for j in range(end_i, -1, -1):
                if lines[j].text:
                    out.append(lines[j].text)
                    ts.append(lines[j].start)
                    if len(out) == 2:
                        break
            while len(out) < 2:
                out.append("")
                ts.append(None)
            return [out[1], out[0]], [ts[1], ts[0]]

        upcoming, upcoming_ts = next_nonempty(max(0, idx + 1))

        if idx < 0:
            self._cur_line_times = [None, None] + upcoming_ts
            first_t = self.lyrics_times[0]
            progress = max(0.0, min(1.0, now_pos / max(0.5, first_t)))
            self._cur_lyric_key = ("intro", 0)
            return bool(upcoming[0]), now_pos, "", [], progress, ["", ""], upcoming, "", [], 0.0

        ln = lines[idx]
        start_t = ln.start
        end_t = lines[idx + 1].start if (idx + 1 < len(lines)) else (ln.end or (start_t + 4.5))
        prevs, prevs_ts = prev_nonempty(idx - 1)
        self._cur_line_times = prevs_ts + upcoming_ts

        if not ln.text:
            if idx > 0 and (end_t - start_t) < 3.5 and prevs[1]:
                held_idx = next((j for j in range(idx - 1, -1, -1) if lines[j].text), idx - 1)
                held_prevs, held_prevs_ts = prev_nonempty(held_idx - 1)
                self._cur_line_times = held_prevs_ts + upcoming_ts
                return True, now_pos, prevs[1], lines[held_idx].words, 1.0, held_prevs, upcoming, "", [], 0.0
            if not upcoming[0]:
                self._cur_lyric_key = None
                return False, now_pos, "", [], 0.0, ["", ""], upcoming, "", [], 0.0
            progress = max(0.0, min(0.99, (now_pos - start_t) / max(0.5, end_t - start_t)))
            self._cur_lyric_key = ("inst", idx)
            return True, now_pos, "", [], progress, prevs, upcoming, "", [], 0.0

        if idx == len(lines) - 1 and now_pos > end_t + 1.2:
            self._cur_lyric_key = None
            return False, now_pos, "", [], 0.0, ["", ""], upcoming, "", [], 0.0

        if not self.lyrics_result.is_synced:
            self._cur_lyric_key = (idx, start_t, ln.text)
            return True, now_pos, ln.text, [], 1.0, prevs, upcoming, ln.bg_text, [], 0.0

        gap = end_t - start_t
        if idx + 1 < len(lines) and gap > 7.0:
            last_w_end = ln.words[-1].end if ln.words else (ln.end or start_t + 4.0)
            inst_start = min(end_t, last_w_end + 0.6)
            if end_t - inst_start >= 3.5 and now_pos >= inst_start:
                if not upcoming[0]:
                    self._cur_lyric_key = None
                    return False, now_pos, "", [], 0.0, ["", ""], upcoming, "", [], 0.0
                progress = max(0.0, min(0.99, (now_pos - inst_start) / (end_t - inst_start)))
                self._cur_lyric_key = ("inst", idx)
                return True, now_pos, "", [], progress, [prevs[1], ln.text], upcoming, "", [], 0.0

        word_pos = now_pos if ln.has_real_words else now_pos_render
        if ln.words:
            done_chars = 0.0
            total_chars = max(1, len(ln.text))
            for sp in ln.words:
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
        if ln.bg_text:
            if ln.bg_words:
                bg_st = ln.bg_words[0].start
                bg_en = ln.bg_words[-1].end
                bg_progress = max(0.0, min(1.0, (word_pos - bg_st) / max(0.2, bg_en - bg_st)))
            else:
                bg_progress = max(0.0, min(1.0, (progress - 0.65) / 0.35))

        self._cur_lyric_key = (idx, start_t, ln.text)
        snap = (True, word_pos, ln.text, ln.words, progress, prevs, upcoming, ln.bg_text, ln.bg_words, bg_progress)
        self._last_lyric_snap = snap
        return snap

    def _next_tick_ms(self) -> int:
        lb = self.lyrics_bar
        anim_active = (
            self.trans_active
            or self.eq_vis_main > 0.01
            or self.eq_vis_sec > 0.01
            or self._last_eq_nonzero
            or lb.settings_mode
            or lb.expanded
            or lb.bar_open > 0.01
            or lb.target_open > 0.01
            or (0.005 < lb.expand_anim < 0.995)
            or (0.005 < lb.settings_anim < 0.995)
        )
        if self.spotify.playing or self._layout_editor is not None or anim_active:
            return 16
        if self.current_track_key is not None:
            return 120
        return 500

    def _reschedule_tick(self, ms: int) -> bool:
        if ms == self._tick_ms:
            return True
        self._tick_ms = ms
        GLib.timeout_add(ms, self.on_tick)
        return False

    def _step_eq_smooth(self, active: bool) -> tuple[bool, bool]:
        eq_dec = max(0.06, min(0.75, float(APP_SETTINGS.get("eq_smooth", 0.22))))
        eq_att = min(0.85, eq_dec * 2.4)
        vals = self.audio.values
        any_nonzero = False
        changed = False
        for i in range(BARS):
            target = vals[i] if active else 0.0
            cur = self.smooth[i]
            nxt = cur + (target - cur) * (eq_att if target > cur else eq_dec)
            if nxt < 0.003:
                nxt = 0.0
            else:
                any_nonzero = True
            if abs(nxt - cur) > 0.0015:
                changed = True
            self.smooth[i] = nxt
        return any_nonzero, changed

    def on_tick(self) -> bool:
        now = time.monotonic()
        self._sync_settings(now)

        if self.spotify.playing:
            self.audio.ensure_tap_async(now, min_interval=8.0, player_hint=self.spotify.active_player_hint)
            if now - self.last_pos_poll >= 0.45:
                self.last_pos_poll = now
                self.spotify.poll_position()

        show_bar, now_pos, line, words, progress, prevs, next_lines, cur_bg, bg_words, bg_progress = self._current_lyric_info(now)
        if not APP_SETTINGS.get("show_lyrics_pill", True):
            show_bar = False
        if show_bar and not line and not self.lyrics_bar.expanded and not APP_SETTINGS.get("show_embers", True):
            show_bar = False
        if self.lyrics_bar.settings_mode:
            show_bar = True

        energy = sum(self.smooth[:16]) / 16.0 if self.smooth else 0.0
        mini = [sum(self.smooth[i * 10 : (i + 1) * 10]) / 10.0 for i in range(5)] if self.smooth else [0.0] * 5
        src_label = _format_source_label(self.lyrics_result.source)
        ms_u = tr("ms_unit")
        if self.track_sync_offset_ms:
            src_label = f"{src_label} · {self.track_sync_offset_ms:+d}{ms_u}" if src_label else f"{self.track_sync_offset_ms:+d}{ms_u}"
        elif abs(self.auto_sync_offset) >= 0.04:
            auto_ms = int(round(self.auto_sync_offset * 1000.0))
            auto_lbl = tr("src_auto")
            src_label = f"{src_label} · {auto_lbl} {auto_ms:+d}{ms_u}" if src_label else f"{auto_lbl} {auto_ms:+d}{ms_u}"

        if self._layout_editor is not None:
            if self.spotify.playing and self.audio.read_latest():
                self._update_auto_sync(self.spotify.current_position(now))
            self._step_eq_smooth(self.spotify.playing)
            ed = self._layout_editor
            animating = ed.step_animation(now)
            if self._layout_editor is None:
                return True
            self._ed_tick = (getattr(self, "_ed_tick", 0) + 1) & 1
            if animating or (self._ed_tick == 0 and ed._drag_target is None):
                ed.queue_draw()
            return self._reschedule_tick(16)

        self.lyrics_bar.set_state(
            visible=show_bar,
            is_playing=self.spotify.playing,
            now_pos=now_pos,
            line_text=line,
            line_words=words,
            progress=progress,
            energy=energy,
            accent1=self.cur_stops[0],
            accent2=self.cur_stops[2],
            context_prev=prevs[1],
            context_prevs=prevs,
            next_lines=next_lines,
            track_label=self.current_track_label,
            mini_levels=mini,
            stops=self.cur_stops,
            cur_bg=cur_bg,
            cur_bg_words=bg_words,
            line_id=self._cur_lyric_key,
            bg_progress=bg_progress,
            line_times=self._cur_line_times,
            source_label=src_label,
            is_word_line=self.lyrics_result.is_word_synced,
            lyrics_loading=self._lyrics_loading,
            lyrics_missing=(not self._lyrics_loading and not self.lyrics_result.lines and bool(self.current_track_label)),
            track_duration=getattr(self, "current_track_duration", 0.0),
        )
        self.lyrics_bar.step_animation()

        if self.spotify.playing and self.audio.read_latest():
            self._update_auto_sync(self.spotify.current_position(now))

        full_redraw = self._need_full_redraw
        self._need_full_redraw = False
        eq_changed = False

        if self.trans_active:
            elapsed_ms = (now - self.trans_start) * 1000.0
            trans_ms = max(120.0, float(APP_SETTINGS.get("wp_trans_ms", TRANSITION_MS)))
            if elapsed_ms >= trans_ms and self.plasma_ready:
                self.trans_active = False
                if self.get_visible():
                    # Clear to transparent instead of hide() so KWin never plays
                    # a window-close scale/fade ghost over the real wallpaper.
                    self.queue_draw()
            else:
                full_redraw = True

        for s_idx in range(3):
            for ch in range(3):
                diff = self.target_stops[s_idx][ch] - self.cur_stops[s_idx][ch]
                if abs(diff) > 0.002:
                    self.cur_stops[s_idx][ch] += diff * 0.06
                    eq_changed = True
                else:
                    self.cur_stops[s_idx][ch] = self.target_stops[s_idx][ch]

        is_playing = self.spotify.playing
        prev_vis_m = self.eq_vis_main
        prev_vis_s = self.eq_vis_sec

        tgt_m = 1.0 if (is_playing and APP_SETTINGS.get("show_bottom_cava", True)) else 0.0
        rate_m = 0.055 if tgt_m > self.eq_vis_main else 0.065
        if abs(tgt_m - self.eq_vis_main) > 0.004:
            self.eq_vis_main += (tgt_m - self.eq_vis_main) * rate_m
            eq_changed = True
        else:
            self.eq_vis_main = tgt_m

        tgt_s = 1.0 if (is_playing and APP_SETTINGS.get("show_secondary_cava", True)) else 0.0
        rate_s = 0.055 if tgt_s > self.eq_vis_sec else 0.065
        if abs(tgt_s - self.eq_vis_sec) > 0.004:
            self.eq_vis_sec += (tgt_s - self.eq_vis_sec) * rate_s
            eq_changed = True
        else:
            self.eq_vis_sec = tgt_s

        any_nonzero, smooth_changed = self._step_eq_smooth(is_playing)
        if smooth_changed:
            eq_changed = True

        peak_val = max(self.smooth) if any_nonzero else 0.0
        eq_cfg_h = max(60.0, float(APP_SETTINGS.get("eq_height", EQ_HEIGHT)))
        sec_cfg_h = max(60.0, float(APP_SETTINGS.get("sec_eq_height", eq_cfg_h)))
        main_style = str(APP_SETTINGS.get("eq_style", "bars"))
        sec_style = str(APP_SETTINGS.get("sec_eq_style") or main_style)

        def _dirty_span(style_name: str, cfg_h: float) -> int:
            if not any_nonzero:
                return 16
            if style_name == "mirror":
                return int(cfg_h * (0.32 + peak_val * 0.68)) + 28
            if style_name == "ribbon":
                return int(peak_val * cfg_h) + 42
            return int(peak_val * cfg_h) + 28

        active_eq_h = _dirty_span(main_style, eq_cfg_h)
        sec_active_h = _dirty_span(sec_style, sec_cfg_h)
        dirty_h = max(active_eq_h, self._prev_dirty_eq_h)
        self._prev_dirty_eq_h = active_eq_h
        self._sec_dirty_h = max(self._sec_dirty_h, sec_active_h)

        self._eq_tick = (self._eq_tick + 1) & 1
        if full_redraw:
            if self.trans_active and self.get_visible():
                self.queue_draw()
            if self.main_eq is not None:
                self.main_eq.queue_draw()
            for sec in self.secondary_overlays:
                sec.queue_draw()
            self._sec_dirty_h = sec_active_h
        elif eq_changed and (any_nonzero or self._last_eq_nonzero or prev_vis_m > 0.0 or prev_vis_s > 0.0):
            if self.main_eq is not None and (self.eq_vis_main > 0.01 or prev_vis_m > 0.01):
                if self.eq_vis_main <= 0.01 and prev_vis_m > 0.01:
                    self.main_eq.queue_draw()
                else:
                    self._queue_eq_dirty(self.main_eq, dirty_h)
            if (self.eq_vis_sec > 0.01 or prev_vis_s > 0.01) and (self._eq_tick == 0 or (self.eq_vis_sec <= 0.01 and prev_vis_s > 0.01)):
                sdh_ref = self._sec_dirty_h
                self._sec_dirty_h = sec_active_h
                for sec in self.secondary_overlays:
                    if self.eq_vis_sec <= 0.01 and prev_vis_s > 0.01:
                        sec.queue_draw()
                    else:
                        self._queue_eq_dirty(sec, sdh_ref)
        self._last_eq_nonzero = any_nonzero

        self._ws_eq_tick = (self._ws_eq_tick + 1) & 1
        if self._ws_eq_tick == 0 and has_ws_clients():
            ide_eq_vis = round(self.eq_vis_main, 3) if APP_SETTINGS.get("ide_eq_enabled", True) else 0.0
            broadcast_eq({
                "type": "eq",
                "bars": [round(v, 3) for v in self.smooth],
                "stops": [[round(c[0], 3), round(c[1], 3), round(c[2], 3)] for c in self.cur_stops],
                "style": APP_SETTINGS.get("eq_style", "bars"),
                "n": int(APP_SETTINGS.get("eq_bars", BARS)),
                "h": int(APP_SETTINGS.get("eq_height", EQ_HEIGHT)),
                "ide_h": int(APP_SETTINGS.get("ide_eq_height", 110)),
                "ide_op": float(APP_SETTINGS.get("ide_eq_opacity", 0.22)),
                "gap": float(APP_SETTINGS.get("eq_gap", GAP_RATIO)),
                "vis": ide_eq_vis,
            })
        return self._reschedule_tick(self._next_tick_ms())

    @staticmethod
    def _queue_eq_dirty(ov, dirty_span: int) -> None:
        w = ov.get_allocated_width()
        h = ov.get_allocated_height()
        if w <= 0 or h <= 0:
            return
        edge = getattr(ov, "edge", "top" if ov.from_top else "bottom")
        if edge == "left":
            d = min(w, dirty_span)
            ov.queue_draw_area(0, 0, d, h)
        elif edge == "right":
            d = min(w, dirty_span)
            ov.queue_draw_area(max(0, w - d), 0, d, h)
        elif edge == "top":
            d = min(h, dirty_span)
            ov.queue_draw_area(0, 0, w, d)
        else:
            d = min(h, dirty_span)
            ov.queue_draw_area(0, max(0, h - d), w, d)

    def color_at(self, t: float) -> tuple[float, float, float]:
        if t <= 0.5:
            f = t * 2.0
            c0, c1 = self.cur_stops[0], self.cur_stops[1]
        else:
            f = (t - 0.5) * 2.0
            c0, c1 = self.cur_stops[1], self.cur_stops[2]
        return (
            c0[0] + (c1[0] - c0[0]) * f,
            c0[1] + (c1[1] - c0[1]) * f,
            c0[2] + (c1[2] - c0[2]) * f,
        )

    def _draw_main_eq_on_canvas(self, cr, width: int, height: int) -> None:
        if not APP_SETTINGS.get("show_bottom_cava", True) or self.eq_vis_main <= 0.01 or self._layout_editor is not None:
            return
        edge = str(APP_SETTINGS.get("eq_edge", "bottom"))
        if edge not in ("bottom", "top", "left", "right"):
            edge = "bottom"
        eq_h = max(60, min(520, int(APP_SETTINGS.get("eq_height", EQ_HEIGHT))))
        w_pct = max(0.20, min(1.0, float(APP_SETTINGS.get("eq_width_pct", 1.0))))
        pos_f = max(0.0, min(1.0, float(APP_SETTINGS.get("eq_x", 0.5))))
        if edge in ("left", "right"):
            rw = eq_h
            rh = max(160, int(round(height * w_pct)))
            edge_m = max(0, min(max(0, width - rw), int(APP_SETTINGS.get("eq_margin", 0))))
            rx = edge_m if edge == "left" else (width - rw - edge_m)
            ry = int(round(max(0.0, min(height - rh, pos_f * height - rh * 0.5))))
        else:
            rw = max(160, int(round(width * w_pct)))
            rh = eq_h
            edge_m = max(0, min(max(0, height - rh), int(APP_SETTINGS.get("eq_margin", 0))))
            rx = int(round(max(0.0, min(width - rw, pos_f * width - rw * 0.5))))
            ry = edge_m if edge == "top" else (height - rh - edge_m)
        cr.save()
        cr.translate(rx, ry)
        draw_equalizer_bars(
            cr,
            rw,
            rh,
            self.smooth,
            self.color_at,
            from_top=(edge == "top"),
            vis=self.eq_vis_main,
            edge=edge,
            eq_height_override=float(eq_h),
        )
        cr.restore()

    def on_draw(self, widget, cr) -> bool:
        cr.save()
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.restore()

        width = widget.get_allocated_width()
        height = widget.get_allocated_height()
        if width <= 0 or height <= 0:
            return False

        if self.trans_active and self.new_wp_surf is not None:
            draw_wallpaper_transition(
                cr,
                width,
                height,
                self.old_wp_surf,
                self.new_wp_surf,
                self.trans_start,
                self.trans_mode,
                self.trans_dir,
                self.trans_angle,
                self.cur_stops[0],
            )
            self._draw_main_eq_on_canvas(cr, width, height)
        return False


def main(script_path: str | None = None) -> None:
    setup_logging()
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    log.info("Starting cava-overlay v2.0")
    _win = CavaOverlay(script_path or os.path.abspath(sys.argv[0]))
    Gtk.main()
