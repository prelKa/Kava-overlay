from __future__ import annotations

import math
import os
import time

import cairo
from gi.repository import Gdk, GLib, Gtk, GtkLayerShell, Pango

from .config import APP_SETTINGS, DEFAULT_SETTINGS, DEFAULT_STOPS, WALLPAPER_DIR, ease_in_out_cubic, save_settings
from .lyrics_models import WordSpan
from .karaoke import KaraokeRenderer
from .settings_ui import SettingsPanel


class LyricsBar(Gtk.Window):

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
        self.source_label = ""
        self.line_anim = 1.0
        self._scroll_y = 0.0
        self._last_step_t = time.monotonic()
        self.now_pos = 0.0
        self.line_progress = 0.0
        self.display_progress = 0.0
        self.bg_progress = 0.0
        self.display_bg_progress = 0.0
        self.embers_anim = 0.0
        self.is_playing = False
        self._last_drawn_pos = -1.0

        self.settings_mode = False
        self.settings_anim = 0.0
        self._drag_slider = None
        self._drag_kind = None
        self._hover_key = None
        self._settings_tab = "lyrics"
        self.has_secondary_mon = False
        self.parent_overlay = None
        self._wp_scroll = 0
        self._tab_anim = 0.0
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
        self._gear_rect = None
        self._last_input_rect: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._dirty = False

        self.is_instrumental = False
        self.cur_pill_w = 140.0
        self.target_pill_w = 140.0
        self.cur_pill_rect = (0.0, 0.0, 0.0, 0.0)
        self.energy = 0.0
        self._last_energy = 0.0
        self.mini_bars = [0.0] * 5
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
        GtkLayerShell.set_layer(
            self,
            GtkLayerShell.Layer.TOP if APP_SETTINGS.get("lyrics_on_top", False) else GtkLayerShell.Layer.BOTTOM,
        )
        GtkLayerShell.set_namespace(self, "cava-lyrics")
        GtkLayerShell.set_exclusive_zone(self, -1)
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.NONE)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, True)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, 48)

        self._win_h = self.COMPACT_H
        self.set_size_request(self.WIDTH, self._win_h)
        self.resize(self.WIDTH, self._win_h)
        self.font_desc = Pango.FontDescription("Adwaita Sans SemiBold 11.5")
        self.exp_font_desc = Pango.FontDescription("Adwaita Sans Bold 13")
        self.sub_font_desc = Pango.FontDescription("Adwaita Sans SemiBold 11")
        self.bg_font_desc = Pango.FontDescription("Adwaita Sans Medium Italic 10")
        self.meta_font_desc = Pango.FontDescription("Adwaita Sans Medium 9.5")

        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.SCROLL_MASK
        )
        self.connect("button-press-event", self.on_click)
        self.connect("button-release-event", self.on_release)
        self.connect("motion-notify-event", self.on_motion)
        self.connect("scroll-event", self.on_scroll)
        self.connect("draw", self.on_draw)
        self.connect("realize", self._force_update_input_region)
        self.connect("map-event", self._force_update_input_region)
        self.connect("size-allocate", self._force_update_input_region)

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

    def _apply_slider_x(self, item, x: float) -> None:
        sx, sw, lo, hi, step, is_int, key = item
        frac = max(0.0, min(1.0, (x - sx) / max(1.0, sw)))
        val = round((lo + frac * (hi - lo)) / step) * step
        val = max(lo, min(hi, val))
        APP_SETTINGS[key] = int(round(val)) if is_int else round(val, 4)
        save_settings(APP_SETTINGS, immediate=False)
        self.mark_dirty()

    def _apply_drag_kind(self, kind: str, x: float) -> None:
        items = [(rect, payload) for k, rect, payload in self._setting_hitboxes if k == kind]
        if not items:
            return
        chosen = None
        for rect, payload in items:
            rx, _ry, rw, _rh = rect
            if rx <= x <= rx + rw:
                chosen = payload
                break
        if chosen is None:
            if x < items[0][0][0]:
                chosen = items[0][1]
            elif x > items[-1][0][0] + items[-1][0][2]:
                chosen = items[-1][1]
            else:
                chosen = min(items, key=lambda it: abs((it[0][0] + it[0][2] * 0.5) - x))[1]
        if kind == "tab" and chosen != self._settings_tab:
            self._settings_tab = chosen
            self.mark_dirty()
        elif kind == "eq_style" and APP_SETTINGS.get("eq_style") != chosen:
            APP_SETTINGS["eq_style"] = chosen
            save_settings(APP_SETTINGS, immediate=True)
            self.mark_dirty()
        elif kind == "wp_mode" and APP_SETTINGS.get("wp_trans_mode") != chosen:
            APP_SETTINGS["wp_trans_mode"] = chosen
            save_settings(APP_SETTINGS, immediate=True)
            self.mark_dirty()
        elif kind == "pill_style" and APP_SETTINGS.get("pill_style") != chosen:
            APP_SETTINGS["pill_style"] = chosen
            presets = {
                "glass": (0.78, 12, 1.0),
                "neon": (0.82, 14, 1.5),
                "minimal": (0.68, 10, 0.65),
                "oled": (0.96, 12, 1.1),
            }
            if chosen in presets:
                APP_SETTINGS["pill_opacity"], APP_SETTINGS["pill_radius"], APP_SETTINGS["glow_intensity"] = presets[chosen]
            save_settings(APP_SETTINGS, immediate=True)
            self.mark_dirty()

    def _on_long_press(self) -> bool:
        self._hold_tid = None
        if not self._holding:
            return False
        self._hold_fired = True
        self._holding = False
        self._pop_impulse = 1.0
        if not self.expanded or not self.settings_mode:
            self.expanded = True
            self.settings_mode = True
            self._drag_kind = "tab"
        else:
            self.settings_mode = False
        self.mark_dirty()
        return False

    def on_release(self, _widget, event) -> bool:
        if self._drag_slider is not None:
            save_settings(APP_SETTINGS, immediate=True)
        self._drag_slider = None
        self._drag_kind = None
        if self._hold_tid is not None:
            GLib.source_remove(self._hold_tid)
            self._hold_tid = None
        if self._holding and event.button == 1:
            self._holding = False
            if not self._hold_fired:
                self._pop_impulse = 0.55
                self.expanded = not self.expanded
                if not self.expanded:
                    self.settings_mode = False
            self.mark_dirty()
            return True
        self._holding = False
        return False

    def on_motion(self, _widget, event) -> bool:
        if self._drag_slider is not None:
            self._apply_slider_x(self._drag_slider, event.x)
            return True
        if self._drag_kind is not None:
            self._apply_drag_kind(self._drag_kind, event.x)
            return True
        if self.settings_mode and self.settings_anim > 0.5:
            new_hover = None
            for kind, rect, payload in self._setting_hitboxes:
                rx, ry, rw, rh = rect
                if rx <= event.x <= rx + rw and ry <= event.y <= ry + rh:
                    new_hover = f"wp_{payload}" if (kind == "wp_nav" and isinstance(payload, str)) else (payload if payload is not None else kind)
                    break
            if new_hover != self._hover_key:
                self._hover_key = new_hover
                self.mark_dirty()
        elif self.expanded and not self.settings_mode and self.settings_anim < 0.2:
            new_chover = None
            for c_act, rect in self._ctrl_hitboxes:
                rx, ry, rw, rh = rect
                if rx <= event.x <= rx + rw and ry <= event.y <= ry + rh:
                    new_chover = c_act
                    break
            new_lhover = None
            if new_chover is None:
                for idx_s, rect, _lt in self._lyric_hitboxes:
                    rx, ry, rw, rh = rect
                    if rx <= event.x <= rx + rw and ry <= event.y <= ry + rh:
                        new_lhover = idx_s
                        break
            if new_chover != self._hover_ctrl or new_lhover != self._hover_lyric_idx:
                self._hover_ctrl = new_chover
                self._hover_lyric_idx = new_lhover
                self.mark_dirty()
        elif self._hover_lyric_idx is not None or self._hover_ctrl is not None:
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
        if self.bar_open <= 0.2:
            return False
        if event.button == 3:
            self.settings_mode = not self.settings_mode
            if self.settings_mode:
                self.expanded = True
            self.mark_dirty()
            return True
        if event.button == 1:
            if self._gear_rect is not None and self.expanded:
                gx, gy, gw, gh = self._gear_rect
                if gx <= event.x <= gx + gw and gy <= event.y <= gy + gh:
                    self.settings_mode = not self.settings_mode
                    self.mark_dirty()
                    return True
            if self.expanded and not self.settings_mode and self.settings_anim < 0.2 and self.parent_overlay is not None:
                for c_act, rect in self._ctrl_hitboxes:
                    rx, ry, rw, rh = rect
                    if rx <= event.x <= rx + rw and ry <= event.y <= ry + rh:
                        self._ctrl_pulse[c_act] = 1.0
                        self.parent_overlay.media_control(c_act)
                        self.mark_dirty()
                        return True
                for _idx_s, rect, lt in self._lyric_hitboxes:
                    rx, ry, rw, rh = rect
                    if rx <= event.x <= rx + rw and ry <= event.y <= ry + rh and lt is not None:
                        self.parent_overlay.seek_to_sec(lt)
                        self.mark_dirty()
                        return True
            if self.settings_mode and self.settings_anim > 0.5:
                for kind, rect, payload in self._setting_hitboxes:
                    rx, ry, rw, rh = rect
                    if rx <= event.x <= rx + rw and ry <= event.y <= ry + rh:
                        if kind == "slider":
                            self._drag_slider = payload
                            self._apply_slider_x(payload, event.x)
                        elif kind in ("tab", "eq_style", "wp_mode", "pill_style"):
                            self._drag_kind = kind
                            self._apply_drag_kind(kind, event.x)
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
                        elif kind == "toggle":
                            APP_SETTINGS[payload] = not bool(APP_SETTINGS.get(payload, True))
                            save_settings(APP_SETTINGS, immediate=True)
                            if payload == "lyrics_on_top":
                                GtkLayerShell.set_layer(
                                    self,
                                    GtkLayerShell.Layer.TOP if APP_SETTINGS[payload] else GtkLayerShell.Layer.BOTTOM,
                                )
                            self.mark_dirty()
                        elif kind == "reset":
                            APP_SETTINGS.clear()
                            APP_SETTINGS.update(DEFAULT_SETTINGS)
                            save_settings(APP_SETTINGS, immediate=True)
                            self.mark_dirty()
                        elif kind == "reload":
                            APP_SETTINGS["clear_cache_ts"] = int(time.time() * 1000)
                            save_settings(APP_SETTINGS, immediate=True)
                        elif kind == "close_settings":
                            self.settings_mode = False
                            self.mark_dirty()
                        return True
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
    ) -> None:
        self.is_playing = is_playing
        self.now_pos = now_pos
        self.target_open = 1.0 if visible else 0.0
        if self.target_open > 0.0 and not self.get_visible():
            self.show()
            self._dirty = True
        if not visible and self.expanded:
            self.expanded = False
            self.settings_mode = False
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
            self.track_label = track_label
            self.source_label = source_label
            self._dirty = True
        self.is_instrumental = visible and not bool(line_text)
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
        target_h = self.FULL_H if need_full else max(self.COMPACT_H, y_off + 64)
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

        tab_map = {"lyrics": 0.0, "eq": 1.0, "wp": 2.0, "style": 3.0, "ide": 4.0}
        target_tab = tab_map.get(self._settings_tab, 0.0)
        if abs(target_tab - self._tab_anim) > 0.004:
            self._tab_anim += (target_tab - self._tab_anim) * 0.18
            changed = True
        else:
            self._tab_anim = target_tab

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

        if self.bar_open > 0.004 and self.is_playing:
            if abs(self.now_pos - self._last_drawn_pos) > 0.004:
                self._last_drawn_pos = self.now_pos
                changed = True
            elif abs(self.energy - self._last_energy) > 0.015:
                self._last_energy = self.energy
                changed = True
            elif self.is_instrumental and APP_SETTINGS.get("show_embers", True):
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

    def draw_embers(self, cr, cx: float, cy: float, alpha: float) -> None:
        if alpha <= 0.01:
            return
        t = time.monotonic()
        p = max(0.0, min(0.99, self.display_progress))
        e_spd = max(0.5, float(APP_SETTINGS.get("embers_speed", 2.5)))
        for idx, offset_x in enumerate((-18.0, 0.0, 18.0)):
            seg_start = idx / 3.0
            seg_end = (idx + 1) / 3.0
            raw_lit = max(0.0, min(1.0, (p - seg_start) / (seg_end - seg_start)))
            lit = raw_lit * raw_lit * (3.0 - 2.0 * raw_lit)
            settle = 1.0 - lit
            wave = math.sin(t * e_spd - idx * 0.85)
            dy = -2.2 * wave * settle
            rad = 4.0 + 0.9 * lit + 0.35 * (0.5 + 0.5 * wave) * settle
            dot_alpha = (0.34 + 0.62 * lit + 0.12 * (0.5 + 0.5 * wave) * settle) * alpha
            if lit > 0.05:
                glow = cairo.RadialGradient(cx + offset_x, cy + dy, rad * 0.4, cx + offset_x, cy + dy, rad * 2.2)
                glow.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.34 * lit * alpha)
                glow.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
                cr.set_source(glow)
                cr.arc(cx + offset_x, cy + dy, rad * 2.2, 0, 2.0 * math.pi)
                cr.fill()
            cr.set_source_rgba(0.96, 0.97, 0.99, min(1.0, dot_alpha))
            cr.arc(cx + offset_x, cy + dy, rad, 0, 2.0 * math.pi)
            cr.fill()

    def _draw_media_controls(self, cr, cx: float, pill_y: float, pill_h: float, exp_a: float, alpha: float) -> None:
        a = exp_a * alpha
        if a <= 0.02:
            return
        r_c, g_c, b_c = self.accent_rgb
        ctrl_y = pill_y + pill_h - 21.0
        play_k = self._anim_val("ctrl_playing", 1.0 if self.is_playing else 0.0)

        div_w = 156.0
        div = cairo.LinearGradient(cx - div_w * 0.5, ctrl_y - 17.0, cx + div_w * 0.5, ctrl_y - 17.0)
        div.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.0)
        div.add_color_stop_rgba(0.5, 1.0, 1.0, 1.0, 0.14 * a)
        div.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
        cr.set_source(div)
        cr.set_line_width(1.0)
        cr.move_to(cx - div_w * 0.5, ctrl_y - 17.0)
        cr.line_to(cx + div_w * 0.5, ctrl_y - 17.0)
        cr.stroke()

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
                cr.set_source_rgba(r_c * 0.65 + 0.35, g_c * 0.65 + 0.35, b_c * 0.65 + 0.35, (0.14 + 0.16 * hov + 0.14 * pulse) * a)
                cr.arc(0.0, 0.0, rad, 0.0, math.pi * 2.0)
                cr.fill()
                cr.set_source_rgba(1.0, 1.0, 1.0, (0.18 + 0.22 * hov) * a)
                cr.set_line_width(1.0)
                cr.arc(0.0, 0.0, rad, 0.0, math.pi * 2.0)
                cr.stroke()
            elif hov > 0.01 or pulse > 0.01:
                cr.set_source_rgba(1.0, 1.0, 1.0, (0.11 * hov + 0.12 * pulse) * a)
                cr.arc(0.0, 0.0, rad, 0.0, math.pi * 2.0)
                cr.fill()

            fg_a = (0.76 + 0.24 * hov if act != "play_pause" else 0.92 + 0.08 * hov) * a
            if act == "prev":
                cr.set_source_rgba(0.95, 0.96, 1.0, fg_a)
                draw_rr(cr, -6.2, -5.0, 2.0, 10.0, 0.9)
                cr.fill()
                cr.move_to(-3.2, 0.0)
                cr.line_to(5.2, -5.2)
                cr.line_to(5.2, 5.2)
                cr.close_path()
                cr.fill()
            elif act == "next":
                cr.set_source_rgba(0.95, 0.96, 1.0, fg_a)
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
                    cr.set_source_rgba(0.98, 0.99, 1.0, fg_a * play_k)
                    draw_rr(cr, -4.4, -5.4, 3.0, 10.8, 1.2)
                    cr.fill()
                    draw_rr(cr, 1.4, -5.4, 3.0, 10.8, 1.2)
                    cr.fill()
                    cr.restore()
                if (1.0 - play_k) > 0.02:
                    pk_inv = 1.0 - play_k
                    cr.save()
                    cr.scale(0.65 + 0.35 * pk_inv, 0.65 + 0.35 * pk_inv)
                    cr.set_source_rgba(0.98, 0.99, 1.0, fg_a * pk_inv)
                    cr.move_to(-3.4, -5.8)
                    cr.line_to(5.8, 0.0)
                    cr.line_to(-3.4, 5.8)
                    cr.close_path()
                    cr.fill()
                    cr.restore()
            cr.restore()

    def on_draw(self, widget, cr) -> bool:
        cr.save()
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.restore()

        if self.bar_open <= 0.004:
            return False

        w = widget.get_allocated_width()
        exp = ease_in_out_cubic(self.expand_anim)
        max_tw = w - 80

        max_pw = max(400.0, float(APP_SETTINGS.get("pill_max_width", 920)))
        if self.settings_anim > 0.05 and exp > 0.05:
            target_pw = min(w - 32, 460.0)
        elif exp > 0.05:
            target_pw = min(w - 32, max_pw, 560.0)
        elif self.is_instrumental or not self.cur_line:
            target_pw = 96.0
        else:
            tw = self.renderer.measure_text(cr, self.cur_line, self.font_desc, max_tw)
            if self.cur_bg:
                tw = max(tw, self.renderer.measure_text(cr, self.cur_bg, self.bg_font_desc, max_tw))
            target_pw = max(210.0, min(w - 24, max_pw, tw + 78.0))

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
        bounce = math.sin(self._pop_impulse * math.pi * 1.6) * self._pop_impulse * 0.055 if self._pop_impulse > 0.005 else 0.0
        pill_w = self.cur_pill_w * (1.0 + 0.045 * press_p + bounce)
        compact_h = 36.0 + 16.0 * self.bg_anim
        target_ph = 278.0 + 50.0 * ease_in_out_cubic(self.settings_anim)
        pill_h = (compact_h + (target_ph - compact_h) * exp) * (1.0 - 0.04 * press_p + bounce * 0.85)
        base_r = float(APP_SETTINGS.get("pill_radius", 12))
        pill_r = base_r + 4.0 * exp + 2.0 * press_p
        pill_x = (w - pill_w) * 0.5
        y_off = float(APP_SETTINGS.get("pill_y_offset", 6))
        pill_y = -46.0 + (46.0 + y_off) * open_p + 1.5 * press_p
        alpha = open_p

        self.cur_pill_rect = (pill_x, pill_y, pill_w, pill_h)
        self.update_input_region()

        r_c, g_c, b_c = self.accent_rgb
        s0, s1, s2 = (self.stops + [self.accent_rgb] * 3)[:3]
        t_now = time.monotonic() if self.is_playing else 0.0
        draw_rr = self.settings_panel.draw_rounded_rect

        cr.save()
        draw_rr(cr, pill_x, pill_y, pill_w, pill_h, pill_r)

        p_style = APP_SETTINGS.get("pill_style", "glass")
        p_op = max(0.30, min(1.0, float(APP_SETTINGS.get("pill_opacity", 0.78))))

        if p_style == "oled":
            cr.set_source_rgba(0.0, 0.0, 0.0, min(0.98, p_op + 0.06 * exp) * alpha)
            cr.fill_preserve()
        elif self.blur_surf is not None:
            cr.save()
            cr.clip_preserve()
            win_x = (self.mon_w - w) * 0.5
            cr.set_source_surface(self.blur_surf, -win_x, -34.0)
            cr.get_source().set_extend(cairo.EXTEND_PAD)
            cr.paint_with_alpha(alpha * (0.45 if p_style == "minimal" else 1.0))
            tint_a = (p_op * 0.72 + 0.22 * exp) * alpha
            cr.set_source_rgba(0.04, 0.04, 0.07, min(0.96, tint_a))
            cr.paint()
            cr.restore()
        else:
            cr.set_source_rgba(0.08 + r_c * 0.08, 0.08 + g_c * 0.08, 0.11 + b_c * 0.09, min(0.96, p_op + 0.12 * exp) * alpha)
            cr.fill_preserve()

        blob_mult = 1.45 if p_style == "neon" else (0.35 if p_style in ("minimal", "oled") else 1.0)
        cr.save()
        cr.clip_preserve()
        blob_a = (0.14 + 0.24 * exp + min(0.14, self.energy * 0.20)) * blob_mult * alpha
        for idx_b, (col, fx, fy, spd, rad_k) in enumerate((
            (s0, 0.25, 0.30, 0.45, 0.65),
            (s1, 0.78, 0.65, 0.35, 0.70),
            (s2, 0.50, 0.85, 0.55, 0.55),
        )):
            bx = pill_x + pill_w * (fx + 0.14 * math.sin(t_now * spd + idx_b * 2.1))
            by = pill_y + pill_h * (fy + 0.12 * math.cos(t_now * (spd * 0.8) + idx_b * 1.7))
            brad = max(pill_w, pill_h) * rad_k
            grad = cairo.RadialGradient(bx, by, 4.0, bx, by, brad)
            grad.add_color_stop_rgba(0.0, col[0], col[1], col[2], min(0.85, blob_a))
            grad.add_color_stop_rgba(0.6, col[0], col[1], col[2], min(0.50, blob_a * 0.35))
            grad.add_color_stop_rgba(1.0, col[0], col[1], col[2], 0.0)
            cr.set_source(grad)
            cr.paint()
        cr.restore()

        edge_mult = (1.8 if p_style == "neon" else (0.55 if p_style == "minimal" else 1.0)) + 1.4 * press_p + 1.2 * self._pop_impulse
        edge = cairo.LinearGradient(pill_x, pill_y, pill_x + pill_w, pill_y + pill_h)
        edge.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, min(0.85, 0.20 * edge_mult) * alpha)
        edge.add_color_stop_rgba(0.5, r_c, g_c, b_c, min(0.95, 0.22 * edge_mult) * alpha)
        edge.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, min(0.75, 0.12 * edge_mult) * alpha)
        cr.set_source(edge)
        cr.set_line_width((1.4 if p_style == "neon" else 1.0) + 0.8 * press_p)
        cr.stroke()

        draw_rr(cr, pill_x + 8, pill_y + 2, pill_w - 16, pill_h - 4, max(8.0, pill_r - 2))
        cr.clip()

        lp = 1.0 - (1.0 - self.line_anim) ** 3
        has_wave = APP_SETTINGS.get("show_mini_wave", True) and (not self.is_instrumental) and bool(self.cur_line) and exp <= 0.05
        wave_pad = 14.0 if has_wave else 0.0
        cx = w * 0.5 + wave_pad * 0.5
        cy = pill_y + 18.0 + 92.0 * exp
        cur_max_tw = max(120.0, target_pw - (56.0 if has_wave else 48.0))
        text_vis = 1.0 - self.embers_anim

        if has_wave and text_vis > 0.01:
            wx0 = pill_x + 14.0
            for bi, bv in enumerate(self.mini_bars):
                bh = max(3.0, min(16.0, 3.0 + bv * 16.0))
                bx = wx0 + bi * 4.2
                by = cy - bh * 0.5
                cr.set_source_rgba(r_c, g_c, b_c, (0.65 + 0.35 * bv) * text_vis * alpha * (1.0 - exp))
                draw_rr(cr, bx, by, 2.4, bh, 1.2)
                cr.fill()

        p_s = self.display_progress
        target_scale = 0.99 + 0.025 * math.sin(min(1.0, p_s) * math.pi * 0.85)
        active_scale = (0.97 + (target_scale - 0.97) * lp) if exp > 0.02 else 1.0
        active_ylift = ((1.0 - p_s) * 0.8 - math.sin(p_s * math.pi) * 1.1) if exp > 0.02 else 0.0

        self._lyric_hitboxes = []
        if exp > 0.02 and (1.0 - self.settings_anim) > 0.02:
            exp_a = exp * (1.0 - self.settings_anim)
            exp_tw = pill_w - 52.0
            bg_push = 16.0 * self.bg_anim
            header = self.track_label
            if header and self.source_label:
                header = f"{header}  ·  {self.source_label}"
            if header:
                tl_col = (r_c * 0.5 + 0.48, g_c * 0.5 + 0.48, b_c * 0.5 + 0.48)
                self.renderer.draw_sub_text(cr, header, cx, pill_y + 18.0, exp_tw, 0.80 * exp_a * alpha, self.meta_font_desc, tl_col)
            gx, gy = pill_x + pill_w - 34.0, pill_y + 8.0
            self._gear_rect = (gx - 4.0, gy - 4.0, 28.0, 28.0)
            self.renderer.draw_sub_text(cr, "⚙", gx + 10.0, gy + 10.0, 22.0, 0.72 * exp_a * alpha, self.meta_font_desc, (0.94, 0.95, 0.99))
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
            for slot_i, ltxt, ly, la, lsc in ctx_slots:
                if not ltxt:
                    continue
                lt = self._line_times[slot_i] if slot_i < len(self._line_times) else None
                is_hov = can_pick and (self._hover_lyric_idx == slot_i) and (lt is not None)
                if is_hov:
                    cr.set_source_rgba(1.0, 1.0, 1.0, 0.09 * exp_a * alpha)
                    draw_rr(cr, pill_x + 18.0, ly - 13.0, pill_w - 36.0, 26.0, 8.0)
                    cr.fill()
                self.renderer.draw_sub_text(cr, ltxt, cx, ly, exp_tw, min(0.98, la + (0.28 if is_hov else 0.0)) * exp_a * alpha, self.exp_font_desc, scale=lsc)
                if can_pick and lt is not None:
                    self._lyric_hitboxes.append((slot_i, (pill_x + 18.0, ly - 13.0, pill_w - 36.0, 26.0), lt))
        else:
            self._gear_rect = None

        if self.settings_anim > 0.02:
            self.settings_panel.draw(cr, pill_x, pill_y, pill_w, pill_h, self.settings_anim * alpha)

        lyr_vis = 1.0 - self.settings_anim
        if self.embers_anim > 0.01 and lyr_vis > 0.01 and APP_SETTINGS.get("show_embers", True):
            self.draw_embers(cr, cx, cy, self.embers_anim * lyr_vis * alpha)
        text_vis = (1.0 - self.embers_anim) * lyr_vis
        use_line_only = not (self.cur_is_word or APP_SETTINGS.get("word_fallback_sweep", False))
        if self.cur_line and text_vis > 0.01:
            if exp <= 0.02 and self.prev_line and lp < 0.99:
                self.renderer.draw_karaoke_line(
                    cr, self.prev_line, cx, cy - lp * 13.0, cur_max_tw, (1.0 - lp) * text_vis * alpha,
                    self.now_pos, self.prev_words, 1.0, self.accent_rgb, self.font_desc, allow_lift=False,
                    line_only=use_line_only,
                )
            if exp > 0.02:
                line_y = cy + self._scroll_y * 0.78 + active_ylift * lp
                line_a = (0.42 + 0.58 * lp) * text_vis * alpha
                cur_scale = 0.91 + (active_scale - 0.91) * lp
                self.renderer.draw_karaoke_line(
                    cr, self.cur_line, cx, line_y, pill_w - 52.0, line_a,
                    self.now_pos, self.cur_words, self.display_progress, self.accent_rgb,
                    self.exp_font_desc, scale=cur_scale, line_only=use_line_only,
                )
                if self.cur_bg and self.bg_anim > 0.02:
                    self.renderer.draw_karaoke_line(
                        cr, self.cur_bg, cx, line_y + 21.0, pill_w - 64.0, 0.74 * line_a * self.bg_anim,
                        self.now_pos, self.cur_bg_words, self.display_bg_progress, self.accent_rgb,
                        self.bg_font_desc, scale=0.95, allow_lift=False, line_only=use_line_only,
                    )
            else:
                base_cy = cy - 6.0 * self.bg_anim
                line_y = base_cy + self._scroll_y
                self.renderer.draw_karaoke_line(
                    cr, self.cur_line, cx, line_y, cur_max_tw, lp * text_vis * alpha,
                    self.now_pos, self.cur_words, self.display_progress, self.accent_rgb, self.font_desc,
                    line_only=use_line_only,
                )
                if self.cur_bg and self.bg_anim > 0.02:
                    self.renderer.draw_karaoke_line(
                        cr, self.cur_bg, cx, line_y + 15.0, cur_max_tw, 0.74 * lp * self.bg_anim * text_vis * alpha,
                        self.now_pos, self.cur_bg_words, self.display_bg_progress, self.accent_rgb,
                        self.bg_font_desc, scale=0.95, allow_lift=False, line_only=use_line_only,
                    )

        self._ctrl_hitboxes = []
        if exp > 0.04 and (1.0 - self.settings_anim) > 0.04:
            self._draw_media_controls(cr, cx, pill_y, pill_h, exp * (1.0 - self.settings_anim), alpha)

        cr.restore()
        return False
