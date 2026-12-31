from __future__ import annotations

import colorsys
import math
import os
import time

try:
    import cairo
    import gi

    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    gi.require_version("GtkLayerShell", "0.1")
    gi.require_version("Pango", "1.0")
    from gi.repository import Gdk, GLib, Gtk, GtkLayerShell, Pango
    from .karaoke import KaraokeRenderer
    from .settings_ui import SettingsPanel
    _BaseWindow = Gtk.Window
except (ImportError, ValueError):
    cairo = None  # type: ignore[assignment]
    Gdk = None  # type: ignore[assignment]
    GLib = None  # type: ignore[assignment]
    Gtk = None  # type: ignore[assignment]
    GtkLayerShell = None  # type: ignore[assignment]
    Pango = None  # type: ignore[assignment]
    KaraokeRenderer = None  # type: ignore[assignment,misc]
    SettingsPanel = None  # type: ignore[assignment,misc]
    _BaseWindow = object  # type: ignore[assignment,misc]

from .config import APP_SETTINGS, DEFAULT_SETTINGS, DEFAULT_STOPS, WALLPAPER_DIR, active_pill_geom, ease_in_out_cubic, replace_settings, save_settings
from .lyrics_models import WordSpan
from .i18n import tr
from .ui_cairo import (
    compute_seg_drag,
    draw_pill_surface,
    ensure_seg_state,
    get_seg_anim as _get_seg_anim,
    pill_ink_colors,
    rounded_rect,
    step_seg_springs,
)


def _fmt_time(sec: float) -> str:
    s = max(0, int(round(sec)))
    m, r = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{r:02d}" if h else f"{m}:{r:02d}"


class LyricsBar(_BaseWindow):

    WIDTH = 1320
    COMPACT_H = 116
    FULL_H = 420
    HEIGHT = FULL_H

    def __init__(self, monitor) -> None:
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.renderer = KaraokeRenderer()
        self.settings_panel = SettingsPanel(self)

        self.bar_open = 0.0
        self.target_open = 0.0
        self.expanded = False
        self.expand_anim = 0.0
        self.cur_line = ""
        self.cur_line_id = None
        self.cur_words: list[WordSpan] = []
        self.cur_is_word = False
        self.cur_bg = ""
        self.cur_bg_words: list[WordSpan] = []
        self.bg_anim = 0.0
        self.prev_line = ""
        self.prev_words: list[WordSpan] = []
        self.prev_lines = ["", ""]
        self.next_lines = ["", "", ""]
        self.track_label = ""
        self._prev_track_label = ""
        self._track_fade = 1.0
        self.source_label = ""
        self._prev_source_label = ""
        self.track_duration = 0.0
        self.line_anim = 1.0
        self._scroll_y = 0.0
        self._last_step_t = time.monotonic()
        self.now_pos = 0.0
        self.player_pos = 0.0
        self.line_progress = 0.0
        self.display_progress = 0.0
        self.bg_progress = 0.0
        self.display_bg_progress = 0.0
        self.embers_anim = 0.0
        self._wait_cycle_idx = 0
        self._was_waiting = False
        self._wait_e = 0.0
        self._wait_bass = 0.0
        self.is_playing = False
        self._last_drawn_pos = -1.0

        self.settings_mode = False
        self.settings_anim = 0.0
        self._drag_slider = None
        self._drag_kind = None
        self._hover_key = None
        self._settings_tab = "layout"
        self.has_secondary_mon = False
        self.parent_overlay = None
        self._wp_scroll = 0
        self._tab_anim = 0.0
        self._seg_state: dict[str, dict[str, float | None]] = {}
        self._anim_vals: dict[str, tuple[float, float]] = {}
        self._setting_hitboxes: list = []
        self._lyric_hitboxes: list = []
        self._line_times: list[float | None] = [None, None, None, None, None]
        self._hover_lyric_idx: int | None = None
        self._ctrl_hitboxes: list = []
        self._hover_ctrl: str | None = None
        self._ctrl_pulse = {"prev": 0.0, "play_pause": 0.0, "next": 0.0}
        self._holding = False
        self._hold_fired = False
        self._hold_tid: int | None = None
        self._press_anim = 0.0
        self._pop_impulse = 0.0
        self._spring_scale = 1.0
        self._spring_vel = 0.0
        self._gear_rect = None
        self._hover_gear = False
        self._sync_drawer = False
        self._sync_drawer_anim = 0.0
        self._sync_btn_rect = None
        self._hover_sync_btn = False
        self._sync_hitboxes: list = []
        self._hover_sync_act = None
        self._prog_rect = None
        self._hover_prog = False
        self._drag_prog = False
        self._prog_hover_x = 0.0
        self._prog_hover_anim = 0.0
        self._last_prog_seek_t = 0.0
        self._hud_text = ""
        self._hud_until = 0.0
        self._last_input_rect: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._dirty = False

        self.is_instrumental = False
        self.lyrics_loading = False
        self.lyrics_missing = False
        self.track_sync_ms = 0
        self.auto_sync_ms = 0
        self.alt_source_count = 0
        self.cur_pill_w = 140.0
        self.target_pill_w = 140.0
        self.cur_pill_rect = (0.0, 0.0, 0.0, 0.0)
        self.energy = 0.0
        self._last_energy = 0.0
        self.mini_bars = [0.0] * 5
        self.cover_surf = None
        self.blur_surf = None
        self.mon_w = 1920
        self.accent_rgb = list(DEFAULT_STOPS[0])
        self.accent_rgb2 = list(DEFAULT_STOPS[2])
        self.stops = [list(c) for c in DEFAULT_STOPS]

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
        if monitor is not None:
            GtkLayerShell.set_monitor(self, monitor)
            g = monitor.get_geometry()
            self.mon_w = g.width
            self.mon_h = g.height
        else:
            self.mon_h = 1080
        GtkLayerShell.set_layer(
            self,
            GtkLayerShell.Layer.TOP if APP_SETTINGS.get("lyrics_on_top", False) else GtkLayerShell.Layer.BOTTOM,
        )
        GtkLayerShell.set_namespace(self, "cava-lyrics")
        GtkLayerShell.set_exclusive_zone(self, -1)
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.NONE)
        self._win_h = self.COMPACT_H
        self._last_pill_scale = 1.0
        self._bottom_anchor = False
        self._win_screen_x = (self.mon_w - self.WIDTH) * 0.5
        self._win_screen_y = 48.0
        self._margin_bottom = 0
        self._last_layout_key = None
        self._pointer_over = False
        self._last_interact_t = time.monotonic()
        self._jelly_dragging = False
        self._jelly_start = (0.0, 0.0)
        self._jelly_x = 0.0
        self._jelly_y = 0.0
        self._jelly_vx = 0.0
        self._jelly_vy = 0.0
        self.apply_layout()
        self.set_size_request(self.WIDTH, self._win_h)
        self.resize(self.WIDTH, self._win_h)
        self._font_key = None
        self._sync_fonts()

        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.ENTER_NOTIFY_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
            | Gdk.EventMask.SCROLL_MASK
        )
        self.connect("button-press-event", self.on_click)
        self.connect("button-release-event", self.on_release)
        self.connect("motion-notify-event", self.on_motion)
        self.connect("enter-notify-event", self._on_enter)
        self.connect("leave-notify-event", self._on_leave)
        self.connect("scroll-event", self.on_scroll)
        self.connect("draw", self.on_draw)
        self.connect("realize", self._force_update_input_region)
        self.connect("map-event", self._force_update_input_region)
        self.connect("size-allocate", self._force_update_input_region)

    def apply_layout(self) -> None:
        px = APP_SETTINGS.get("pill_x")
        py = APP_SETTINGS.get("pill_y")
        _op, _rad, sc_p, _mw = active_pill_geom()
        sc_p = max(0.70, min(1.55, sc_p))
        y_off = float(APP_SETTINGS.get("pill_y_offset", 6))
        bottom = py is not None and float(py) >= self.mon_h * 0.5
        layout_key = (px, py, round(sc_p, 3), int(y_off), bottom)
        if layout_key == self._last_layout_key:
            self.mark_dirty()
            return
        self._last_layout_key = layout_key
        self._bottom_anchor = bottom

        if px is None and py is None:
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, True)
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.BOTTOM, False)
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.LEFT, False)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, 48)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.BOTTOM, 0)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, 0)
            self._win_screen_x = (self.mon_w - self.WIDTH) * 0.5
            self._win_screen_y = 48.0
            self._margin_bottom = 0
        elif bottom:
            cx = float(px) if px is not None else (self.mon_w * 0.5)
            margin_left = int(round(cx - self.WIDTH * 0.5))
            bottom_screen = float(py) + 42.0 * sc_p
            margin_bottom = int(round(max(0.0, min(self.mon_h - 60.0, self.mon_h - bottom_screen - 12.0))))
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, False)
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.BOTTOM, True)
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.LEFT, True)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, margin_left)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, 0)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.BOTTOM, margin_bottom)
            self._win_screen_x = float(margin_left)
            self._margin_bottom = margin_bottom
            self._win_screen_y = float(self.mon_h - margin_bottom - self._win_h)
        else:
            cx = float(px) if px is not None else (self.mon_w * 0.5)
            top_y = float(py) if py is not None else 54.0
            margin_left = int(round(cx - self.WIDTH * 0.5))
            margin_top = int(round(max(-20.0, min(self.mon_h - 40.0, top_y - y_off))))
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, True)
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.BOTTOM, False)
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.LEFT, True)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, margin_left)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, margin_top)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.BOTTOM, 0)
            self._win_screen_x = float(margin_left)
            self._margin_bottom = 0
            self._win_screen_y = float(margin_top)
        self._last_input_rect = (-1, -1, -1, -1)
        self.mark_dirty()

    def _on_enter(self, *_args) -> bool:
        self._pointer_over = True
        self._last_interact_t = time.monotonic()
        return False

    def _on_leave(self, _widget, event) -> bool:
        if event.detail != Gdk.NotifyType.INFERIOR:
            self._pointer_over = False
            self._last_interact_t = time.monotonic()
            if not (event.state & Gdk.ModifierType.BUTTON1_MASK):
                self._jelly_dragging = False
                self._drag_slider = None
                self._drag_kind = None
                self._drag_prog = False
                self._hover_prog = False
                self._hover_sync_btn = False
                self._hover_sync_act = None
                self.mark_dirty()
        return False

    def _to_pill_coords(self, x: float, y: float) -> tuple[float, float]:
        sc = self._last_pill_scale
        if abs(sc - 1.0) <= 0.002:
            return x, y
        px, py, pw, ph = self.cur_pill_rect
        pcx = px + pw * 0.5
        piv_y = (py + ph) if self._bottom_anchor else py
        return pcx + (x - pcx) / sc, piv_y + (y - piv_y) / sc

    def mark_dirty(self) -> None:
        self._dirty = True
        self.queue_draw()

    def _force_update_input_region(self, *_args) -> bool:
        self._last_input_rect = (-1, -1, -1, -1)
        return self.update_input_region()

    def update_input_region(self, *_args) -> bool:
        if self.bar_open <= 0.05:
            rect = (0, 0, 0, 0)
        else:
            x, y, w, h = self.cur_pill_rect
            sc = self._last_pill_scale
            if abs(sc - 1.0) > 0.002:
                cx = x + w * 0.5
                bot = y + h
                w, h = w * sc, h * sc
                x = cx - w * 0.5
                if self._bottom_anchor:
                    y = bot - h
            rect = (int(x), int(y), int(w), int(h)) if (w > 0 and h > 0) else (0, 0, 0, 0)
        if rect == self._last_input_rect:
            return False
        self._last_input_rect = rect
        if rect[2] > 0 and rect[3] > 0:
            reg = cairo.Region(cairo.RectangleInt(*rect))
        else:
            reg = cairo.Region()
        self.input_shape_combine_region(reg)
        gdk_win = self.get_window()
        if gdk_win is not None:
            gdk_win.input_shape_combine_region(reg, 0, 0)
        return False

    def set_blur_surface(self, surf, mon_w: int) -> bool:
        self.blur_surf = surf
        self.mon_w = mon_w
        self._dirty = True
        return False

    def set_cover_surface(self, surf) -> bool:
        self.cover_surf = surf
        self._dirty = True
        return False

    def show_hud_toast(self, text: str, duration: float = 1.6) -> None:
        self._hud_text = str(text or "")
        self._hud_until = time.monotonic() + duration
        self._dirty = True
        self.queue_draw()

    def _apply_slider_x(self, item, x: float) -> None:
        sx, sw, lo, hi, step, is_int, key = item
        frac = max(0.0, min(1.0, (x - sx) / max(1.0, sw)))
        val = round((lo + frac * (hi - lo)) / step) * step
        val = max(lo, min(hi, val))
        APP_SETTINGS[key] = int(round(val)) if is_int else round(val, 4)
        save_settings(APP_SETTINGS, immediate=False)
        self.mark_dirty()

    def get_seg_anim(self, key: str, target_idx: float) -> tuple[float, float, float]:
        return _get_seg_anim(self._seg_state, key, target_idx)

    def _clear_seg_drag(self) -> None:
        for st in self._seg_state.values():
            st["drag_pos"] = None

    def _apply_drag_kind(self, kind: str, x: float) -> None:
        chosen = compute_seg_drag(self._setting_hitboxes, self._seg_state, kind, x)
        if chosen is None:
            return
        self.mark_dirty()
        if kind == "tab" and chosen != self._settings_tab:
            self._settings_tab = chosen
            self.mark_dirty()
        elif kind == "wp_mode" and APP_SETTINGS.get("wp_trans_mode") != chosen:
            APP_SETTINGS["wp_trans_mode"] = chosen
            save_settings(APP_SETTINGS, immediate=True)
            self.mark_dirty()
        elif kind == "quick_pill_style" and APP_SETTINGS.get("pill_style") != chosen:
            APP_SETTINGS["pill_style"] = str(chosen)
            if chosen != "custom":
                APP_SETTINGS["pill_border_width"] = 0.0
                APP_SETTINGS["pill_border_alpha"] = 1.0
                APP_SETTINGS["pill_border_mode"] = "auto"
            save_settings(APP_SETTINGS, immediate=True)
            self.mark_dirty()
        elif kind == "lang" and chosen in ("ru", "en"):
            APP_SETTINGS["language"] = chosen
            save_settings(APP_SETTINGS, immediate=True)
            self.mark_dirty()

    def _on_long_press(self) -> bool:
        self._hold_tid = None
        if not self._holding:
            return False
        self._hold_fired = True
        self._holding = False
        self._pop_impulse = 1.0
        self._spring_vel = 2.0
        if not self.expanded or not self.settings_mode:
            self.expanded = True
            self.settings_mode = True
            self._drag_kind = "tab"
        else:
            self.settings_mode = False
        self.mark_dirty()
        return False

    def _seek_from_prog_x(self, ex: float, force: bool = False) -> None:
        if self.parent_overlay is None or self.track_duration <= 1.0:
            return
        px, _py, pw, _ph = self.cur_pill_rect
        if pw <= 1.0:
            return
        frac = max(0.0, min(1.0, (ex - px) / pw))
        self._prog_hover_x = ex
        now_t = time.monotonic()
        if force or (now_t - self._last_prog_seek_t) >= 0.06:
            self._last_prog_seek_t = now_t
            self.parent_overlay.seek_to_sec(frac * self.track_duration)
        self.mark_dirty()

    def _handle_sync_action(self, act: str) -> None:
        po = self.parent_overlay
        if po is None:
            return
        if act == "delta_-250":
            po.nudge_track_sync(-250)
        elif act == "delta_-50":
            po.nudge_track_sync(-50)
        elif act == "delta_+50":
            po.nudge_track_sync(50)
        elif act == "delta_+250":
            po.nudge_track_sync(250)
        elif act == "reset_sync":
            po.set_track_sync_exact(0)
        elif act == "make_global":
            po.promote_track_sync_to_global()

    def on_release(self, _widget, event) -> bool:
        if self._drag_prog:
            ex, _ey = self._to_pill_coords(event.x, event.y)
            self._drag_prog = False
            self._seek_from_prog_x(ex, force=True)
            return True
        if self._drag_slider is not None:
            save_settings(APP_SETTINGS, immediate=True)
        self._drag_slider = None
        self._drag_kind = None
        self._clear_seg_drag()
        if self._jelly_dragging:
            self._jelly_dragging = False
            self.mark_dirty()
            return True
        if self._hold_tid is not None:
            GLib.source_remove(self._hold_tid)
            self._hold_tid = None
        if self._holding and event.button == 1:
            self._holding = False
            if not self._hold_fired:
                self._pop_impulse = 0.55
                self._spring_vel = 1.35
                self.expanded = not self.expanded
                if not self.expanded:
                    self.settings_mode = False
                    self._sync_drawer = False
            self.mark_dirty()
            return True
        self._holding = False
        return False

    def on_motion(self, _widget, event) -> bool:
        self._pointer_over = True
        self._last_interact_t = time.monotonic()
        ex, ey = self._to_pill_coords(event.x, event.y)
        if not (event.state & Gdk.ModifierType.BUTTON1_MASK):
            if self._jelly_dragging or self._drag_slider is not None or self._drag_kind is not None or self._drag_prog:
                self._jelly_dragging = False
                self._drag_slider = None
                self._drag_kind = None
                self._clear_seg_drag()
                self._drag_prog = False
                self.mark_dirty()
        if self._drag_prog:
            self._seek_from_prog_x(ex, force=False)
            return True
        if self._jelly_dragging:
            dx = event.x - self._jelly_start[0]
            dy = event.y - self._jelly_start[1]
            px, py, pw, ph = self.cur_pill_rect
            max_up = max(4.0, py - 8.0)
            self._jelly_x = math.tanh(dx / 120.0) * 24.0
            raw_jy = math.tanh(dy / 120.0) * 20.0
            self._jelly_y = max(-max_up, min(20.0, raw_jy))
            self._jelly_vx = 0.0
            self._jelly_vy = 0.0
            self.mark_dirty()
            return True
        if self._drag_slider is not None:
            self._apply_slider_x(self._drag_slider, ex)
            return True
        if self._drag_kind is not None:
            self._apply_drag_kind(self._drag_kind, ex)
            return True
        if self.settings_mode and self.settings_anim > 0.5:
            new_hover = None
            for kind, rect, payload in self._setting_hitboxes:
                rx, ry, rw, rh = rect
                if rx <= ex <= rx + rw and ry <= ey <= ry + rh:
                    new_hover = f"wp_{payload}" if (kind == "wp_nav" and isinstance(payload, str)) else (payload if payload is not None else kind)
                    break
            if new_hover != self._hover_key:
                self._hover_key = new_hover
                self.mark_dirty()
        elif self.expanded and not self.settings_mode and self.settings_anim < 0.2:
            new_gear = False
            if self._gear_rect is not None:
                gx, gy, gw, gh = self._gear_rect
                new_gear = gx <= ex <= gx + gw and gy <= ey <= gy + gh
            new_sbtn = False
            if not new_gear and self._sync_btn_rect is not None:
                sx, sy, sw, sh = self._sync_btn_rect
                new_sbtn = sx <= ex <= sx + sw and sy <= ey <= sy + sh
            new_prog = False
            if not new_gear and not new_sbtn and self._prog_rect is not None and self.track_duration > 1.0:
                prx, pry, prw, prh = self._prog_rect
                if prx <= ex <= prx + prw and pry <= ey <= pry + prh:
                    new_prog = True
                    self._prog_hover_x = ex
            new_sact = None
            if not new_gear and not new_sbtn and not new_prog and self._sync_drawer:
                for act, rect in self._sync_hitboxes:
                    rx, ry, rw, rh = rect
                    if rx <= ex <= rx + rw and ry <= ey <= ry + rh:
                        new_sact = act
                        break
            new_chover = None
            if not new_gear and not new_sbtn and not new_prog and not self._sync_drawer:
                for c_act, rect in self._ctrl_hitboxes:
                    rx, ry, rw, rh = rect
                    if rx <= ex <= rx + rw and ry <= ey <= ry + rh:
                        new_chover = c_act
                        break
            new_lhover = None
            if not new_gear and not new_sbtn and not new_prog and new_chover is None and new_sact is None:
                for idx_s, rect, _lt in self._lyric_hitboxes:
                    rx, ry, rw, rh = rect
                    if rx <= ex <= rx + rw and ry <= ey <= ry + rh:
                        new_lhover = idx_s
                        break
            if (
                new_chover != self._hover_ctrl
                or new_lhover != self._hover_lyric_idx
                or new_gear != self._hover_gear
                or new_sbtn != self._hover_sync_btn
                or new_prog != self._hover_prog
                or new_sact != self._hover_sync_act
                or new_prog
            ):
                self._hover_gear = new_gear
                self._hover_sync_btn = new_sbtn
                self._hover_prog = new_prog
                self._hover_sync_act = new_sact
                self._hover_ctrl = new_chover
                self._hover_lyric_idx = new_lhover
                self.mark_dirty()
        elif (
            self._hover_lyric_idx is not None
            or self._hover_ctrl is not None
            or self._hover_gear
            or self._hover_sync_btn
            or self._hover_prog
            or self._hover_sync_act is not None
        ):
            self._hover_gear = False
            self._hover_sync_btn = False
            self._hover_prog = False
            self._hover_sync_act = None
            self._hover_lyric_idx = None
            self._hover_ctrl = None
            self.mark_dirty()
        return False

    def on_scroll(self, _widget, event) -> bool:
        if self.bar_open <= 0.2 or self.parent_overlay is None or self.settings_mode:
            return False
        if not (event.state & Gdk.ModifierType.CONTROL_MASK):
            return False
        now_t = time.monotonic()
        if now_t - getattr(self, "_last_scroll_t", 0.0) < 0.08:
            return True
        if event.direction == Gdk.ScrollDirection.UP:
            delta = 50
        elif event.direction == Gdk.ScrollDirection.DOWN:
            delta = -50
        else:
            return False
        self._last_scroll_t = now_t
        self.parent_overlay.nudge_track_sync(delta)
        self._pop_impulse = max(self._pop_impulse, 0.25)
        self.mark_dirty()
        return True

    def on_click(self, _widget, event) -> bool:
        if event.type != Gdk.EventType.BUTTON_PRESS:
            return False
        self._last_interact_t = time.monotonic()
        if self.bar_open <= 0.2:
            return False
        ex, ey = self._to_pill_coords(event.x, event.y)
        if event.button == 3:
            self.settings_mode = not self.settings_mode
            if self.settings_mode:
                self.expanded = True
                self._sync_drawer = False
            self.mark_dirty()
            return True
        if event.button == 1:
            if self._gear_rect is not None and self.expanded:
                gx, gy, gw, gh = self._gear_rect
                if gx <= ex <= gx + gw and gy <= ey <= gy + gh:
                    self.settings_mode = not self.settings_mode
                    if self.settings_mode:
                        self._sync_drawer = False
                    self.mark_dirty()
                    return True
            if self._sync_btn_rect is not None and self.expanded and not self.settings_mode:
                sx, sy, sw, sh = self._sync_btn_rect
                if sx <= ex <= sx + sw and sy <= ey <= sy + sh:
                    self._sync_drawer = not self._sync_drawer
                    self.mark_dirty()
                    return True
            if self.expanded and not self.settings_mode and self.settings_anim < 0.2 and self.parent_overlay is not None:
                if self._prog_rect is not None and self.track_duration > 1.0:
                    prx, pry, prw, prh = self._prog_rect
                    if prx <= ex <= prx + prw and pry <= ey <= pry + prh:
                        self._drag_prog = True
                        self._seek_from_prog_x(ex, force=True)
                        return True
                if self._sync_drawer:
                    for act, rect in self._sync_hitboxes:
                        rx, ry, rw, rh = rect
                        if rx <= ex <= rx + rw and ry <= ey <= ry + rh:
                            self._handle_sync_action(act)
                            return True
                else:
                    for c_act, rect in self._ctrl_hitboxes:
                        rx, ry, rw, rh = rect
                        if rx <= ex <= rx + rw and ry <= ey <= ry + rh:
                            self._ctrl_pulse[c_act] = 1.0
                            self.parent_overlay.media_control(c_act)
                            self.mark_dirty()
                            return True
                for _idx_s, rect, lt in self._lyric_hitboxes:
                    rx, ry, rw, rh = rect
                    if rx <= ex <= rx + rw and ry <= ey <= ry + rh and lt is not None:
                        self.parent_overlay.seek_to_sec(lt)
                        self.mark_dirty()
                        return True
            if self.settings_mode and self.settings_anim > 0.5:
                for kind, rect, payload in self._setting_hitboxes:
                    rx, ry, rw, rh = rect
                    if rx <= ex <= rx + rw and ry <= ey <= ry + rh:
                        if kind == "slider":
                            self._drag_slider = payload
                            self._apply_slider_x(payload, ex)
                        elif kind in ("tab", "wp_mode", "quick_pill_style", "lang"):
                            self._drag_kind = kind
                            self._apply_drag_kind(kind, ex)
                        elif kind == "wp_nav" and self.parent_overlay is not None:
                            if payload == "file":
                                self.parent_overlay.choose_wallpaper_file()
                            elif payload == "scroll_prev":
                                files = self.parent_overlay.get_wallpaper_list()
                                if files:
                                    self._wp_scroll = (self._wp_scroll - 4) % len(files)
                            elif payload == "scroll_next":
                                files = self.parent_overlay.get_wallpaper_list()
                                if files:
                                    self._wp_scroll = (self._wp_scroll + 4) % len(files)
                            elif isinstance(payload, tuple) and payload[0] == "pick":
                                self.parent_overlay.apply_manual_wallpaper(os.path.join(WALLPAPER_DIR, payload[1]))
                            else:
                                self.parent_overlay.step_manual_wallpaper(payload)
                            self.mark_dirty()
                        elif kind == "lang":
                            if payload in ("ru", "en"):
                                APP_SETTINGS["language"] = payload
                                save_settings(APP_SETTINGS, immediate=True)
                                self.mark_dirty()
                        elif kind == "toggle":
                            APP_SETTINGS[payload] = not bool(APP_SETTINGS.get(payload, True))
                            save_settings(APP_SETTINGS, immediate=True)
                            if payload == "lyrics_on_top":
                                GtkLayerShell.set_layer(
                                    self,
                                    GtkLayerShell.Layer.TOP if APP_SETTINGS[payload] else GtkLayerShell.Layer.BOTTOM,
                                )
                            self.mark_dirty()
                        elif kind == "layout_edit" and self.parent_overlay is not None:
                            self.settings_mode = False
                            self.expanded = False
                            self._jelly_dragging = False
                            self._jelly_x = self._jelly_y = self._jelly_vx = self._jelly_vy = 0.0
                            self.mark_dirty()
                            if payload == "themes":
                                self.parent_overlay.open_layout_editor(initial_panel="themes")
                            elif payload == "font":
                                self.parent_overlay.open_layout_editor(initial_panel="pill", initial_pill_tab="font", open_fonts=True)
                            elif payload == "sync":
                                self.parent_overlay.open_layout_editor(initial_panel="pill", initial_pill_tab="sync")
                            else:
                                self.parent_overlay.open_layout_editor()
                        elif kind == "quick_pill_style":
                            APP_SETTINGS["pill_style"] = str(payload)
                            if payload != "custom":
                                APP_SETTINGS["pill_border_width"] = 0.0
                                APP_SETTINGS["pill_border_alpha"] = 1.0
                                APP_SETTINGS["pill_border_mode"] = "auto"
                            save_settings(APP_SETTINGS, immediate=True)
                            self.mark_dirty()
                        elif kind == "reset":
                            replace_settings(DEFAULT_SETTINGS)
                            save_settings(APP_SETTINGS, immediate=True)
                            if self.parent_overlay is not None:
                                self.parent_overlay.apply_layout_live()
                            self.mark_dirty()
                        elif kind == "reload":
                            APP_SETTINGS["clear_cache_ts"] = int(time.time() * 1000)
                            save_settings(APP_SETTINGS, immediate=True)
                        elif kind == "close_settings":
                            self.settings_mode = False
                            self.mark_dirty()
                        return True
                self._jelly_dragging = True
                self._jelly_start = (event.x, event.y)
                self._jelly_vx = 0.0
                self._jelly_vy = 0.0
                return True
            if self._hold_tid is not None:
                GLib.source_remove(self._hold_tid)
                self._hold_tid = None
            self._holding = True
            self._hold_fired = False
            self._hold_tid = GLib.timeout_add(300, self._on_long_press)
            self.mark_dirty()
            return True
        return False

    def set_state(
        self,
        visible: bool,
        is_playing: bool,
        now_pos: float,
        line_text: str,
        line_words: list[WordSpan],
        progress: float,
        energy: float,
        accent1,
        accent2,
        context_prev: str = "",
        next_lines=None,
        track_label: str = "",
        mini_levels=None,
        context_prevs=None,
        stops=None,
        cur_bg: str = "",
        cur_bg_words: list[WordSpan] | None = None,
        line_id=None,
        bg_progress: float = 0.0,
        line_times=None,
        source_label: str = "",
        is_word_line: bool = False,
        lyrics_loading: bool = False,
        lyrics_missing: bool = False,
        track_duration: float = 0.0,
        track_sync_ms: int = 0,
        auto_sync_ms: int = 0,
        alt_source_count: int = 0,
        player_pos: float | None = None,
    ) -> None:
        self.is_playing = is_playing
        self.now_pos = now_pos
        self.player_pos = max(0.0, float(now_pos if player_pos is None else player_pos))
        self.track_duration = max(0.0, float(track_duration or 0.0))
        if (
            track_sync_ms != self.track_sync_ms
            or auto_sync_ms != self.auto_sync_ms
            or alt_source_count != self.alt_source_count
        ):
            self.track_sync_ms = int(track_sync_ms)
            self.auto_sync_ms = int(auto_sync_ms)
            self.alt_source_count = int(alt_source_count)
            self._dirty = True
        if lyrics_loading != self.lyrics_loading or lyrics_missing != self.lyrics_missing:
            self.lyrics_loading = lyrics_loading
            self.lyrics_missing = lyrics_missing
            self._dirty = True
        if self.settings_mode:
            visible = True
        self.target_open = 1.0 if visible else 0.0
        if self.target_open > 0.0 and not self.get_visible():
            self.show()
            self._dirty = True
        if not visible and self.expanded:
            self.expanded = False
            self.settings_mode = False
            self._sync_drawer = False
            self._jelly_dragging = False
            self._dirty = True
        self.line_progress = max(0.0, min(1.0, progress))
        self.bg_progress = max(0.0, min(1.0, bg_progress))
        self.energy = energy
        if mini_levels:
            for i in range(min(5, len(mini_levels))):
                nxt = self.mini_bars[i] + (mini_levels[i] - self.mini_bars[i]) * 0.45
                if abs(nxt - self.mini_bars[i]) > 0.008:
                    self._dirty = True
                self.mini_bars[i] = nxt
        if stops:
            for si in range(min(3, len(stops))):
                for ch in range(3):
                    if abs(stops[si][ch] - self.stops[si][ch]) > 0.003:
                        self._dirty = True
                    self.stops[si][ch] = stops[si][ch]
        self.accent_rgb = list(accent1)
        self.accent_rgb2 = list(accent2)
        self.prev_lines = context_prevs or ["", context_prev]
        self.next_lines = next_lines or ["", "", ""]
        self._line_times = list(line_times) if line_times else [None, None, None, None, None]
        if track_label != self.track_label or source_label != self.source_label:
            if self.track_label and track_label != self.track_label:
                self._prev_track_label = self.track_label
                self._prev_source_label = self.source_label
                self._track_fade = 0.0
            self.track_label = track_label
            self.source_label = source_label
            self._dirty = True
        self.is_instrumental = visible and not bool(line_text)
        if self.is_instrumental and (not self._was_waiting or (line_id is not None and line_id != self.cur_line_id)):
            self._wait_cycle_idx += 1
        self._was_waiting = self.is_instrumental
        line_changed = (line_text != self.cur_line) or (line_id is not None and line_id != self.cur_line_id)
        if line_changed or cur_bg != self.cur_bg:
            if line_changed:
                self.prev_line = context_prev if context_prev else self.cur_line
                self.prev_words = self.cur_words
                self.line_anim = 0.0
                step_px = 31.0 if self.expanded else 13.0
                self._scroll_y = min(step_px * 1.45, self._scroll_y + step_px)
                self.display_progress = self.line_progress
                self.display_bg_progress = self.bg_progress
            self.cur_line = line_text
            self.cur_words = list(line_words) if line_words else []
            self.cur_is_word = bool(is_word_line)
            self.cur_line_id = line_id
            self.cur_bg = cur_bg
            self.cur_bg_words = list(cur_bg_words) if cur_bg_words else []
            self._dirty = True
        elif bool(is_word_line) != self.cur_is_word:
            self.cur_is_word = bool(is_word_line)
            self._dirty = True

    def _sync_window_height(self) -> None:
        need_full = self.expanded or self.settings_mode or self.expand_anim > 0.004 or self.settings_anim > 0.004
        y_off = int(float(APP_SETTINGS.get("pill_y_offset", 6)))
        _op, _rad, sc_p, _mw = active_pill_geom()
        sc_p = max(0.70, min(1.55, sc_p))
        if need_full:
            target_h = max(self.FULL_H, int(math.ceil(y_off + 365.0 * sc_p + 28.0)))
        else:
            target_h = max(self.COMPACT_H, int(math.ceil(y_off + 58.0 * sc_p + 16.0)))
        if target_h != self._win_h:
            self._win_h = target_h
            self.set_size_request(self.WIDTH, target_h)
            self.resize(self.WIDTH, target_h)
            self._dirty = True

    def step_animation(self) -> None:
        self._sync_window_height()
        now_t = time.monotonic()
        dt = max(0.004, min(0.05, now_t - self._last_step_t))
        self._last_step_t = now_t
        self._last_dt = dt
        changed = self._dirty
        self._dirty = False
        prev_open = self.bar_open

        if self.target_open > self.bar_open:
            self.bar_open = min(1.0, self.bar_open + 0.036)
            changed = True
        elif self.target_open < self.bar_open:
            self.bar_open = max(0.0, self.bar_open - 0.042)
            changed = True

        target_exp = 1.0 if self.expanded else 0.0
        if target_exp > self.expand_anim:
            self.expand_anim = min(1.0, self.expand_anim + 0.052)
            changed = True
        elif target_exp < self.expand_anim:
            self.expand_anim = max(0.0, self.expand_anim - 0.058)
            changed = True

        target_press = 1.0 if self._holding else 0.0
        if abs(target_press - self._press_anim) > 0.005:
            self._press_anim += (target_press - self._press_anim) * (0.24 if self._holding else 0.30)
            changed = True
        else:
            self._press_anim = target_press

        if self._pop_impulse > 0.005:
            self._pop_impulse = max(0.0, self._pop_impulse - 0.05)
            changed = True
        else:
            self._pop_impulse = 0.0

        if abs(self._spring_scale - 1.0) > 0.0008 or abs(self._spring_vel) > 0.005:
            stiff_s, damp_s = 260.0, 15.5
            self._spring_vel += (-stiff_s * (self._spring_scale - 1.0) - damp_s * self._spring_vel) * dt
            self._spring_scale += self._spring_vel * dt
            changed = True
        else:
            self._spring_scale = 1.0
            self._spring_vel = 0.0

        target_bg = 1.0 if (self.cur_bg and not self.is_instrumental) else 0.0
        if abs(target_bg - self.bg_anim) > 0.005:
            self.bg_anim += (target_bg - self.bg_anim) * 0.16
            changed = True
        else:
            self.bg_anim = target_bg

        target_set = 1.0 if (self.settings_mode and self.expanded) else 0.0
        if abs(target_set - self.settings_anim) > 0.005:
            self.settings_anim += (target_set - self.settings_anim) * 0.18
            changed = True
        else:
            self.settings_anim = target_set

        target_sd = 1.0 if (self._sync_drawer and self.expanded and not self.settings_mode) else 0.0
        if abs(target_sd - self._sync_drawer_anim) > 0.005:
            self._sync_drawer_anim += (target_sd - self._sync_drawer_anim) * 0.20
            changed = True
        else:
            self._sync_drawer_anim = target_sd

        target_ph = 1.0 if (self._hover_prog or self._drag_prog) else 0.0
        if abs(target_ph - self._prog_hover_anim) > 0.005:
            self._prog_hover_anim += (target_ph - self._prog_hover_anim) * 0.24
            changed = True
        else:
            self._prog_hover_anim = target_ph

        if self._hud_text and now_t < self._hud_until + 0.35:
            changed = True
        elif self._hud_text and now_t >= self._hud_until + 0.35:
            self._hud_text = ""
            changed = True

        tab_map = {"layout": 0.0, "wp": 1.0, "ide": 2.0}
        tab_st = ensure_seg_state(self._seg_state, "tab", tab_map.get(self._settings_tab, 0.0))
        if step_seg_springs(self._seg_state, self._drag_kind, dt):
            changed = True
        self._tab_anim = float(tab_st["pos"] or 0.0)

        if self.settings_anim > 0.01 or self.expand_anim > 0.01:
            for k, v in list(self._anim_vals.items()):
                cur_v, tgt_v = v
                if abs(tgt_v - cur_v) > 0.002:
                    self._anim_vals[k] = (cur_v + (tgt_v - cur_v) * 0.26, tgt_v)
                    changed = True
                elif cur_v != tgt_v:
                    self._anim_vals[k] = (tgt_v, tgt_v)

        for ck in ("prev", "play_pause", "next"):
            cv = self._ctrl_pulse.get(ck, 0.0)
            if cv > 0.005:
                self._ctrl_pulse[ck] = max(0.0, cv - 0.07)
                changed = True
            elif cv != 0.0:
                self._ctrl_pulse[ck] = 0.0

        target_embers = 1.0 if (self.is_instrumental or not self.cur_line) else 0.0
        if abs(target_embers - self.embers_anim) > 0.005:
            self.embers_anim += (target_embers - self.embers_anim) * 0.14
            changed = True
        else:
            self.embers_anim = target_embers

        if abs(self.target_pill_w - self.cur_pill_w) > 0.35:
            changed = True

        smooth_k = max(0.35, min(0.95, float(APP_SETTINGS.get("progress_smooth", 0.12)) * 3.0 + 0.35))
        diff_p = self.line_progress - self.display_progress
        if abs(diff_p) > 0.0004:
            self.display_progress += max(-0.18, min(0.18, diff_p * smooth_k))
            changed = True
        else:
            self.display_progress = self.line_progress

        diff_bg = self.bg_progress - self.display_bg_progress
        if abs(diff_bg) > 0.0004:
            self.display_bg_progress += max(-0.18, min(0.18, diff_bg * smooth_k))
            changed = True
        else:
            self.display_bg_progress = self.bg_progress

        if not self._jelly_dragging and (abs(self._jelly_x) > 0.08 or abs(self._jelly_y) > 0.08 or abs(self._jelly_vx) > 0.5 or abs(self._jelly_vy) > 0.5):
            stiff, damp = 240.0, 14.0
            self._jelly_vx += (-stiff * self._jelly_x - damp * self._jelly_vx) * dt
            self._jelly_vy += (-stiff * self._jelly_y - damp * self._jelly_vy) * dt
            self._jelly_x += self._jelly_vx * dt
            self._jelly_y += self._jelly_vy * dt
            changed = True
        elif not self._jelly_dragging and (self._jelly_x != 0.0 or self._jelly_y != 0.0):
            self._jelly_x = self._jelly_y = self._jelly_vx = self._jelly_vy = 0.0
            changed = True

        if self._scroll_y > 0.15:
            self._scroll_y *= math.exp(-dt * 9.5)
            changed = True
        elif self._scroll_y != 0.0:
            self._scroll_y = 0.0
            changed = True

        anim_dur = max(0.22, min(0.45, 0.011 / max(0.025, float(APP_SETTINGS.get("line_anim_speed", 0.038)))))
        if self.line_anim < 1.0:
            self.line_anim = min(1.0, self.line_anim + dt / anim_dur)
            changed = True

        if self._track_fade < 1.0:
            self._track_fade = min(1.0, self._track_fade + dt / 0.22)
            changed = True

        if self.bar_open > 0.004 and self.is_playing:
            if abs(self.now_pos - self._last_drawn_pos) > 0.004:
                self._last_drawn_pos = self.now_pos
                changed = True
            elif abs(self.energy - self._last_energy) > 0.015:
                self._last_energy = self.energy
                changed = True
            elif self.embers_anim > 0.01 and not self.expanded and not self.settings_mode:
                changed = True
            elif self.is_instrumental and APP_SETTINGS.get("show_embers", True):
                changed = True
        elif self.bar_open > 0.004 and (
            str(APP_SETTINGS.get("pill_style", "glass")) == "neon"
            or (self.embers_anim > 0.01 and not self.expanded and not self.settings_mode)
        ):
            changed = True
        elif self.expanded and not self.settings_mode and (self.lyrics_loading or self.lyrics_missing) and not self.cur_line:
            changed = True
        elif prev_open > 0.0 and self.bar_open <= 0.004:
            changed = True

        if changed:
            self.queue_draw()
        if self.bar_open <= 0.004 and self.target_open == 0.0 and self.get_visible():
            self.update_input_region()
            self.hide()

    def _anim_val(self, akey: str, target: float) -> float:
        cur = self._anim_vals.get(akey, (target, target))[0]
        self._anim_vals[akey] = (cur, target)
        return cur

    def _resolved_wait_style(self) -> str:
        raw = str(APP_SETTINGS.get("pill_wait_style", "auto") or "auto").strip().lower()
        if raw == "pulse":
            return "dots"
        if raw in ("dots", "wave", "bars", "orb"):
            return raw
        return ("dots", "wave", "bars", "orb")[self._wait_cycle_idx % 4]

    def _resolved_wait_morph(self) -> str:
        raw = str(APP_SETTINGS.get("pill_wait_morph", "auto") or "auto").strip().lower()
        if raw in ("breath", "liquid", "beat", "steady"):
            return raw
        return ("breath", "liquid", "beat")[self._wait_cycle_idx % 3]

    def _wait_approach_ramp(self, p: float) -> float:
        p = max(0.0, min(1.0, p))
        next_t = self._line_times[2] if len(getattr(self, "_line_times", [])) > 2 else None
        p_ramp = max(0.0, min(1.0, (p - 0.72) / 0.28))
        if next_t is None:
            return p_ramp
        rem_s = max(0.0, float(next_t) - float(self.now_pos))
        if rem_s <= 3.2 and p >= 0.25:
            t_ramp = (3.2 - rem_s) / 3.2
            return max(t_ramp, p_ramp if rem_s <= 4.5 else 0.0)
        if rem_s <= 4.5:
            return p_ramp
        return max(0.0, (p - 0.85) / 0.15) * 0.35

    def waiting_shape_deltas(self, now_t: float, wait_k: float) -> tuple[float, float, float, float, float]:
        """Return (bw_add, bh_add, r_morph, breath_wave, wait_tilt) for the active waiting morph mode."""
        if wait_k <= 0.01:
            return 0.0, 0.0, 0.0, 0.0, 0.0
        morph_mode = self._resolved_wait_morph()
        if morph_mode == "steady":
            return 0.0, 0.0, 0.0, 0.25, 0.0
        p = max(0.0, min(0.999, self.display_progress))
        lead_ramp = self._wait_approach_ramp(p) if self.is_playing else 0.0
        ready_w = 10.0 * (lead_ramp ** 1.25) * wait_k
        ready_h = 2.0 * lead_ramp * wait_k
        wobble_damp = 1.0 - 0.45 * lead_ramp
        b1 = math.sin(now_t * 1.45)
        b2 = math.sin(now_t * 0.88 + 0.8)
        raw_e = min(1.0, self.energy * 1.5) if self.is_playing else 0.0
        raw_b = min(1.0, (self.mini_bars[0] if self.mini_bars else 0.0) * 1.4) if self.is_playing else 0.0
        we = float(getattr(self, "_wait_e", raw_e))
        wb = float(getattr(self, "_wait_bass", raw_b))
        we += (raw_e - we) * 0.22
        wb += (raw_b - wb) * 0.26
        self._wait_e = we
        self._wait_bass = wb

        if morph_mode == "liquid":
            bw_add = max(-10.0, min(22.0, (12.0 * b1 + 4.0 * b2 + 4.5 * we) * wait_k * wobble_damp + ready_w))
            bh_add = max(-3.5, min(7.0, (-3.2 * b1 + 3.6 * b2 + 2.0 * we) * wait_k * wobble_damp + ready_h))
            r_morph = max(-2.5, min(4.5, (4.2 * (-b1) + 1.8 * b2) * wait_k * wobble_damp))
            wait_tilt = 0.018 * math.sin(now_t * 1.05) * wait_k * wobble_damp
            return bw_add, bh_add, r_morph, max(0.5 + 0.5 * b1, lead_ramp * 0.85), wait_tilt
        if morph_mode == "beat":
            hit = min(1.0, max(0.0, wb * 0.72 + we * 0.58) ** 0.88)
            bw_add = max(-6.0, min(20.0, (14.0 * hit + 2.5 * b1) * wait_k * wobble_damp + ready_w))
            bh_add = max(-2.5, min(6.5, (5.5 * hit - 1.2 * b1) * wait_k * wobble_damp + ready_h))
            r_morph = min(4.0, (3.8 * hit) * wait_k)
            return bw_add, bh_add, r_morph, max(hit, lead_ramp * 0.9, 0.25 * (0.5 + 0.5 * b1)), 0.0
        bw_add = max(-8.0, min(16.0, (8.5 * b1 + 2.8 * b2 + 3.2 * we) * wait_k * wobble_damp + ready_w))
        bh_add = max(-3.0, min(5.5, (-2.2 * b1 + 2.0 * b2 + 1.8 * we) * wait_k * wobble_damp + ready_h))
        r_morph = max(-2.0, min(3.5, (2.8 * (-b1) + 1.2 * b2) * wait_k * wobble_damp))
        return bw_add, bh_add, r_morph, max(0.5 + 0.5 * b1, lead_ramp * 0.85), 0.0

    @staticmethod
    def _soft_ember_rgb(col: tuple[float, float, float], pastel: float = 0.24) -> tuple[float, float, float]:
        mx = max(col[0], col[1], col[2], 0.001)
        lift = max(1.0, 0.78 / mx) if mx < 0.78 else 1.0
        r = min(1.0, col[0] * lift)
        g = min(1.0, col[1] * lift)
        b = min(1.0, col[2] * lift)
        return (
            r + (0.96 - r) * pastel,
            g + (0.96 - g) * pastel,
            b + (0.98 - b) * pastel,
        )

    @staticmethod
    def _draw_ember_spark(cr, sx: float, sy: float, scol: tuple[float, float, float], spark_r: float, lead_ramp: float, alpha: float) -> None:
        cr_s = min(1.0, scol[0] + (0.98 - scol[0]) * 0.42)
        cg_s = min(1.0, scol[1] + (0.98 - scol[1]) * 0.42)
        cb_s = min(1.0, scol[2] + (0.99 - scol[2]) * 0.42)
        halo_r = spark_r * (3.6 + 0.7 * lead_ramp)
        sg = cairo.RadialGradient(sx, sy, 0.0, sx, sy, halo_r)
        sg.add_color_stop_rgba(0.0, cr_s, cg_s, cb_s, min(1.0, (0.86 + 0.12 * lead_ramp) * alpha))
        sg.add_color_stop_rgba(0.28, cr_s, cg_s, cb_s, (0.64 + 0.16 * lead_ramp) * alpha)
        sg.add_color_stop_rgba(0.56, scol[0], scol[1], scol[2], (0.30 + 0.12 * lead_ramp) * alpha)
        sg.add_color_stop_rgba(1.0, scol[0], scol[1], scol[2], 0.0)
        cr.set_source(sg)
        cr.arc(sx, sy, halo_r, 0.0, 2.0 * math.pi)
        cr.fill()

    def draw_embers(self, cr, cx: float, cy: float, alpha: float, dot_spread: float = 18.0) -> None:
        if alpha <= 0.01:
            return
        t = time.monotonic()
        p = max(0.0, min(0.999, self.display_progress))
        e_spd = max(0.6, float(APP_SETTINGS.get("embers_speed", 2.5)))
        w_style = self._resolved_wait_style()

        raw_stops = (self.stops + [self.accent_rgb] * 3)[:3]
        s0, s1, s2 = (self._soft_ember_rgb(tuple(c), 0.22) for c in raw_stops)
        lead_ramp = self._wait_approach_ramp(p) if self.is_playing else 0.0
        half_w = max(34.0, min(48.0, dot_spread * 2.22))
        bands = [self.mini_bars[i] if i < len(self.mini_bars) else 0.0 for i in range(5)]
        e_live = min(1.0, self.energy * 1.45) if self.is_playing else 0.0
        bass = min(1.0, bands[0] * 1.35) if self.is_playing else 0.0

        def _col_at(u: float) -> tuple[float, float, float]:
            if u <= 0.5:
                f = u * 2.0
                a, b = s0, s1
            else:
                f = (u - 0.5) * 2.0
                a, b = s1, s2
            return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f)

        if w_style == "bars":
            n_bars = 9
            bar_w = 4.2
            gap = 4.4
            tot_w = n_bars * bar_w + (n_bars - 1) * gap
            bx0 = cx - tot_w * 0.5
            mid_i = (n_bars - 1) * 0.5
            prog_pos = p * (n_bars - 1)
            draw_rr = self.settings_panel.draw_rounded_rect
            for i in range(n_bars):
                u = i / (n_bars - 1)
                dist = abs(i - mid_i) / mid_i
                falloff = 1.0 - dist * 0.34
                b_idx = min(4, int(dist * 4.5))
                b_val = bands[b_idx] if self.is_playing else 0.0
                shimmer = 0.5 + 0.5 * math.sin(t * (e_spd * 1.4) - i * 0.72)
                is_passed = i <= prog_pos + 0.08
                is_frontier = abs(i - prog_pos) <= 0.62
                lit = 1.0 if is_passed else (0.55 if is_frontier else 0.0)
                if is_passed or is_frontier:
                    bh = (
                        max(6.5, min(22.0, (7.5 + 13.5 * b_val + 3.8 * shimmer + 3.2 * lead_ramp) * falloff))
                        if self.is_playing
                        else (6.0 + 3.0 * shimmer * falloff)
                    )
                else:
                    bh = max(4.2, min(8.2, (4.4 + 2.4 * b_val + 1.4 * shimmer) * falloff))
                col = _col_at(u)
                bx = bx0 + i * (bar_w + gap)
                by = cy - bh * 0.5
                if is_passed or is_frontier or (i == n_bars - 1 and lead_ramp > 0.08):
                    halo_a = (0.20 + 0.16 * b_val + (0.22 * lead_ramp if i == n_bars - 1 else 0.0)) * alpha
                    cr.set_source_rgba(col[0], col[1], col[2], halo_a)
                    draw_rr(cr, bx - 1.8, by - 1.8, bar_w + 3.6, bh + 3.6, (bar_w + 3.6) * 0.5)
                    cr.fill()
                if lit > 0.0:
                    fill_col = self._soft_ember_rgb(col, 0.28 if is_frontier else 0.14)
                    cr.set_source_rgba(
                        fill_col[0],
                        fill_col[1],
                        fill_col[2],
                        min(1.0, (0.72 + 0.20 * lit) * alpha),
                    )
                else:
                    end_boost = (0.26 * lead_ramp) if i == n_bars - 1 else 0.0
                    cr.set_source_rgba(col[0], col[1], col[2], (0.22 + end_boost) * alpha)
                draw_rr(cr, bx, by, bar_w, bh, bar_w * 0.5)
                cr.fill()
            fx = bx0 + prog_pos * (bar_w + gap) + bar_w * 0.5
            self._draw_ember_spark(cr, fx, cy, _col_at(p), 2.1 + 0.6 * bass + 0.7 * lead_ramp, lead_ramp, alpha * 0.72)
            return

        if w_style == "orb":
            # Tilted progress orbital ring: soft pastel arc fills 0 -> 360 deg toward 12 o'clock beacon
            rx = max(23.0, min(32.0, half_w * 0.68 + 2.5 * bass))
            ry = 10.2 + 1.8 * e_live
            start_ang = -math.pi * 0.5
            sweep = max(0.03, p) * 2.0 * math.pi
            head_ang = start_ang + sweep
            cr.save()
            cr.translate(cx, cy)
            cr.rotate(-0.12 + 0.05 * math.sin(t * e_spd * 0.65))

            cr.save()
            cr.scale(1.0, ry / rx)
            cr.set_source_rgba(s1[0], s1[1], s1[2], 0.24 * alpha)
            cr.set_line_width(1.6)
            cr.arc(0.0, 0.0, rx, 0.0, 2.0 * math.pi)
            cr.stroke()

            c_head = _col_at(p)
            arc_g = cairo.LinearGradient(-rx, 0.0, rx, 0.0)
            arc_g.add_color_stop_rgba(0.0, s0[0], s0[1], s0[2], 0.88 * alpha)
            arc_g.add_color_stop_rgba(0.5, s1[0], s1[1], s1[2], 0.92 * alpha)
            arc_g.add_color_stop_rgba(1.0, c_head[0], c_head[1], c_head[2], 0.95 * alpha)
            cr.set_source_rgba(c_head[0], c_head[1], c_head[2], (0.24 + 0.22 * lead_ramp) * alpha)
            cr.set_line_width(5.0)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.arc(0.0, 0.0, rx, start_ang, head_ang)
            cr.stroke_preserve()
            cr.set_source(arc_g)
            cr.set_line_width(2.3 + 0.5 * lead_ramp)
            cr.stroke()
            cr.restore()

            # 12 o'clock arrival gate marker (soft pastel tint)
            gate_x, gate_y = math.cos(start_ang) * rx, math.sin(start_ang) * ry
            self._draw_ember_spark(cr, gate_x, gate_y, s2, 1.8 + 1.0 * lead_ramp, lead_ramp, (0.42 + 0.54 * lead_ramp) * alpha)

            hx, hy = math.cos(head_ang) * rx, math.sin(head_ang) * ry
            self._draw_ember_spark(cr, hx, hy, c_head, 2.8 + 0.8 * bass + 0.9 * lead_ramp, lead_ramp, alpha)

            # Soft ambient aurora mist in the center (no stark dot competing with orbital spark)
            core_r = 9.0 + 4.0 * e_live + 3.0 * lead_ramp + 0.8 * math.sin(t * e_spd * 1.8)
            core_g = cairo.RadialGradient(0.0, 0.0, 0.0, 0.0, 0.0, core_r)
            core_g.add_color_stop_rgba(0.0, c_head[0], c_head[1], c_head[2], (0.34 + 0.22 * e_live + 0.22 * lead_ramp) * alpha)
            core_g.add_color_stop_rgba(0.55, s1[0], s1[1], s1[2], (0.14 + 0.10 * e_live) * alpha)
            core_g.add_color_stop_rgba(1.0, s1[0], s1[1], s1[2], 0.0)
            cr.set_source(core_g)
            cr.arc(0.0, 0.0, core_r, 0.0, 2.0 * math.pi)
            cr.fill()
            cr.restore()
            return

        if w_style == "dots":
            # Classic 3 Apple-style sequential countdown dots in soft pastel theme glow
            spread = max(14.5, min(21.5, dot_spread))
            for idx, mult in enumerate((-1.0, 0.0, 1.0)):
                seg_start = idx / 3.0
                seg_end = (idx + 1) / 3.0
                raw_lit = max(0.0, min(1.0, (p - seg_start) / (seg_end - seg_start)))
                lit = raw_lit * raw_lit * (3.0 - 2.0 * raw_lit)
                settle = 1.0 - lit
                wave = math.sin(t * e_spd - idx * 0.85)
                dy = -2.2 * wave * settle
                dx = cx + mult * spread
                col = _col_at(idx * 0.5)
                rad = 4.1 + 1.0 * lit + 0.35 * (0.5 + 0.5 * wave) * settle + (0.65 * lead_ramp if idx == 2 else 0.0)
                if lit > 0.05 or (idx == 2 and lead_ramp > 0.05):
                    halo_k = max(lit, 0.6 * lead_ramp if idx == 2 else 0.0)
                    glow = cairo.RadialGradient(dx, cy + dy, 0.0, dx, cy + dy, rad * (2.6 + 0.5 * lead_ramp))
                    gcol = self._soft_ember_rgb(col, 0.34)
                    glow.add_color_stop_rgba(0.0, gcol[0], gcol[1], gcol[2], (0.42 * halo_k) * alpha)
                    glow.add_color_stop_rgba(0.55, col[0], col[1], col[2], (0.20 * halo_k) * alpha)
                    glow.add_color_stop_rgba(1.0, col[0], col[1], col[2], 0.0)
                    cr.set_source(glow)
                    cr.arc(dx, cy + dy, rad * (2.6 + 0.5 * lead_ramp), 0.0, 2.0 * math.pi)
                    cr.fill()
                dot_col = self._soft_ember_rgb(col, 0.30 * lit)
                dot_alpha = (0.28 + 0.64 * lit + 0.10 * (0.5 + 0.5 * wave) * settle) * alpha
                cr.set_source_rgba(dot_col[0], dot_col[1], dot_col[2], min(1.0, dot_alpha))
                cr.arc(dx, cy + dy, rad, 0.0, 2.0 * math.pi)
                cr.fill()
            return

        # Default "wave": muted pastel future track + soft luminous filled waveform + finish beacon
        n_pts = 28

        def _wave_y(u: float, phase: float, amp_scale: float, freq: float) -> float:
            env = math.sin(u * math.pi) ** 1.20
            b_idx = min(4, int(u * 4.99))
            b_val = bands[b_idx]
            amp = (2.6 + 6.8 * e_live + 4.8 * b_val + 2.4 * lead_ramp) * amp_scale
            if not self.is_playing:
                amp = 2.0 * amp_scale
            return cy + math.sin(u * freq * math.pi + phase) * math.cos(u * 2.2 * math.pi - phase * 0.45) * amp * env

        def _trace_wave(pts: list[tuple[float, float]]) -> None:
            cr.new_path()
            cr.move_to(pts[0][0], pts[0][1])
            cur_x, cur_y = pts[0]
            for i in range(1, len(pts) - 1):
                qx, qy = pts[i]
                mx = (qx + pts[i + 1][0]) * 0.5
                my = (qy + pts[i + 1][1]) * 0.5
                cr.curve_to(
                    cur_x + (qx - cur_x) * (2.0 / 3.0),
                    cur_y + (qy - cur_y) * (2.0 / 3.0),
                    mx + (qx - mx) * (2.0 / 3.0),
                    my + (qy - my) * (2.0 / 3.0),
                    mx,
                    my,
                )
                cur_x, cur_y = mx, my
            cr.line_to(pts[-1][0], pts[-1][1])

        sx = cx - half_w + p * (half_w * 2.0)
        end_x = cx + half_w
        c_p = _col_at(p)
        c_core = self._soft_ember_rgb(c_p, 0.42)
        layers = (
            (-t * e_spd * 1.15 + 1.4, 0.72, 3.2, 0.50, 3.6),
            (t * e_spd * 1.65, 1.00, 4.2, 0.96, 2.2),
        )
        for phase, amp_sc, freq, base_op, core_lw in layers:
            pts = [
                (cx - half_w + (i / (n_pts - 1)) * (half_w * 2.0), _wave_y(i / (n_pts - 1), phase, amp_sc, freq))
                for i in range(n_pts)
            ]

            cr.save()
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.set_line_join(cairo.LINE_JOIN_ROUND)
            _trace_wave(pts)
            cr.set_source_rgba(s1[0], s1[1], s1[2], 0.22 * base_op * alpha)
            cr.set_line_width(max(1.2, core_lw * 0.7))
            cr.stroke()

            cr.rectangle(cx - half_w - 6.0, cy - 22.0, max(2.0, sx - (cx - half_w) + 6.0), 44.0)
            cr.clip()
            wgrad = cairo.LinearGradient(cx - half_w, cy, end_x, cy)
            wgrad.add_color_stop_rgba(0.0, s0[0], s0[1], s0[2], base_op * alpha)
            wgrad.add_color_stop_rgba(0.5, s1[0], s1[1], s1[2], base_op * alpha)
            wgrad.add_color_stop_rgba(1.0, s2[0], s2[1], s2[2], base_op * alpha)

            _trace_wave(pts)
            cr.set_source_rgba(s1[0], s1[1], s1[2], 0.24 * base_op * alpha)
            cr.set_line_width(core_lw * 3.2)
            cr.stroke_preserve()
            cr.set_source(wgrad)
            cr.set_line_width(core_lw)
            cr.stroke_preserve()
            if amp_sc > 0.9:
                cr.set_source_rgba(c_core[0], c_core[1], c_core[2], (0.38 + 0.28 * e_live + 0.20 * lead_ramp) * alpha)
                cr.set_line_width(1.1)
                cr.stroke()
            else:
                cr.new_path()
            cr.restore()

        self._draw_ember_spark(cr, end_x, cy, s2, 1.8 + 1.0 * lead_ramp, lead_ramp, (0.44 + 0.52 * lead_ramp) * alpha)

        sy = _wave_y(p, t * e_spd * 1.65, 1.00, 4.2)
        self._draw_ember_spark(cr, sx, sy, c_p, 2.7 + 1.0 * e_live + 1.1 * lead_ramp, lead_ramp, alpha)

    def draw_idle_spinner(self, cr, cx: float, cy: float, alpha: float, fg_rgb) -> None:
        if alpha <= 0.01:
            return
        t = time.monotonic()
        r_c, g_c, b_c = self.accent_rgb
        draw_rr = self.settings_panel.draw_rounded_rect

        aura_r = 46.0 + min(22.0, self.energy * 36.0)
        aura = cairo.RadialGradient(cx, cy - 4.0, 4.0, cx, cy - 4.0, aura_r)
        aura.add_color_stop_rgba(0.0, r_c, g_c, b_c, (0.20 + min(0.18, self.energy * 0.28)) * alpha)
        aura.add_color_stop_rgba(1.0, r_c, g_c, b_c, 0.0)
        cr.set_source(aura)
        cr.arc(cx, cy - 4.0, aura_r, 0.0, 2.0 * math.pi)
        cr.fill()

        n_bars = 9
        bar_w = 5.0
        gap = 6.0
        total_w = n_bars * bar_w + (n_bars - 1) * gap
        x0 = cx - total_w * 0.5
        mid_i = (n_bars - 1) * 0.5
        for i in range(n_bars):
            dist = abs(i - mid_i) / mid_i
            falloff = 1.0 - dist * 0.52
            if self.lyrics_loading:
                wave = 0.5 + 0.5 * math.sin(t * 5.2 - i * 0.58)
                bh = (10.0 + 30.0 * wave) * falloff
                ba = (0.38 + 0.54 * wave) * alpha
            elif self.is_playing:
                mb_idx = min(len(self.mini_bars) - 1, int(abs(i - mid_i)))
                live = self.mini_bars[mb_idx] if self.mini_bars else 0.0
                shimmer = 0.5 + 0.5 * math.sin(t * 2.8 - i * 0.65)
                bh = max(6.0, (8.0 + 44.0 * live + 8.0 * shimmer) * falloff)
                ba = (0.52 + 0.44 * min(1.0, live * 1.4 + 0.2 * shimmer)) * alpha
            else:
                bh = 6.0 + 6.0 * falloff
                ba = 0.36 * alpha
            bx = x0 + i * (bar_w + gap)
            by = (cy - 4.0) - bh * 0.5
            col_r = r_c * 0.55 + fg_rgb[0] * 0.45
            col_g = g_c * 0.55 + fg_rgb[1] * 0.45
            col_b = b_c * 0.55 + fg_rgb[2] * 0.45
            cr.set_source_rgba(col_r, col_g, col_b, ba)
            draw_rr(cr, bx, by, bar_w, bh, bar_w * 0.5)
            cr.fill()

        label = tr("searching_lyrics") if self.lyrics_loading else tr("no_lyrics")
        self.renderer.draw_sub_text(cr, label, cx, cy + 40.0, 220.0, 0.58 * alpha, self.meta_font_desc, fg_rgb)

    def _draw_media_controls(
        self,
        cr,
        pill_x: float,
        pill_w: float,
        cx: float,
        pill_y: float,
        pill_h: float,
        exp_a: float,
        alpha: float,
        fg_rgb: tuple[float, float, float],
    ) -> None:
        a = exp_a * alpha * (1.0 - self._sync_drawer_anim)
        if a <= 0.02:
            return
        r_c, g_c, b_c = self.accent_rgb
        ctrl_y = pill_y + pill_h - 24.0
        play_k = self._anim_val("ctrl_playing", 1.0 if self.is_playing else 0.0)

        div_w = 186.0
        div = cairo.LinearGradient(cx - div_w * 0.5, ctrl_y - 17.0, cx + div_w * 0.5, ctrl_y - 17.0)
        div.add_color_stop_rgba(0.0, fg_rgb[0], fg_rgb[1], fg_rgb[2], 0.0)
        div.add_color_stop_rgba(0.5, fg_rgb[0], fg_rgb[1], fg_rgb[2], 0.14 * a)
        div.add_color_stop_rgba(1.0, fg_rgb[0], fg_rgb[1], fg_rgb[2], 0.0)
        cr.set_source(div)
        cr.set_line_width(1.0)
        cr.move_to(cx - div_w * 0.5, ctrl_y - 17.0)
        cr.line_to(cx + div_w * 0.5, ctrl_y - 17.0)
        cr.stroke()

        if self.track_duration > 1.0 and pill_w >= 260.0:
            cur_s = _fmt_time(min(self.track_duration, max(0.0, self.player_pos)))
            tot_s = _fmt_time(self.track_duration)
            self.renderer.draw_sub_text(
                cr, cur_s, pill_x + 20.0, ctrl_y, 54.0, 0.56 * a, self.meta_font_desc, fg_rgb, Pango.Alignment.LEFT
            )
            self.renderer.draw_sub_text(
                cr, tot_s, pill_x + pill_w - 44.0, ctrl_y, 52.0, 0.50 * a, self.meta_font_desc, fg_rgb, Pango.Alignment.CENTER
            )

        draw_rr = self.settings_panel.draw_rounded_rect
        for act, bx, rad in (("prev", cx - 50.0, 14.0), ("play_pause", cx, 16.0), ("next", cx + 50.0, 14.0)):
            hov = self._anim_val(f"hov_ctrl_{act}", 1.0 if self._hover_ctrl == act else 0.0)
            pulse = self._ctrl_pulse.get(act, 0.0)
            nudge_x = (-3.2 if act == "prev" else (3.2 if act == "next" else 0.0)) * math.sin(pulse * math.pi)
            sc = (1.0 + 0.12 * hov) * (1.0 - 0.14 * math.sin(pulse * math.pi))
            self._ctrl_hitboxes.append((act, (bx - rad - 3.0, ctrl_y - rad - 2.0, (rad + 3.0) * 2.0, (rad + 2.0) * 2.0)))

            cr.save()
            cr.translate(bx + nudge_x, ctrl_y)
            cr.scale(sc, sc)
            if act == "play_pause":
                aura_r = rad + 6.0 + min(6.0, self.energy * 10.0)
                aura = cairo.RadialGradient(0.0, 0.0, rad * 0.5, 0.0, 0.0, aura_r)
                aura.add_color_stop_rgba(0.0, r_c, g_c, b_c, (0.18 + 0.16 * hov + min(0.16, self.energy * 0.22)) * a)
                aura.add_color_stop_rgba(1.0, r_c, g_c, b_c, 0.0)
                cr.set_source(aura)
                cr.arc(0.0, 0.0, aura_r, 0.0, math.pi * 2.0)
                cr.fill()
                cr.set_source_rgba(r_c * 0.65 + 0.35, g_c * 0.65 + 0.35, b_c * 0.65 + 0.35, (0.16 + 0.18 * hov + 0.14 * pulse) * a)
                cr.arc(0.0, 0.0, rad, 0.0, math.pi * 2.0)
                cr.fill()
                cr.set_source_rgba(fg_rgb[0], fg_rgb[1], fg_rgb[2], (0.20 + 0.24 * hov) * a)
                cr.set_line_width(1.0)
                cr.arc(0.0, 0.0, rad, 0.0, math.pi * 2.0)
                cr.stroke()
            elif hov > 0.01 or pulse > 0.01:
                cr.set_source_rgba(fg_rgb[0], fg_rgb[1], fg_rgb[2], (0.11 * hov + 0.12 * pulse) * a)
                cr.arc(0.0, 0.0, rad, 0.0, math.pi * 2.0)
                cr.fill()

            fg_a = (0.76 + 0.24 * hov if act != "play_pause" else 0.92 + 0.08 * hov) * a
            if act == "prev":
                cr.set_source_rgba(fg_rgb[0], fg_rgb[1], fg_rgb[2], fg_a)
                draw_rr(cr, -6.2, -5.0, 2.0, 10.0, 0.9)
                cr.fill()
                cr.move_to(-3.2, 0.0)
                cr.line_to(5.2, -5.2)
                cr.line_to(5.2, 5.2)
                cr.close_path()
                cr.fill()
            elif act == "next":
                cr.set_source_rgba(fg_rgb[0], fg_rgb[1], fg_rgb[2], fg_a)
                cr.move_to(3.2, 0.0)
                cr.line_to(-5.2, -5.2)
                cr.line_to(-5.2, 5.2)
                cr.close_path()
                cr.fill()
                draw_rr(cr, 4.2, -5.0, 2.0, 10.0, 0.9)
                cr.fill()
            else:
                if play_k > 0.02:
                    cr.save()
                    cr.scale(0.65 + 0.35 * play_k, 0.65 + 0.35 * play_k)
                    cr.set_source_rgba(fg_rgb[0], fg_rgb[1], fg_rgb[2], fg_a * play_k)
                    draw_rr(cr, -4.4, -5.4, 3.0, 10.8, 1.2)
                    cr.fill()
                    draw_rr(cr, 1.4, -5.4, 3.0, 10.8, 1.2)
                    cr.fill()
                    cr.restore()
                if (1.0 - play_k) > 0.02:
                    pk_inv = 1.0 - play_k
                    cr.save()
                    cr.scale(0.65 + 0.35 * pk_inv, 0.65 + 0.35 * pk_inv)
                    cr.set_source_rgba(fg_rgb[0], fg_rgb[1], fg_rgb[2], fg_a * pk_inv)
                    cr.move_to(-3.4, -5.8)
                    cr.line_to(5.8, 0.0)
                    cr.line_to(-3.4, 5.8)
                    cr.close_path()
                    cr.fill()
                    cr.restore()
            cr.restore()

    def _draw_sync_drawer(
        self,
        cr,
        pill_x: float,
        pill_w: float,
        pill_y: float,
        pill_h: float,
        exp_a: float,
        alpha: float,
        fg_rgb: tuple[float, float, float],
    ) -> None:
        self._sync_hitboxes = []
        a = exp_a * alpha * self._sync_drawer_anim
        if a <= 0.02:
            return
        r_c, g_c, b_c = self.accent_rgb
        bx0 = pill_x + 20.0
        inner_w = max(240.0, pill_w - 40.0)
        y1 = pill_y + pill_h - 36.0

        div_w = min(280.0, inner_w)
        dx0 = pill_x + (pill_w - div_w) * 0.5
        div = cairo.LinearGradient(dx0, y1 - 8.0, dx0 + div_w, y1 - 8.0)
        div.add_color_stop_rgba(0.0, fg_rgb[0], fg_rgb[1], fg_rgb[2], 0.0)
        div.add_color_stop_rgba(0.5, fg_rgb[0], fg_rgb[1], fg_rgb[2], 0.14 * a)
        div.add_color_stop_rgba(1.0, fg_rgb[0], fg_rgb[1], fg_rgb[2], 0.0)
        cr.set_source(div)
        cr.set_line_width(1.0)
        cr.move_to(dx0, y1 - 8.0)
        cr.line_to(dx0 + div_w, y1 - 8.0)
        cr.stroke()

        ms_u = tr("ms_unit")
        if self.track_sync_ms != 0:
            center_lbl = f"{self.track_sync_ms:+d} {ms_u}"
        elif abs(self.auto_sync_ms) >= 35:
            center_lbl = f"{tr('src_auto')} {self.auto_sync_ms:+d}"
        else:
            center_lbl = f"0 {ms_u}"

        gap = 5.0
        row1_specs = [
            ("delta_-250", "−250", 0.72),
            ("delta_-50", "−50", 0.66),
            ("status", center_lbl, 1.30),
            ("delta_+50", "+50", 0.66),
            ("delta_+250", "+250", 0.72),
            ("reset_sync", "0", 0.52),
            ("make_global", tr("apply_global_sync"), 0.96),
        ]
        tot_w1 = sum(w for _, _, w in row1_specs)
        avail1 = inner_w - gap * (len(row1_specs) - 1)
        cx_cur = bx0
        for act, lbl, weight in row1_specs:
            cw = avail1 * (weight / tot_w1)
            is_stat = act == "status"
            hov = self._anim_val(f"hov_sy_{act}", 1.0 if self._hover_sync_act == act else 0.0)
            if is_stat:
                cr.set_source_rgba(r_c, g_c, b_c, 0.14 * a)
                rounded_rect(cr, cx_cur, y1, cw, 24.0, 7.5)
                cr.fill()
                cr.set_source_rgba(r_c, g_c, b_c, 0.30 * a)
                cr.set_line_width(1.0)
                rounded_rect(cr, cx_cur, y1, cw, 24.0, 7.5)
                cr.stroke()
            else:
                cr.set_source_rgba(fg_rgb[0], fg_rgb[1], fg_rgb[2], (0.06 + 0.08 * hov) * a)
                rounded_rect(cr, cx_cur, y1, cw, 24.0, 7.5)
                cr.fill()
                if hov > 0.02:
                    cr.set_source_rgba(fg_rgb[0], fg_rgb[1], fg_rgb[2], 0.16 * hov * a)
                    cr.set_line_width(1.0)
                    rounded_rect(cr, cx_cur, y1, cw, 24.0, 7.5)
                    cr.stroke()
                self._sync_hitboxes.append((act, (cx_cur, y1, cw, 24.0)))
            self.renderer.draw_sub_text(
                cr, lbl, cx_cur + cw * 0.5, y1 + 12.0, cw - 6.0, (0.94 if is_stat else (0.78 + 0.18 * hov)) * a, self.meta_font_desc, fg_rgb
            )
            cx_cur += cw + gap

    def _sync_fonts(self) -> None:
        fam = str(APP_SETTINGS.get("font_family") or "").strip() or "Adwaita Sans"
        raw_sz = int(APP_SETTINGS.get("font_size") or 0)
        key = (fam, raw_sz)
        if getattr(self, "_font_key", None) == key:
            return
        self._font_key = key
        base = float(raw_sz) if raw_sz > 0 else 11.5
        self.font_desc = Pango.FontDescription(f"{fam} SemiBold {base:g}")
        self.exp_font_desc = Pango.FontDescription(f"{fam} Bold {base + 1.5:g}")
        self.sub_font_desc = Pango.FontDescription(f"{fam} SemiBold {max(8.5, base - 0.5):g}")
        self.bg_font_desc = Pango.FontDescription(f"{fam} Medium Italic {max(8.0, base - 1.5):g}")
        self.meta_font_desc = Pango.FontDescription("Adwaita Sans Medium 9.5")

    def _draw_expanded_context(
        self,
        cr,
        pill_x: float,
        pill_y: float,
        pill_w: float,
        pill_h: float,
        cx: float,
        cy: float,
        exp: float,
        lp: float,
        alpha: float,
        fg_rgb: tuple[float, float, float],
        use_dark_ink: bool,
    ) -> None:
        exp_a = exp * (1.0 - self.settings_anim)
        r_c, g_c, b_c = self.accent_rgb
        has_cov = self.cover_surf is not None
        cov_pad = 36.0 if has_cov else 0.0
        right_pad = 68.0
        exp_tw = max(140.0, pill_w - right_pad - max(32.0, cov_pad + 20.0))
        hdr_cx = pill_x + (16.0 + cov_pad if has_cov else right_pad * 0.5) + exp_tw * 0.5
        if not has_cov:
            hdr_cx = cx
            exp_tw = max(140.0, pill_w - 148.0)
        bg_push = 16.0 * self.bg_anim

        if has_cov:
            cov_sz = 28.0
            cov_x = pill_x + 16.0
            cov_y = pill_y + 7.0
            cov_aura = cairo.RadialGradient(cov_x + cov_sz * 0.5, cov_y + cov_sz * 0.5, 4.0, cov_x + cov_sz * 0.5, cov_y + cov_sz * 0.5, 38.0)
            cov_aura.add_color_stop_rgba(0.0, r_c, g_c, b_c, 0.22 * exp_a * alpha)
            cov_aura.add_color_stop_rgba(1.0, r_c, g_c, b_c, 0.0)
            cr.set_source(cov_aura)
            cr.arc(cov_x + cov_sz * 0.5, cov_y + cov_sz * 0.5, 38.0, 0.0, math.pi * 2.0)
            cr.fill()
            cr.save()
            rounded_rect(cr, cov_x, cov_y, cov_sz, cov_sz, 7.0)
            cr.clip_preserve()
            cw = self.cover_surf.get_width() or 72
            ch = self.cover_surf.get_height() or 72
            cr.translate(cov_x, cov_y)
            cr.scale(cov_sz / cw, cov_sz / ch)
            cr.set_source_surface(self.cover_surf, 0.0, 0.0)
            cr.paint_with_alpha(0.95 * exp_a * alpha)
            cr.restore()
            cr.set_source_rgba(fg_rgb[0], fg_rgb[1], fg_rgb[2], 0.24 * exp_a * alpha)
            cr.set_line_width(1.0)
            rounded_rect(cr, cov_x, cov_y, cov_sz, cov_sz, 7.0)
            cr.stroke()

        header = self.track_label
        if header and self.source_label:
            header = f"{header}  ·  {self.source_label}"
        tl_col = fg_rgb if use_dark_ink else (r_c * 0.5 + 0.48, g_c * 0.5 + 0.48, b_c * 0.5 + 0.48)
        tl_base_a = (0.68 if use_dark_ink else 0.80) * exp_a * alpha
        if self._track_fade < 0.999 and self._prev_track_label:
            prev_h = self._prev_track_label
            if self._prev_source_label:
                prev_h = f"{prev_h}  ·  {self._prev_source_label}"
            self.renderer.draw_sub_text(
                cr, prev_h, hdr_cx, pill_y + 20.0 - 3.0 * self._track_fade, exp_tw, tl_base_a * (1.0 - self._track_fade), self.meta_font_desc, tl_col
            )
        if header:
            self.renderer.draw_sub_text(
                cr, header, hdr_cx, pill_y + 20.0 + 3.0 * (1.0 - self._track_fade), exp_tw, tl_base_a * self._track_fade, self.meta_font_desc, tl_col
            )

        sx, sy = pill_x + pill_w - 62.0, pill_y + 10.0
        scx, scy = sx + 10.0, sy + 10.0
        self._sync_btn_rect = (scx - 15.0, scy - 15.0, 30.0, 30.0)
        sb_hov = self._anim_val("hov_sync_btn", 1.0 if self._hover_sync_btn else 0.0)
        sb_on = self._sync_drawer_anim
        has_off = (self.track_sync_ms != 0) or (abs(self.auto_sync_ms) >= 35)
        if max(sb_hov, sb_on) > 0.02:
            cr.set_source_rgba(
                r_c if sb_on > 0.2 else fg_rgb[0],
                g_c if sb_on > 0.2 else fg_rgb[1],
                b_c if sb_on > 0.2 else fg_rgb[2],
                (0.14 * sb_hov + 0.16 * sb_on) * exp_a * alpha,
            )
            cr.arc(scx, scy, 13.0, 0.0, math.pi * 2.0)
            cr.fill()
        cr.save()
        cr.translate(scx, scy)
        cr.rotate(sb_on * (math.pi * 0.35) + 0.25 * sb_hov)
        ic_col = (r_c, g_c, b_c) if (sb_on > 0.25 or has_off) else fg_rgb
        cr.set_source_rgba(ic_col[0], ic_col[1], ic_col[2], (0.58 + 0.36 * max(sb_hov, sb_on)) * exp_a * alpha)
        cr.set_line_width(1.35)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        for a0, a1 in ((0.35, math.pi - 0.15), (math.pi + 0.35, 2.0 * math.pi - 0.15)):
            cr.new_sub_path()
            cr.arc(0.0, 0.0, 5.4, a0, a1)
            cr.stroke()
            tip_x = math.cos(a1) * 5.4
            tip_y = math.sin(a1) * 5.4
            tx_in = math.cos(a1) * 3.1
            ty_in = math.sin(a1) * 3.1
            tx_bak = math.cos(a1 - 0.38) * 7.2
            ty_bak = math.sin(a1 - 0.38) * 7.2
            cr.move_to(tx_in, ty_in)
            cr.line_to(tip_x, tip_y)
            cr.line_to(tx_bak, ty_bak)
            cr.stroke()
        cr.restore()
        if has_off and sb_on < 0.5:
            cr.set_source_rgba(r_c, g_c, b_c, 0.90 * (1.0 - sb_on) * exp_a * alpha)
            cr.arc(scx + 6.8, scy - 6.2, 2.0, 0.0, math.pi * 2.0)
            cr.fill()

        gx, gy = pill_x + pill_w - 31.0, pill_y + 10.0
        gcx, gcy = gx + 10.0, gy + 10.0
        self._gear_rect = (gcx - 15.0, gcy - 15.0, 30.0, 30.0)
        gear_hov = self._anim_val("hov_gear", 1.0 if self._hover_gear else 0.0)
        if gear_hov > 0.02:
            cr.set_source_rgba(fg_rgb[0], fg_rgb[1], fg_rgb[2], 0.14 * gear_hov * exp_a * alpha)
            cr.arc(gcx, gcy, 13.0, 0.0, math.pi * 2.0)
            cr.fill()
        cr.save()
        cr.translate(gcx, gcy)
        cr.rotate(0.45 * gear_hov)
        cr.set_source_rgba(fg_rgb[0], fg_rgb[1], fg_rgb[2], (0.58 + 0.34 * gear_hov) * exp_a * alpha)
        cr.set_line_width(1.35)
        for ti in range(6):
            ang = ti * (math.pi / 3.0)
            cr.move_to(math.cos(ang) * 4.2, math.sin(ang) * 4.2)
            cr.line_to(math.cos(ang) * 6.2, math.sin(ang) * 6.2)
        cr.stroke()
        cr.arc(0.0, 0.0, 3.6, 0.0, math.pi * 2.0)
        cr.stroke()
        cr.restore()

        scroll_dy = self._scroll_y
        p2 = self.prev_lines[0] if len(self.prev_lines) > 1 else ""
        p1 = self.prev_lines[1] if len(self.prev_lines) > 1 else self.prev_line
        ctx_slots = [
            (0, p2, cy - 62.0 + scroll_dy, (0.55 - 0.20 * lp), 0.88 - 0.04 * lp),
            (1, p1, cy - 31.0 + scroll_dy, (0.95 - 0.40 * lp), 1.01 - 0.13 * lp),
            (2, self.next_lines[0] if len(self.next_lines) > 0 else "", cy + 31.0 + bg_push + scroll_dy, (0.36 + 0.24 * lp), 0.84 + 0.04 * lp),
            (3, self.next_lines[1] if len(self.next_lines) > 1 else "", cy + 62.0 + bg_push + scroll_dy, (0.20 + 0.20 * lp), 0.82 + 0.02 * lp),
            (4, self.next_lines[2] if len(self.next_lines) > 2 else "", cy + 93.0 + bg_push + scroll_dy, 0.24 * lp, 0.82),
        ]
        can_pick = (1.0 - self.settings_anim) > 0.5 and exp > 0.5
        bot_limit = pill_y + pill_h - 42.0
        ctx_tw = pill_w - 58.0
        for slot_i, ltxt, ly, la, lsc in ctx_slots:
            if not ltxt:
                continue
            top_d = max(0.0, min(1.0, (ly - (pill_y + 34.0)) / 24.0))
            bot_d = max(0.0, min(1.0, (bot_limit - ly) / 24.0))
            edge_fade = min(top_d, bot_d)
            if edge_fade <= 0.01:
                continue
            lt = self._line_times[slot_i] if slot_i < len(self._line_times) else None
            is_hov = can_pick and (self._hover_lyric_idx == slot_i) and (lt is not None)
            if is_hov:
                cr.set_source_rgba(fg_rgb[0], fg_rgb[1], fg_rgb[2], 0.09 * exp_a * alpha * edge_fade)
                rounded_rect(cr, pill_x + 18.0, ly - 13.0, pill_w - 36.0, 26.0, 8.0)
                cr.fill()
            self.renderer.draw_sub_text(
                cr, ltxt, cx, ly, ctx_tw, min(0.98, la * edge_fade + (0.28 if is_hov else 0.0)) * exp_a * alpha, self.exp_font_desc, fg_rgb, scale=lsc
            )
            if is_hov and lt is not None:
                self.renderer.draw_sub_text(
                    cr, _fmt_time(lt), pill_x + pill_w - 40.0, ly, 38.0, 0.68 * exp_a * alpha * edge_fade, self.meta_font_desc, fg_rgb
                )
            if can_pick and lt is not None:
                self._lyric_hitboxes.append((slot_i, (pill_x + 18.0, ly - 13.0, pill_w - 36.0, 26.0), lt))

    def _draw_progress_bar(
        self,
        cr,
        pill_x: float,
        pill_y: float,
        pill_w: float,
        pill_h: float,
        pill_r: float,
        exp_ctrl_a: float,
        alpha: float,
        fg_rgb: tuple[float, float, float],
    ) -> None:
        if self.track_duration <= 1.0:
            self._prog_rect = None
            return
        r_c, g_c, b_c = self.accent_rgb
        s0, s1, s2 = (self.stops + [self.accent_rgb] * 3)[:3]
        prog_t = max(0.0, min(1.0, self.player_pos / self.track_duration))
        self._prog_rect = (pill_x + 4.0, pill_y + pill_h - 14.0, pill_w - 8.0, 14.0)
        hov_p = self._prog_hover_anim
        cr.save()
        rounded_rect(cr, pill_x, pill_y, pill_w, pill_h, pill_r)
        cr.clip()
        bar_h = 2.5 + 2.2 * hov_p
        bar_y = pill_y + pill_h - bar_h
        cr.set_source_rgba(fg_rgb[0], fg_rgb[1], fg_rgb[2], (0.10 + 0.08 * hov_p) * exp_ctrl_a * alpha)
        cr.rectangle(pill_x, bar_y, pill_w, bar_h)
        cr.fill()
        if prog_t > 0.001:
            fill_w = pill_w * prog_t
            pg = cairo.LinearGradient(pill_x, 0.0, pill_x + pill_w, 0.0)
            pg.add_color_stop_rgba(0.0, min(1.0, s0[0] + 0.14), min(1.0, s0[1] + 0.14), min(1.0, s0[2] + 0.14), 0.86 * exp_ctrl_a * alpha)
            pg.add_color_stop_rgba(0.5, min(1.0, s1[0] + 0.14), min(1.0, s1[1] + 0.14), min(1.0, s1[2] + 0.14), 0.90 * exp_ctrl_a * alpha)
            pg.add_color_stop_rgba(1.0, min(1.0, s2[0] + 0.16), min(1.0, s2[1] + 0.16), min(1.0, s2[2] + 0.16), 0.94 * exp_ctrl_a * alpha)
            cr.set_source(pg)
            cr.rectangle(pill_x, bar_y, fill_w, bar_h)
            cr.fill()
            if hov_p > 0.05:
                hx = pill_x + fill_w
                hg = cairo.RadialGradient(hx, bar_y + bar_h * 0.5, 0.5, hx, bar_y + bar_h * 0.5, 9.0 * hov_p)
                hg.add_color_stop_rgba(0.0, r_c, g_c, b_c, 0.45 * hov_p * exp_ctrl_a * alpha)
                hg.add_color_stop_rgba(1.0, r_c, g_c, b_c, 0.0)
                cr.set_source(hg)
                cr.arc(hx, bar_y + bar_h * 0.5, 9.0 * hov_p, 0.0, math.pi * 2.0)
                cr.fill()
                cr.set_source_rgba(0.98, 0.99, 1.0, 0.95 * hov_p * exp_ctrl_a * alpha)
                cr.arc(hx, bar_y + bar_h * 0.5, 3.6 * hov_p, 0.0, math.pi * 2.0)
                cr.fill()
        cr.restore()
        if hov_p > 0.08:
            hx_clamped = max(pill_x + 24.0, min(pill_x + pill_w - 24.0, self._prog_hover_x or (pill_x + pill_w * prog_t)))
            frac_h = max(0.0, min(1.0, (hx_clamped - pill_x) / max(1.0, pill_w)))
            tip = _fmt_time(frac_h * self.track_duration)
            ty = pill_y + pill_h - 12.0
            cr.set_source_rgba(0.05, 0.06, 0.09, 0.82 * hov_p * exp_ctrl_a * alpha)
            rounded_rect(cr, hx_clamped - 19.0, ty - 7.0, 38.0, 14.0, 5.0)
            cr.fill()
            self.renderer.draw_sub_text(cr, tip, hx_clamped, ty, 34.0, 0.96 * hov_p * exp_ctrl_a * alpha, self.meta_font_desc, (0.98, 0.99, 1.0), scale=0.90)

    def on_draw(self, widget, cr) -> bool:
        cr.save()
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.restore()

        if self.bar_open <= 0.004:
            return False

        self._sync_fonts()
        w = widget.get_allocated_width()
        win_h = widget.get_allocated_height()
        exp = ease_in_out_cubic(self.expand_anim)
        max_tw = w - 80

        now_hud = time.monotonic()
        hud_a = 0.0
        if self._hud_text:
            if now_hud < self._hud_until:
                hud_a = 1.0
            else:
                hud_a = max(0.0, 1.0 - (now_hud - self._hud_until) / 0.32)

        p_op_cfg, p_rad_cfg, p_sc_cfg, p_mw_cfg = active_pill_geom()
        max_pw = max(400.0, p_mw_cfg)
        if self.settings_anim > 0.05 and exp > 0.05:
            target_pw = min(w - 32, 460.0)
        elif exp > 0.05:
            target_pw = min(w - 32, max_pw, 560.0)
        elif self.is_instrumental or not self.cur_line:
            target_pw = 126.0 + (78.0 * hud_a)
        else:
            tw = self.renderer.measure_text(cr, self.cur_line, self.font_desc, max_tw)
            if self.cur_bg:
                tw = max(tw, self.renderer.measure_text(cr, self.cur_bg, self.bg_font_desc, max_tw))
            target_pw = max(210.0, min(w - 24, max_pw, tw + 78.0 + 74.0 * hud_a))

        self.target_pill_w = target_pw
        dt_w = getattr(self, "_last_dt", 0.016)
        w_rate = 10.5 if target_pw > self.cur_pill_w else 7.2
        w_k = 1.0 - math.exp(-dt_w * w_rate)
        if abs(target_pw - self.cur_pill_w) > 0.3:
            self.cur_pill_w += (target_pw - self.cur_pill_w) * w_k
        else:
            self.cur_pill_w = target_pw

        open_p = ease_in_out_cubic(self.bar_open)
        press_p = ease_in_out_cubic(self._press_anim)
        spring_sc = self._spring_scale
        wait_breath = self.embers_anim * (1.0 - min(1.0, exp / 0.25)) * open_p * (1.0 - self.settings_anim)
        bw_add, bh_add, r_morph, breath_wave, wait_tilt = self.waiting_shape_deltas(now_hud, wait_breath)
        # iPhone Dynamic Island hold: gentle inward compression while holding, then spring overshoot
        hold_sx = (1.0 - 0.040 * press_p) * spring_sc
        hold_sy = (1.0 - 0.026 * press_p) * (1.0 + (spring_sc - 1.0) * 0.88)
        pill_w = self.cur_pill_w * hold_sx + bw_add
        base_fsz = float(int(APP_SETTINGS.get("font_size") or 0) or 11.5)
        font_h_pad = max(0.0, base_fsz - 11.0) * (1.2 + 0.8 * self.bg_anim) * (1.0 - self.embers_anim)
        compact_h = 36.0 + 18.0 * self.bg_anim + font_h_pad
        target_ph = 278.0 + 50.0 * ease_in_out_cubic(self.settings_anim)
        pill_h = (compact_h + (target_ph - compact_h) * exp) * hold_sy + bh_add
        pill_r = max(10.0, min(pill_h * 0.5, p_rad_cfg + 4.0 * exp + 3.0 * press_p + r_morph))
        pill_x = (w - pill_w) * 0.5
        y_off = float(APP_SETTINGS.get("pill_y_offset", 6))
        if self._bottom_anchor:
            pill_y = win_h - 12.0 - pill_h + 46.0 * (1.0 - open_p) - 1.5 * press_p + 0.25 * bh_add
            win_sy = float(self.mon_h - self._margin_bottom - win_h)
        else:
            pill_y = -46.0 + (46.0 + y_off) * open_p + 1.5 * press_p - 0.20 * bh_add
            win_sy = self._win_screen_y
        alpha = open_p

        self.cur_pill_rect = (pill_x, pill_y, pill_w, pill_h)
        sc_p = max(0.70, min(1.55, p_sc_cfg))
        self._last_pill_scale = sc_p
        self.update_input_region()

        r_c, g_c, b_c = self.accent_rgb
        p_style = str(APP_SETTINGS.get("pill_style", "glass"))
        fg_rgb, use_dark_ink, custom_fg_arg = pill_ink_colors(p_style, self.settings_anim)

        cr.save()
        jx, jy = self._jelly_x, self._jelly_y
        if abs(jx) > 0.05 or abs(jy) > 0.05 or abs(wait_tilt) > 0.0005:
            pcx_j = pill_x + pill_w * 0.5
            pcy_j = pill_y + pill_h * 0.5
            sx_j = 1.0 + abs(jx) * 0.0028 - abs(jy) * 0.0018
            sy_j = 1.0 + abs(jy) * 0.0028 - abs(jx) * 0.0018
            cr.translate(pcx_j + jx, pcy_j + jy)
            cr.rotate(jx * 0.0012 + wait_tilt)
            cr.scale(sx_j, sy_j)
            cr.translate(-pcx_j, -pcy_j)
        if abs(sc_p - 1.0) > 0.002:
            pcx = pill_x + pill_w * 0.5
            piv_y = (pill_y + pill_h) if self._bottom_anchor else pill_y
            cr.translate(pcx, piv_y)
            cr.scale(sc_p, sc_p)
            cr.translate(-pcx, -piv_y)

        draw_pill_surface(
            cr,
            pill_x,
            pill_y,
            pill_w,
            pill_h,
            pill_r,
            p_style,
            p_op_cfg,
            self.stops,
            self.accent_rgb,
            alpha,
            exp=exp,
            energy=max(self.energy, (0.04 + 0.14 * breath_wave) * wait_breath),
            press_p=press_p,
            pop_impulse=self._pop_impulse,
            settings_anim=self.settings_anim,
            blur_surf=self.blur_surf,
            blur_win_xy=(self._win_screen_x, win_sy),
            mon_size=(self.mon_w, self.mon_h),
        )

        if exp <= 0.15 and self.track_duration > 1.0 and self.cur_line:
            comp_prog_a = (1.0 - min(1.0, exp / 0.15)) * alpha
            prog_t = max(0.0, min(1.0, self.now_pos / self.track_duration))
            if prog_t > 0.002 and comp_prog_a > 0.02:
                s0, s1, s2 = (self.stops + [self.accent_rgb] * 3)[:3]
                cr.save()
                rounded_rect(cr, pill_x, pill_y, pill_w, pill_h, pill_r)
                cr.clip()
                pg_c = cairo.LinearGradient(pill_x, 0.0, pill_x + pill_w, 0.0)
                pg_c.add_color_stop_rgba(0.0, min(1.0, s0[0] + 0.12), min(1.0, s0[1] + 0.12), min(1.0, s0[2] + 0.12), 0.42 * comp_prog_a)
                pg_c.add_color_stop_rgba(0.5, min(1.0, s1[0] + 0.12), min(1.0, s1[1] + 0.12), min(1.0, s1[2] + 0.12), 0.48 * comp_prog_a)
                pg_c.add_color_stop_rgba(1.0, min(1.0, s2[0] + 0.14), min(1.0, s2[1] + 0.14), min(1.0, s2[2] + 0.14), 0.54 * comp_prog_a)
                cr.set_source(pg_c)
                cr.rectangle(pill_x, pill_y + pill_h - 1.6, pill_w * prog_t, 1.6)
                cr.fill()
                cr.restore()

        rounded_rect(cr, pill_x + 8, pill_y + 2, pill_w - 16, pill_h - 4, max(8.0, pill_r - 2))
        cr.clip()

        lp = 1.0 - (1.0 - self.line_anim) ** 3
        has_wave = APP_SETTINGS.get("show_mini_wave", True) and (not self.is_instrumental) and bool(self.cur_line) and exp <= 0.05
        wave_pad = 14.0 if has_wave else 0.0
        hud_shift = 34.0 * hud_a * (1.0 - exp)
        cx = w * 0.5 + wave_pad * 0.5 - hud_shift
        cy_compact = pill_y + pill_h * 0.5
        cy = cy_compact + (pill_y + 110.0 - cy_compact) * exp
        cur_max_tw = max(120.0, target_pw - (56.0 if has_wave else 48.0) - (72.0 * hud_a * (1.0 - exp)))
        text_vis = 1.0 - self.embers_anim

        if has_wave and text_vis > 0.01:
            wx0 = pill_x + 14.0
            s0, s1, s2 = (self.stops + [self.accent_rgb] * 3)[:3]
            n_mb = max(1, len(self.mini_bars) - 1)
            for bi, bv in enumerate(self.mini_bars):
                t_b = bi / n_mb
                c_a, c_b = (s0, s1) if t_b <= 0.5 else (s1, s2)
                f_b = t_b * 2.0 if t_b <= 0.5 else (t_b - 0.5) * 2.0
                mr = c_a[0] + (c_b[0] - c_a[0]) * f_b
                mg = c_a[1] + (c_b[1] - c_a[1]) * f_b
                mb = c_a[2] + (c_b[2] - c_a[2]) * f_b
                bh = max(3.0, min(16.0, 3.0 + bv * 16.0))
                bx = wx0 + bi * 4.2
                by = cy - bh * 0.5
                cr.set_source_rgba(mr, mg, mb, (0.68 + 0.32 * bv) * text_vis * alpha * (1.0 - exp))
                rounded_rect(cr, bx, by, 2.4, bh, 1.2)
                cr.fill()

        p_s = self.display_progress
        target_scale = 0.99 + 0.025 * math.sin(min(1.0, p_s) * math.pi * 0.85)
        active_scale = (0.97 + (target_scale - 0.97) * lp) if exp > 0.02 else 1.0
        active_ylift = ((1.0 - p_s) * 0.8 - math.sin(p_s * math.pi) * 1.1) if exp > 0.02 else 0.0

        self._lyric_hitboxes = []
        if exp > 0.02 and (1.0 - self.settings_anim) > 0.02:
            self._draw_expanded_context(cr, pill_x, pill_y, pill_w, pill_h, cx, cy, exp, lp, alpha, fg_rgb, use_dark_ink)
        else:
            self._gear_rect = None
            self._sync_btn_rect = None

        if self.settings_anim > 0.02:
            self.settings_panel.draw(cr, pill_x, pill_y, pill_w, pill_h, self.settings_anim * alpha)

        lyr_vis = 1.0 - self.settings_anim
        if self.embers_anim > 0.01 and lyr_vis > 0.01:
            if exp > 0.12 and (self.lyrics_loading or self.lyrics_missing) and not self.cur_line:
                self.draw_idle_spinner(cr, cx, cy, self.embers_anim * lyr_vis * alpha * exp, fg_rgb)
            elif APP_SETTINGS.get("show_embers", True):
                dot_sp = max(14.5, min(21.5, 18.0 + bw_add * 0.22))
                self.draw_embers(cr, cx, cy, self.embers_anim * lyr_vis * alpha, dot_spread=dot_sp)

        text_vis = (1.0 - self.embers_anim) * lyr_vis
        use_line_only = not (self.cur_is_word or APP_SETTINGS.get("word_fallback_sweep", False))
        if self.cur_line and text_vis > 0.01:
            if exp <= 0.02 and self.prev_line and lp < 0.99:
                self.renderer.draw_karaoke_line(
                    cr, self.prev_line, cx, cy - lp * 13.0, cur_max_tw, (1.0 - lp) * text_vis * alpha,
                    self.now_pos, self.prev_words, 1.0, self.accent_rgb, self.font_desc, allow_lift=False,
                    line_only=use_line_only, dark_text=use_dark_ink, fg_rgb=custom_fg_arg,
                )
            if exp > 0.02:
                line_y = cy + self._scroll_y * 0.78 + active_ylift * lp
                line_a = (0.42 + 0.58 * lp) * text_vis * alpha
                cur_scale = 0.91 + (active_scale - 0.91) * lp
                self.renderer.draw_karaoke_line(
                    cr, self.cur_line, cx, line_y, pill_w - 52.0, line_a,
                    self.now_pos, self.cur_words, self.display_progress, self.accent_rgb,
                    self.exp_font_desc, scale=cur_scale, line_only=use_line_only, dark_text=use_dark_ink,
                    fg_rgb=custom_fg_arg,
                )
                if self.cur_bg and self.bg_anim > 0.02:
                    self.renderer.draw_karaoke_line(
                        cr, self.cur_bg, cx, line_y + 21.0, pill_w - 64.0, 0.74 * line_a * self.bg_anim,
                        self.now_pos, self.cur_bg_words, self.display_bg_progress, self.accent_rgb,
                        self.bg_font_desc, scale=0.95, allow_lift=False, line_only=use_line_only, dark_text=use_dark_ink,
                        fg_rgb=custom_fg_arg,
                    )
            else:
                base_cy = cy - 9.0 * self.bg_anim
                line_y = base_cy + self._scroll_y
                self.renderer.draw_karaoke_line(
                    cr, self.cur_line, cx, line_y, cur_max_tw, lp * text_vis * alpha,
                    self.now_pos, self.cur_words, self.display_progress, self.accent_rgb, self.font_desc,
                    line_only=use_line_only, dark_text=use_dark_ink, fg_rgb=custom_fg_arg,
                )
                if self.cur_bg and self.bg_anim > 0.02:
                    self.renderer.draw_karaoke_line(
                        cr, self.cur_bg, cx, line_y + 16.5, cur_max_tw, 0.74 * lp * self.bg_anim * text_vis * alpha,
                        self.now_pos, self.cur_bg_words, self.display_bg_progress, self.accent_rgb,
                        self.bg_font_desc, scale=0.95, allow_lift=False, line_only=use_line_only, dark_text=use_dark_ink,
                        fg_rgb=custom_fg_arg,
                    )

        self._ctrl_hitboxes = []
        self._sync_hitboxes = []
        if exp > 0.04 and (1.0 - self.settings_anim) > 0.04:
            exp_ctrl_a = exp * (1.0 - self.settings_anim)
            self._draw_media_controls(cr, pill_x, pill_w, cx, pill_y, pill_h, exp_ctrl_a, alpha, fg_rgb)
            self._draw_sync_drawer(cr, pill_x, pill_w, pill_y, pill_h, exp_ctrl_a, alpha, fg_rgb)
            self._draw_progress_bar(cr, pill_x, pill_y, pill_w, pill_h, pill_r, exp_ctrl_a, alpha, fg_rgb)
        else:
            self._prog_rect = None

        if hud_a > 0.02 and self._hud_text and (1.0 - self.settings_anim) > 0.2:
            if exp <= 0.15:
                hw = min(84.0, max(54.0, len(self._hud_text) * 6.8 + 14.0))
                hx0 = pill_x + pill_w - hw - 10.0
                hy0 = cy - 10.0
            else:
                hw = min(220.0, max(90.0, len(self._hud_text) * 7.2 + 24.0))
                hx0 = cx - hw * 0.5
                hy0 = pill_y + 38.0
            cr.set_source_rgba(r_c, g_c, b_c, 0.26 * hud_a * alpha)
            rounded_rect(cr, hx0, hy0, hw, 20.0, 7.0)
            cr.fill()
            cr.set_source_rgba(r_c, g_c, b_c, 0.55 * hud_a * alpha)
            cr.set_line_width(1.0)
            rounded_rect(cr, hx0, hy0, hw, 20.0, 7.0)
            cr.stroke()
            self.renderer.draw_sub_text(cr, self._hud_text, hx0 + hw * 0.5, hy0 + 10.0, hw - 8.0, 0.96 * hud_a * alpha, self.meta_font_desc, fg_rgb)

        cr.restore()
        return False
