from __future__ import annotations

import colorsys
import json
import math
import os
import time

import cairo
from gi.repository import Gdk, Gtk, GtkLayerShell, Pango, PangoCairo

from .config import APP_SETTINGS, DEFAULT_SETTINGS, EQ_HEIGHT, active_pill_geom, clamp, custom_pill_colors, ease_in_out_cubic, save_settings
from .equalizer import draw_equalizer_bars
from .i18n import tr
from .themes import (
    THEME_FORMAT,
    ThemeHistory,
    apply_theme_values,
    delete_theme,
    export_theme_file,
    import_theme_file,
    list_themes,
    parse_theme_payload,
    rename_theme,
    save_theme,
    snapshot_current_theme,
)


_PILL_STYLE_PRESETS = {
    "glass": (0.78, 12, 1.0),
    "neon": (0.82, 14, 1.5),
    "minimal": (0.68, 10, 0.65),
    "oled": (0.96, 12, 1.1),
    "aurora": (0.84, 14, 1.25),
    "outline": (0.72, 12, 1.0),
    "custom": (0.84, 12, 0.8),
}

_PILL_STYLE_KEYS = ("glass", "neon", "minimal", "oled", "aurora", "outline", "custom")
_EQ_STYLE_KEYS = ("bars", "wave", "capsules", "dots", "mirror", "line", "led", "ribbon", "peaks", "blocks")
_EQ_EDGE_KEYS = ("bottom", "top", "left", "right")


def _pill_style_label(key: str) -> str:
    return tr(f"ps_{key}") if key in (*_PILL_STYLE_KEYS, "paper", "kraft", "frost", "crt") else tr("ps_glass")


def _eq_style_label(key: str) -> str:
    return tr(f"eq_{key}") if key in _EQ_STYLE_KEYS else tr("eq_wave")


def _eq_edge_label(key: str) -> str:
    return tr(f"edge_{key}") if key in _EQ_EDGE_KEYS else tr("edge_bottom")


def _pill_styles() -> tuple[tuple[str, str], ...]:
    return tuple((k, _pill_style_label(k)) for k in _PILL_STYLE_KEYS)


def _eq_styles() -> tuple[tuple[str, str], ...]:
    return tuple((k, _eq_style_label(k)) for k in _EQ_STYLE_KEYS)


def _eq_edges() -> tuple[tuple[str, str], ...]:
    return tuple((k, _eq_edge_label(k)) for k in _EQ_EDGE_KEYS)

_PILL_RESET_KEYS = (
    "pill_x", "pill_y", "pill_scale", "pill_max_width",
    "pill_style", "pill_opacity", "pill_radius", "show_mini_wave",
    "pill_custom_hue", "pill_custom_luma", "pill_custom_text",
    "pill_custom_opacity", "pill_custom_radius", "pill_custom_scale", "pill_custom_width",
    "pill_border_width", "pill_border_alpha", "pill_border_mode", "pill_border_hue",
    "font_family", "font_size",
)
_EQ_RESET_KEYS = (
    "eq_height", "eq_width_pct", "eq_x", "eq_edge", "eq_margin",
    "eq_style", "eq_bars", "eq_smooth", "eq_gap", "show_bottom_cava",
    "eq_color_mode", "eq_custom_hue", "eq_alpha",
)
_SEC_EQ_RESET_KEYS = (
    "sec_eq_height", "sec_eq_width_pct", "sec_eq_x", "sec_eq_edge",
    "sec_eq_margin", "sec_eq_style", "show_secondary_cava",
)


def _rounded_rect(cr, x: float, y: float, w: float, h: float, r: float) -> None:
    r = max(0.0, min(r, w * 0.5, h * 0.5))
    cr.new_sub_path()
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.arc(x + w - r, y + r, r, 1.5 * math.pi, 2.0 * math.pi)
    cr.arc(x + w - r, y + h - r, r, 0.0, 0.5 * math.pi)
    cr.arc(x + r, y + h - r, r, 0.5 * math.pi, math.pi)
    cr.close_path()


class LayoutEditor(Gtk.Window):

    SNAP_PX = 14.0
    PANEL_W = 408.0

    def __init__(self, parent, monitor, monitor_idx: int = 0, n_monitors: int = 1) -> None:
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.parent = parent
        self.monitor_idx = monitor_idx
        self.n_monitors = max(1, n_monitors)
        self._is_sec = monitor_idx > 0
        self._eq_prefix = "sec_" if self._is_sec else ""
        self._eq_show_key = "show_secondary_cava" if self._is_sec else "show_bottom_cava"

        geom = monitor.get_geometry() if monitor is not None else None
        self.mon_w = geom.width if geom is not None else parent.mon_w
        self.mon_h = geom.height if geom is not None else parent.mon_h

        self._show_grid = True
        self._inspector_target: str | None = None
        self._inspector_open = False
        self._gallery_open = False
        self._pill_tab = "look"
        self._closing = False
        self._history = ThemeHistory(limit=40)
        self._before_snap = snapshot_current_theme()
        self._compare_before = False
        self._after_snap: dict | None = None
        self._theme_status = ""
        self._theme_status_until = 0.0
        self._themes_cache: list[dict] = list_themes()
        self._subview: str | None = None
        self._font_families: list[str] = []
        self._font_search = ""
        self._font_scroll = 0
        self._import_files: list[tuple[str, str]] = []
        self._import_scroll = 0
        self._input_text = ""
        self._input_mode = "save"
        self._input_target_path = ""

        self._open_anim = 0.0
        self._panel_anim = 0.0
        self._gallery_anim = 0.0
        self._style_flash = 0.0
        self._style_flash_target = "pill"
        self._anim_vals: dict[str, tuple[float, float]] = {}
        self._last_anim_t = time.monotonic()

        self._panel_xy: list[float] | None = None
        self._panel_target_xy: list[float] | None = None
        self._panel_h_cur = 250.0
        self._panel_rect = (0.0, 0.0, self.PANEL_W, 250.0)

        self._drag_target: str | None = None
        self._drag_mode: str | None = None
        self._drag_slider: tuple | None = None
        self._drag_start = (0.0, 0.0)
        self._drag_orig: dict[str, object] = {}
        self._hover_target: str | None = None
        self._hover_mode: str | None = None
        self._hover_ctrl: str | None = None
        self._snap_x: float | None = None
        self._snap_y: float | None = None
        self._toolbar_hitboxes: list[tuple[str, tuple[float, float, float, float], object]] = []
        self._ui_hitboxes: list[tuple[str, tuple[float, float, float, float], object]] = []
        self._bg_surf: cairo.ImageSurface | None = None
        self._bg_key: tuple | None = None

        self._font = Pango.FontDescription("Adwaita Sans SemiBold 10")
        self._font_sm = Pango.FontDescription("Adwaita Sans Medium 9")
        self._font_xs = Pango.FontDescription("Adwaita Sans Medium 8")
        self._font_opts = cairo.FontOptions()
        self._font_opts.set_hint_style(cairo.HintStyle.NONE)
        self._font_opts.set_hint_metrics(cairo.HintMetrics.OFF)

        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.set_visual(visual)
        self.set_app_paintable(True)
        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(True)

        GtkLayerShell.init_for_window(self)
        if monitor is not None:
            GtkLayerShell.set_monitor(self, monitor)
        GtkLayerShell.set_layer(self, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_namespace(self, f"cava-layout-editor-{monitor_idx}")
        GtkLayerShell.set_exclusive_zone(self, -1)
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.EXCLUSIVE)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, True)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.BOTTOM, True)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.LEFT, True)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.RIGHT, True)

        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.SCROLL_MASK
            | Gdk.EventMask.KEY_PRESS_MASK
        )
        self.connect("draw", self.on_draw)
        self.connect("button-press-event", self.on_press)
        self.connect("button-release-event", self.on_release)
        self.connect("motion-notify-event", self.on_motion)
        self.connect("scroll-event", self.on_scroll)
        self.connect("key-press-event", self.on_key)

    def _pill_key(self, kind: str) -> str:
        is_c = APP_SETTINGS.get("pill_style", "glass") == "custom"
        if kind == "opacity":
            return "pill_custom_opacity" if is_c else "pill_opacity"
        if kind == "radius":
            return "pill_custom_radius" if is_c else "pill_radius"
        if kind == "scale":
            return "pill_custom_scale" if is_c else "pill_scale"
        return "pill_custom_width" if is_c else "pill_max_width"

    def _eq_key(self, name: str) -> str:
        return f"{self._eq_prefix}{name}"

    def _eq_edge(self) -> str:
        val = str(APP_SETTINGS.get(self._eq_key("eq_edge"), "top" if self._is_sec else "bottom"))
        return val if val in ("bottom", "top", "left", "right") else ("top" if self._is_sec else "bottom")

    def _eq_style(self) -> str:
        if self._is_sec:
            s = str(APP_SETTINGS.get("sec_eq_style", "")).strip()
            if s:
                return s
        return str(APP_SETTINGS.get("eq_style", "wave"))

    def _anim_val(self, key: str, target: float) -> float:
        cur = self._anim_vals.get(key, (target, target))[0]
        self._anim_vals[key] = (cur, target)
        return cur

    def _set_status(self, msg: str) -> None:
        self._theme_status = msg
        self._theme_status_until = time.monotonic() + 2.6

    def _record_undo(self) -> None:
        if self._compare_before:
            self._compare_before = False
            self._after_snap = None
        self._history.push(snapshot_current_theme())

    def _do_undo(self) -> None:
        prev = self._history.undo(snapshot_current_theme())
        if prev is None:
            return
        apply_theme_values(prev, persist=True)
        self._style_flash = 0.75
        self._style_flash_target = self._inspector_target if self._inspector_target in ("pill", "eq") else "pill"

    def _do_redo(self) -> None:
        nxt = self._history.redo(snapshot_current_theme())
        if nxt is None:
            return
        apply_theme_values(nxt, persist=True)
        self._style_flash = 0.75
        self._style_flash_target = self._inspector_target if self._inspector_target in ("pill", "eq") else "pill"

    def _toggle_compare(self) -> None:
        if not self._compare_before:
            self._after_snap = snapshot_current_theme()
            apply_theme_values(self._before_snap, persist=False)
            self._compare_before = True
        else:
            if self._after_snap is not None:
                apply_theme_values(self._after_snap, persist=True)
            self._after_snap = None
            self._compare_before = False

    def _load_font_families(self) -> list[str]:
        if not self._font_families:
            fmap = PangoCairo.font_map_get_default()
            names = {f.get_name() for f in fmap.list_families() if f.get_name()}
            self._font_families = sorted(names, key=str.lower)
        return self._font_families

    def _filtered_fonts(self) -> list[str]:
        fams = self._load_font_families()
        q = self._font_search.strip().lower()
        return [f for f in fams if q in f.lower()] if q else fams

    def _open_font_picker(self) -> None:
        self._load_font_families()
        self._font_search = ""
        self._font_scroll = 0
        self._subview = "fonts"

    def _scan_import_files(self) -> list[tuple[str, str]]:
        seen: set[str] = set()
        out: list[tuple[str, str]] = []
        for d in (
            os.path.expanduser("~/Загрузки"),
            os.path.expanduser("~/Downloads"),
            os.path.expanduser("~/.config/cava-overlay/themes"),
        ):
            if not os.path.isdir(d):
                continue
            try:
                fnames = sorted(os.listdir(d))
            except OSError:
                continue
            for fn in fnames:
                low = fn.lower()
                if not low.endswith(".json"):
                    continue
                full = os.path.join(d, fn)
                if full in seen or not os.path.isfile(full):
                    continue
                try:
                    with open(full, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    if not isinstance(data, dict):
                        continue
                    is_kava_ext = low.endswith(".kava.json")
                    if data.get("format") != THEME_FORMAT and not is_kava_ext:
                        continue
                    tname, _vals = parse_theme_payload(data)
                except Exception:
                    continue
                seen.add(full)
                out.append((tname, full))
        return out

    def _downloads_dir(self) -> str:
        for d in (os.path.expanduser("~/Загрузки"), os.path.expanduser("~/Downloads")):
            if os.path.isdir(d):
                return d
        return os.path.expanduser("~")

    def _open_name_input(self, mode: str, initial: str, target_path: str = "") -> None:
        self._input_mode = mode
        self._input_text = initial
        self._input_target_path = target_path
        self._subview = "name_input"

    def _commit_name_input(self) -> None:
        name = self._input_text.strip()
        if not name:
            self._subview = None
            return
        if self._input_mode == "rename" and self._input_target_path:
            rename_theme(self._input_target_path, name)
        else:
            save_theme(name, snapshot_current_theme())
        self._themes_cache = list_themes()
        self._set_status(tr("theme_saved"))
        self._subview = None

    def _theme_save_new(self) -> None:
        self._open_name_input("save", f"My theme {len(self._themes_cache) + 1}")

    def _theme_export(self, name: str, values: dict | None = None) -> None:
        try:
            dest_dir = self._downloads_dir()
            safe = "".join(c if (c.isalnum() or c in "-_ ") else "-" for c in name).strip().replace(" ", "-") or "theme"
            dest = os.path.join(dest_dir, f"{safe}.kava.json")
            out = export_theme_file(dest, name, values)
            self._set_status(f"{tr('theme_exported')}: {os.path.basename(out)}")
        except Exception:
            self._set_status(tr("theme_error"))

    def _theme_import(self) -> None:
        self._import_files = self._scan_import_files()
        self._import_scroll = 0
        self._subview = "import"

    def _get_presets(self, target: str) -> list[dict]:
        key = "pill_presets" if target == "pill" else "eq_presets"
        raw = APP_SETTINGS.get(key)
        return list(raw) if isinstance(raw, list) else []

    def _save_preset(self, target: str) -> None:
        key = "pill_presets" if target == "pill" else "eq_presets"
        presets = self._get_presets(target)
        used = {str(p.get("name", "")) for p in presets if isinstance(p, dict)}
        num = 1
        while tr("preset_name", n=num) in used:
            num += 1
        name = tr("preset_name", n=num)
        if target == "pill":
            op, rad, sc, mw = active_pill_geom()
            entry = {
                "name": name,
                "style": str(APP_SETTINGS.get("pill_style", "glass")),
                "opacity": float(op),
                "radius": int(round(rad)),
                "scale": float(sc),
                "width": int(round(mw)),
                "hue": float(APP_SETTINGS.get("pill_custom_hue", 0.62)),
                "luma": float(APP_SETTINGS.get("pill_custom_luma", 0.14)),
                "text": float(APP_SETTINGS.get("pill_custom_text", 0.96)),
                "mini_wave": bool(APP_SETTINGS.get("show_mini_wave", True)),
            }
        else:
            entry = {
                "name": name,
                "style": self._eq_style(),
                "edge": self._eq_edge(),
                "height": int(APP_SETTINGS.get(self._eq_key("eq_height"), EQ_HEIGHT)),
                "width_pct": float(APP_SETTINGS.get(self._eq_key("eq_width_pct"), 1.0)),
                "bars": int(APP_SETTINGS.get("eq_bars", 72)),
                "smooth": float(APP_SETTINGS.get("eq_smooth", 0.22)),
                "gap": float(APP_SETTINGS.get("eq_gap", 0.35)),
            }
        if len(presets) >= 8:
            presets = presets[-7:]
        presets.append(entry)
        APP_SETTINGS[key] = presets
        save_settings(APP_SETTINGS, immediate=True)
        self._style_flash = 0.8
        self._style_flash_target = target

    def _apply_preset(self, target: str, idx: int) -> None:
        presets = self._get_presets(target)
        if not (0 <= idx < len(presets)):
            return
        p = presets[idx]
        if target == "pill":
            p_st = str(p.get("style", "glass"))
            APP_SETTINGS["pill_style"] = p_st
            if p_st == "custom":
                APP_SETTINGS["pill_custom_opacity"] = float(p.get("opacity", 0.84))
                APP_SETTINGS["pill_custom_radius"] = int(p.get("radius", 12))
                APP_SETTINGS["pill_custom_scale"] = float(p.get("scale", 1.0))
                APP_SETTINGS["pill_custom_width"] = int(p.get("width", 700))
                APP_SETTINGS["pill_custom_hue"] = float(p.get("hue", 0.62))
                APP_SETTINGS["pill_custom_luma"] = float(p.get("luma", 0.14))
                APP_SETTINGS["pill_custom_text"] = float(p.get("text", 0.96))
            else:
                APP_SETTINGS["pill_opacity"] = float(p.get("opacity", 0.78))
                APP_SETTINGS["pill_radius"] = int(p.get("radius", 12))
                APP_SETTINGS["pill_scale"] = float(p.get("scale", 1.0))
                APP_SETTINGS["pill_max_width"] = int(p.get("width", 920))
            APP_SETTINGS["show_mini_wave"] = bool(p.get("mini_wave", True))
        else:
            APP_SETTINGS[self._eq_key("eq_style")] = str(p.get("style", "wave"))
            APP_SETTINGS[self._eq_key("eq_edge")] = str(p.get("edge", "bottom"))
            APP_SETTINGS[self._eq_key("eq_height")] = int(p.get("height", EQ_HEIGHT))
            APP_SETTINGS[self._eq_key("eq_width_pct")] = float(p.get("width_pct", 1.0))
            APP_SETTINGS["eq_bars"] = int(p.get("bars", 72))
            APP_SETTINGS["eq_smooth"] = float(p.get("smooth", 0.22))
            APP_SETTINGS["eq_gap"] = float(p.get("gap", 0.35))
        save_settings(APP_SETTINGS, immediate=True)
        self._style_flash = 1.0
        self._style_flash_target = target

    def _delete_preset(self, target: str, idx: int) -> None:
        key = "pill_presets" if target == "pill" else "eq_presets"
        presets = self._get_presets(target)
        if 0 <= idx < len(presets):
            presets.pop(idx)
            APP_SETTINGS[key] = presets
            save_settings(APP_SETTINGS, immediate=True)

    def _target_panel_height(self) -> float:
        target = self._inspector_target or "pill"
        if self._subview == "fonts":
            return 14.0 + 28.0 + 12.0 + 30.0 + 8.0 + 8 * 28.0 + 14.0
        if self._subview == "import":
            rows = max(1, min(8, len(self._import_files)))
            return 14.0 + 28.0 + 12.0 + rows * 32.0 + 14.0
        if self._subview == "name_input":
            return 14.0 + 28.0 + 12.0 + 38.0 + 12.0 + 30.0 + 14.0
        if target == "themes":
            n_t = len(self._themes_cache)
            rows_h = max(36.0, min(6, max(1, n_t)) * 34.0)
            return 14.0 + 28.0 + 12.0 + 30.0 + 8.0 + rows_h + 10.0 + 30.0 + 16.0
        if self._gallery_open:
            items = _PILL_STYLE_KEYS if target == "pill" else _EQ_STYLE_KEYS
            b_rows = (len(items) + 1) // 2
            presets = self._get_presets(target)
            p_rows = (len(presets) + 1) // 2
            p_block = 24.0 + 30.0 + (p_rows * (54.0 + 6.0) if p_rows else 0.0)
            return 14.0 + 28.0 + 12.0 + b_rows * 54.0 + max(0, b_rows - 1) * 6.0 + 12.0 + p_block + 12.0
        if target == "pill":
            if self._pill_tab == "font":
                return 14.0 + 28.0 + 12.0 + 30.0 + 8.0 + 34.0 + 4 * 27.0 + 8.0 + 28.0 + 14.0
            if self._pill_tab == "sync":
                return 14.0 + 28.0 + 12.0 + 30.0 + 8.0 + 2 * 27.0 + 10.0 + 28.0 + 14.0
            extra = (3 * 27.0 + 4.0) if APP_SETTINGS.get("pill_style", "glass") == "custom" else 0.0
            border_extra = (27.0 if APP_SETTINGS.get("pill_border_mode", "auto") == "custom" else 0.0) + 27.0 * 2 + 30.0
            return 14.0 + 28.0 + 12.0 + 30.0 + 8.0 + 40.0 + 10.0 + 4 * 27.0 + extra + 4.0 + border_extra + 8.0 + 28.0 + 14.0
        eq_color_extra = 27.0 if APP_SETTINGS.get("eq_color_mode", "cover") == "custom" else 0.0
        return 14.0 + 28.0 + 12.0 + 40.0 + 10.0 + 26.0 + 10.0 + 6 * 27.0 + 30.0 + eq_color_extra + 8.0 + 28.0 + 14.0

    def step_animation(self, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        dt = clamp(t - self._last_anim_t, 0.004, 0.05)
        self._last_anim_t = t
        changed = False

        tgt_open = 0.0 if self._closing else 1.0
        if abs(tgt_open - self._open_anim) > 0.004:
            self._open_anim += (tgt_open - self._open_anim) * (1.0 - math.exp(-dt * (7.2 if self._closing else 6.0)))
            changed = True
        else:
            self._open_anim = tgt_open
            if self._closing:
                self.parent.close_layout_editor()
                return False

        tgt_panel = 1.0 if self._inspector_open else 0.0
        if abs(tgt_panel - self._panel_anim) > 0.004:
            self._panel_anim += (tgt_panel - self._panel_anim) * (1.0 - math.exp(-dt * 12.5))
            changed = True
        else:
            self._panel_anim = tgt_panel
            if not self._inspector_open:
                self._gallery_open = False

        tgt_gal = 1.0 if (self._gallery_open and self._inspector_open) else 0.0
        if abs(tgt_gal - self._gallery_anim) > 0.004:
            self._gallery_anim += (tgt_gal - self._gallery_anim) * (1.0 - math.exp(-dt * 13.0))
            changed = True
        else:
            self._gallery_anim = tgt_gal

        tgt_h = self._target_panel_height()
        if abs(tgt_h - self._panel_h_cur) > 0.3:
            self._panel_h_cur += (tgt_h - self._panel_h_cur) * (1.0 - math.exp(-dt * 13.5))
            changed = True
        else:
            self._panel_h_cur = tgt_h

        if self._panel_target_xy is not None and self._panel_xy is not None:
            kp = 1.0 - math.exp(-dt * 13.0)
            dx = self._panel_target_xy[0] - self._panel_xy[0]
            dy = self._panel_target_xy[1] - self._panel_xy[1]
            if abs(dx) > 0.4 or abs(dy) > 0.4:
                self._panel_xy[0] += dx * kp
                self._panel_xy[1] += dy * kp
                changed = True
            else:
                self._panel_xy = list(self._panel_target_xy)
                self._panel_target_xy = None

        if self._style_flash > 0.005:
            self._style_flash = max(0.0, self._style_flash - dt * 2.8)
            changed = True
        else:
            self._style_flash = 0.0

        kv = 1.0 - math.exp(-dt * 15.0)
        for ak, (cur_v, tgt_v) in list(self._anim_vals.items()):
            if abs(tgt_v - cur_v) > 0.002:
                self._anim_vals[ak] = (cur_v + (tgt_v - cur_v) * kv, tgt_v)
                changed = True
            elif cur_v != tgt_v:
                self._anim_vals[ak] = (tgt_v, tgt_v)

        if self._inspector_open or (not self._is_sec and APP_SETTINGS.get("pill_style", "glass") in ("glass", "neon", "aurora")):
            changed = True
        return changed

    def _pill_rect(self) -> tuple[float, float, float, float]:
        _op, _rad, sc, mw = active_pill_geom()
        sc = clamp(sc, 0.70, 1.55)
        max_w = max(360.0, min(self.mon_w - 40.0, mw))
        pw, ph = max_w * sc, 42.0 * sc
        px, py = APP_SETTINGS.get("pill_x"), APP_SETTINGS.get("pill_y")
        cx = float(px) if px is not None else (self.mon_w * 0.5)
        top_y = float(py) if py is not None else (48.0 + float(APP_SETTINGS.get("pill_y_offset", 6)))
        return (cx - pw * 0.5, top_y, pw, ph)

    def _eq_rect(self) -> tuple[float, float, float, float]:
        edge = self._eq_edge()
        eq_h = clamp(float(APP_SETTINGS.get(self._eq_key("eq_height"), EQ_HEIGHT)), 60.0, 520.0)
        w_pct = clamp(float(APP_SETTINGS.get(self._eq_key("eq_width_pct"), 1.0)), 0.20, 1.0)
        pos_f = clamp(float(APP_SETTINGS.get(self._eq_key("eq_x"), 0.5)), 0.0, 1.0)
        if edge in ("left", "right"):
            eq_len = max(160.0, self.mon_h * w_pct)
            y = clamp(pos_f * self.mon_h - eq_len * 0.5, 0.0, max(0.0, self.mon_h - eq_len))
            edge_m = clamp(float(APP_SETTINGS.get(self._eq_key("eq_margin"), 0)), 0.0, max(0.0, self.mon_w - eq_h))
            x = edge_m if edge == "left" else (self.mon_w - eq_h - edge_m)
            return (x, y, eq_h, eq_len)
        eq_w = max(160.0, self.mon_w * w_pct)
        x = clamp(pos_f * self.mon_w - eq_w * 0.5, 0.0, max(0.0, self.mon_w - eq_w))
        edge_m = clamp(float(APP_SETTINGS.get(self._eq_key("eq_margin"), 0)), 0.0, max(0.0, self.mon_h - eq_h))
        y = edge_m if edge == "top" else (self.mon_h - eq_h - edge_m)
        return (x, y, eq_w, eq_h)

    def _editable_boxes(self) -> list[tuple[str, tuple[float, float, float, float]]]:
        return [("eq", self._eq_rect())] if self._is_sec else [("pill", self._pill_rect()), ("eq", self._eq_rect())]

    def _open_inspector_for(self, target: str, rect: tuple[float, float, float, float], click_xy: tuple[float, float] | None = None) -> None:
        if self._inspector_target != target:
            self._gallery_open = False
        self._inspector_target = target
        ph = self._target_panel_height()
        rx, ry, rw, rh = rect
        if click_xy is not None:
            cx, cy = click_xy
        else:
            cx, cy = rx + rw * 0.5, ry + rh * 0.5

        if target == "eq" and self._eq_edge() in ("left", "right"):
            tx = (rx + rw + 28.0) if self._eq_edge() == "left" else (rx - self.PANEL_W - 28.0)
            ty = cy - ph * 0.5
        elif target == "pill":
            tx = cx - self.PANEL_W * 0.5
            ty = (ry + rh + 32.0) if (ry + rh + 32.0 + ph < self.mon_h - 14.0) else (ry - ph - 32.0)
        else:
            tx = cx - self.PANEL_W * 0.5
            ty = (ry - ph - 32.0) if (ry - ph - 32.0 > 64.0) else (ry + rh + 32.0)
        tx = clamp(tx, 16.0, max(16.0, self.mon_w - self.PANEL_W - 16.0))
        ty = clamp(ty, 74.0, max(74.0, self.mon_h - ph - 16.0))

        if not self._inspector_open or self._panel_xy is None:
            self._panel_xy = [tx, ty]
            self._panel_target_xy = None
        else:
            self._panel_target_xy = [tx, ty]
        self._panel_h_cur = ph if not self._inspector_open else self._panel_h_cur
        self._inspector_open = True
        self._style_flash = 0.7
        self._style_flash_target = target
        self.queue_draw()

    def _current_panel_rect(self) -> tuple[float, float, float, float]:
        ph = self._panel_h_cur
        if self._panel_xy is None:
            self._panel_xy = [(self.mon_w - self.PANEL_W) * 0.5, (self.mon_h - ph) * 0.5]
        px = clamp(self._panel_xy[0], 14.0, max(14.0, self.mon_w - self.PANEL_W - 14.0))
        py = clamp(self._panel_xy[1], 14.0, max(14.0, self.mon_h - ph - 14.0))
        return (px, py, self.PANEL_W, ph)

    def _hit_test_box(self, x: float, y: float, rect: tuple[float, float, float, float], target: str) -> str | None:
        rx, ry, rw, rh = rect
        pad = 14.0
        if not (rx - pad <= x <= rx + rw + pad and ry - pad <= y <= ry + rh + pad):
            return None
        on_l = abs(x - rx) <= pad
        on_r = abs(x - (rx + rw)) <= pad
        on_t = abs(y - ry) <= pad
        on_b = abs(y - (ry + rh)) <= pad
        if target == "pill" and ((on_l or on_r) and (on_t or on_b)):
            return "scale"
        if on_l:
            return "resize_l"
        if on_r:
            return "resize_r"
        if target == "eq" and on_t:
            return "resize_t"
        if target == "eq" and on_b:
            return "resize_b"
        if rx <= x <= rx + rw and ry <= y <= ry + rh:
            return "move"
        return None

    def _snap_val(self, val: float, targets: list[float]) -> tuple[float, float | None]:
        for t in targets:
            if abs(val - t) <= self.SNAP_PX:
                return t, t
        return val, None

    def _apply_slider_x(self, spec: tuple, x: float) -> None:
        sx, sw, lo, hi, step, is_int, key = spec
        frac = clamp((x - sx) / max(1.0, sw), 0.0, 1.0)
        val = clamp(round((lo + frac * (hi - lo)) / step) * step, lo, hi)
        APP_SETTINGS[key] = int(round(val)) if is_int else round(val, 4)
        save_settings(APP_SETTINGS, immediate=False)
        self.queue_draw()

    def _close(self) -> None:
        if self._closing:
            return
        save_settings(APP_SETTINGS, immediate=True)
        self._closing = True
        self.queue_draw()

    def _reset_target(self, target: str) -> None:
        keys = _PILL_RESET_KEYS if target == "pill" else (_SEC_EQ_RESET_KEYS if self._is_sec else _EQ_RESET_KEYS)
        for k in keys:
            APP_SETTINGS[k] = DEFAULT_SETTINGS[k]
        save_settings(APP_SETTINGS, immediate=True)
        self._style_flash = 0.9
        self._style_flash_target = target
        self.queue_draw()

    def on_scroll(self, _widget, event) -> bool:
        if not self._inspector_open:
            return False
        delta = 1 if event.direction == Gdk.ScrollDirection.DOWN else (-1 if event.direction == Gdk.ScrollDirection.UP else 0)
        if event.direction == Gdk.ScrollDirection.SMOOTH:
            ok, _dx, dy = event.get_scroll_deltas()
            if ok and abs(dy) > 0.05:
                delta = 1 if dy > 0 else -1
        if delta == 0:
            return False
        if self._subview == "fonts":
            max_sc = max(0, len(self._filtered_fonts()) - 8)
            self._font_scroll = int(clamp(self._font_scroll + delta * 2, 0, max_sc))
            self.queue_draw()
            return True
        if self._subview == "import":
            max_sc = max(0, len(self._import_files) - 8)
            self._import_scroll = int(clamp(self._import_scroll + delta, 0, max_sc))
            self.queue_draw()
            return True
        return False

    def on_key(self, _widget, event) -> bool:
        if self._subview == "name_input":
            if event.keyval == Gdk.KEY_Escape:
                self._subview = None
                self.queue_draw()
                return True
            if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                self._commit_name_input()
                self.queue_draw()
                return True
            if event.keyval == Gdk.KEY_BackSpace:
                self._input_text = self._input_text[:-1]
                self.queue_draw()
                return True
            uni = Gdk.keyval_to_unicode(event.keyval)
            if uni >= 32 and len(self._input_text) < 40:
                self._input_text += chr(uni)
                self.queue_draw()
                return True
            return True

        if self._subview == "fonts":
            if event.keyval == Gdk.KEY_Escape:
                self._subview = None
                self.queue_draw()
                return True
            if event.keyval == Gdk.KEY_BackSpace:
                self._font_search = self._font_search[:-1]
                self._font_scroll = 0
                self.queue_draw()
                return True
            uni = Gdk.keyval_to_unicode(event.keyval)
            if uni >= 32 and len(self._font_search) < 32 and not (event.state & Gdk.ModifierType.CONTROL_MASK):
                self._font_search += chr(uni)
                self._font_scroll = 0
                self.queue_draw()
                return True

        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        if ctrl and event.keyval in (Gdk.KEY_z, Gdk.KEY_Z):
            if shift:
                self._do_redo()
            else:
                self._do_undo()
            self.queue_draw()
            return True
        if ctrl and event.keyval in (Gdk.KEY_y, Gdk.KEY_Y):
            self._do_redo()
            self.queue_draw()
            return True
        if event.keyval == Gdk.KEY_Escape:
            if self._subview is not None:
                self._subview = None
                self.queue_draw()
            elif self._gallery_open:
                self._gallery_open = False
                self.queue_draw()
            elif self._inspector_open:
                self._inspector_open = False
                self.queue_draw()
            else:
                self._close()
            return True
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._close()
            return True
        if event.keyval in (Gdk.KEY_g, Gdk.KEY_G):
            self._show_grid = not self._show_grid
            self.queue_draw()
            return True
        return False

    def on_press(self, _widget, event) -> bool:
        if self._closing:
            return True
        ex, ey = event.x, event.y

        if event.button == 3:
            for target, rect in self._editable_boxes():
                if self._hit_test_box(ex, ey, rect, target) is not None:
                    self._open_inspector_for(target, rect, (ex, ey))
                    return True
            if self._inspector_open:
                self._inspector_open = False
                self.queue_draw()
            return True

        if event.button != 1:
            return False

        for kind, (bx, by, bw, bh), payload in self._toolbar_hitboxes:
            if bx <= ex <= bx + bw and by <= ey <= by + bh:
                if kind == "monitor":
                    save_settings(APP_SETTINGS, immediate=True)
                    self.parent.switch_layout_editor_monitor(int(payload))
                elif kind == "themes":
                    if self._inspector_open and self._inspector_target == "themes":
                        self._inspector_open = False
                    else:
                        self._themes_cache = list_themes()
                        self._inspector_target = "themes"
                        self._gallery_open = False
                        self._subview = None
                        self._inspector_open = True
                        self._panel_target_xy = [(self.mon_w - self.PANEL_W) * 0.5, 66.0]
                        if self._panel_xy is None:
                            self._panel_xy = list(self._panel_target_xy)
                elif kind == "undo":
                    self._do_undo()
                elif kind == "redo":
                    self._do_redo()
                elif kind == "compare":
                    self._toggle_compare()
                elif kind == "grid":
                    self._show_grid = not self._show_grid
                elif kind == "done":
                    self._close()
                self.queue_draw()
                return True

        if self._inspector_open and self._panel_anim > 0.35:
            for kind, (bx, by, bw, bh), payload in self._ui_hitboxes:
                if bx <= ex <= bx + bw and by <= ey <= by + bh:
                    if kind == "slider":
                        self._record_undo()
                        self._drag_slider = payload
                        self._apply_slider_x(payload, ex)
                    elif kind == "close_panel":
                        self._subview = None
                        self._inspector_open = False
                    elif kind == "subview_back":
                        self._subview = None
                    elif kind == "font_pick_item":
                        self._record_undo()
                        APP_SETTINGS["font_family"] = str(payload)
                        save_settings(APP_SETTINGS, immediate=True)
                        self._style_flash = 0.85
                        self._style_flash_target = "pill"
                        self._subview = None
                    elif kind == "import_pick_item":
                        try:
                            imported = import_theme_file(str(payload))
                            self._record_undo()
                            apply_theme_values(imported["settings"], persist=True)
                            self._themes_cache = list_themes()
                            self._set_status(tr("theme_imported"))
                            self._style_flash = 1.0
                            self._style_flash_target = "pill"
                        except Exception:
                            self._set_status(tr("theme_error"))
                        self._subview = None
                    elif kind == "input_ok":
                        self._commit_name_input()
                    elif kind == "input_cancel":
                        self._subview = None
                    elif kind == "open_gallery":
                        self._gallery_open = not self._gallery_open
                    elif kind == "back_gallery":
                        self._gallery_open = False
                    elif kind == "pill_tab":
                        self._pill_tab = str(payload)
                    elif kind == "border_mode":
                        self._record_undo()
                        APP_SETTINGS["pill_border_mode"] = str(payload)
                        save_settings(APP_SETTINGS, immediate=True)
                        self._style_flash = 0.7
                        self._style_flash_target = "pill"
                    elif kind == "eq_color_mode":
                        self._record_undo()
                        APP_SETTINGS["eq_color_mode"] = str(payload)
                        save_settings(APP_SETTINGS, immediate=True)
                        self._style_flash = 0.7
                        self._style_flash_target = "eq"
                    elif kind == "pick_font":
                        self._open_font_picker()
                    elif kind == "reset_font":
                        self._record_undo()
                        APP_SETTINGS["font_family"] = ""
                        APP_SETTINGS["font_size"] = 0
                        save_settings(APP_SETTINGS, immediate=True)
                        self._style_flash = 0.7
                        self._style_flash_target = "pill"
                    elif kind == "theme_save_new":
                        self._theme_save_new()
                    elif kind == "theme_import":
                        self._theme_import()
                    elif kind == "theme_export":
                        t = self._themes_cache[int(payload)] if isinstance(payload, int) and 0 <= payload < len(self._themes_cache) else None
                        if t is not None:
                            self._theme_export(t["name"], t["settings"])
                        else:
                            self._theme_export("my-theme", snapshot_current_theme())
                    elif kind == "theme_apply":
                        idx = int(payload)
                        if 0 <= idx < len(self._themes_cache):
                            self._record_undo()
                            apply_theme_values(self._themes_cache[idx]["settings"], persist=True)
                            self._style_flash = 1.0
                            self._style_flash_target = "pill"
                    elif kind == "theme_update":
                        idx = int(payload)
                        if 0 <= idx < len(self._themes_cache):
                            t = self._themes_cache[idx]
                            save_theme(t["name"], snapshot_current_theme(), overwrite_path=t["path"])
                            self._themes_cache = list_themes()
                            self._set_status(tr("theme_saved"))
                    elif kind == "theme_rename":
                        idx = int(payload)
                        if 0 <= idx < len(self._themes_cache):
                            t = self._themes_cache[idx]
                            self._open_name_input("rename", t["name"], t["path"])
                    elif kind == "theme_delete":
                        idx = int(payload)
                        if 0 <= idx < len(self._themes_cache):
                            delete_theme(self._themes_cache[idx]["path"])
                            self._themes_cache = list_themes()
                    elif kind == "reset_target":
                        self._record_undo()
                        self._reset_target(str(payload))
                    elif kind == "eq_edge":
                        self._record_undo()
                        APP_SETTINGS[self._eq_key("eq_edge")] = str(payload)
                        APP_SETTINGS[self._eq_key("eq_margin")] = 0
                        APP_SETTINGS[self._eq_key("eq_x")] = 0.5
                        save_settings(APP_SETTINGS, immediate=True)
                        self._style_flash = 0.85
                        self._style_flash_target = "eq"
                    elif kind == "pill_style":
                        self._record_undo()
                        APP_SETTINGS["pill_style"] = payload
                        if payload != "custom" and payload in _PILL_STYLE_PRESETS:
                            APP_SETTINGS["pill_opacity"], APP_SETTINGS["pill_radius"], APP_SETTINGS["glow_intensity"] = _PILL_STYLE_PRESETS[payload]
                            APP_SETTINGS["pill_border_width"] = 0.0
                            APP_SETTINGS["pill_border_alpha"] = 1.0
                            APP_SETTINGS["pill_border_mode"] = "auto"
                        else:
                            self._gallery_open = False
                        save_settings(APP_SETTINGS, immediate=True)
                        self._style_flash = 1.0
                        self._style_flash_target = "pill"
                    elif kind == "save_preset":
                        self._save_preset(str(payload))
                    elif kind == "apply_preset":
                        t, idx = payload
                        self._record_undo()
                        self._apply_preset(str(t), int(idx))
                    elif kind == "del_preset":
                        t, idx = payload
                        self._delete_preset(str(t), int(idx))
                    elif kind == "eq_style":
                        self._record_undo()
                        APP_SETTINGS[self._eq_key("eq_style")] = payload
                        save_settings(APP_SETTINGS, immediate=True)
                        self._style_flash = 1.0
                        self._style_flash_target = "eq"
                    elif kind == "toggle":
                        self._record_undo()
                        APP_SETTINGS[payload] = not bool(APP_SETTINGS.get(payload, True))
                        save_settings(APP_SETTINGS, immediate=True)
                        self._style_flash = 0.65
                        self._style_flash_target = self._inspector_target or "pill"
                    self.queue_draw()
                    return True

            px, py, pw, ph = self._panel_rect
            if px <= ex <= px + pw and py <= ey <= py + ph:
                self._drag_target = "panel"
                self._drag_mode = "move"
                self._panel_target_xy = None
                self._drag_start = (ex, ey)
                self._drag_orig = {"panel_x": px, "panel_y": py}
                return True

        eq_r = self._eq_rect()
        for target, rect in self._editable_boxes():
            mode = self._hit_test_box(ex, ey, rect, target)
            if mode is not None:
                self._drag_target = target
                self._drag_mode = mode
                self._drag_start = (ex, ey)
                pill_r = self._pill_rect()
                self._drag_orig = {
                    "pill_x": float(pill_r[0] + pill_r[2] * 0.5),
                    "pill_y": float(pill_r[1]),
                    "pill_w": float(active_pill_geom()[3]),
                    "pill_scale": float(active_pill_geom()[2]),
                    "eq_x": float(eq_r[0]),
                    "eq_y": float(eq_r[1]),
                    "eq_w": float(eq_r[2]),
                    "eq_h": float(eq_r[3]),
                    "eq_cx": float(eq_r[0] + eq_r[2] * 0.5),
                    "eq_cy": float(eq_r[1] + eq_r[3] * 0.5),
                    "eq_edge": self._eq_edge(),
                }
                self.queue_draw()
                return True
        return False

    def on_release(self, _widget, _event) -> bool:
        dirty = self._drag_target is not None or self._drag_slider is not None
        if self._drag_slider is not None:
            self._drag_slider = None
            save_settings(APP_SETTINGS, immediate=True)
        if self._drag_target is not None:
            if self._drag_target != "panel":
                save_settings(APP_SETTINGS, immediate=True)
            self._drag_target = None
            self._drag_mode = None
            self._snap_x = None
            self._snap_y = None
        if dirty:
            self.queue_draw()
        return True

    def on_motion(self, _widget, event) -> bool:
        if self._closing:
            return True
        ex, ey = event.x, event.y
        if self._drag_slider is not None:
            self._apply_slider_x(self._drag_slider, ex)
            return True

        self._snap_x = None
        self._snap_y = None

        if self._drag_target is None:
            new_ctrl = None
            for kind, (bx, by, bw, bh), payload in self._toolbar_hitboxes:
                if bx <= ex <= bx + bw and by <= ey <= by + bh:
                    new_ctrl = f"tb:{kind}:{payload}"
                    break
            if new_ctrl is None and self._inspector_open and self._panel_anim > 0.35:
                for kind, (bx, by, bw, bh), payload in self._ui_hitboxes:
                    if bx <= ex <= bx + bw and by <= ey <= by + bh:
                        new_ctrl = f"{kind}:{payload}"
                        break
            new_t, new_m = None, None
            if new_ctrl is None:
                in_panel = False
                if self._inspector_open and self._panel_anim > 0.35:
                    px, py, pw, ph = self._panel_rect
                    in_panel = px <= ex <= px + pw and py <= ey <= py + ph
                if not in_panel:
                    for target, rect in self._editable_boxes():
                        m = self._hit_test_box(ex, ey, rect, target)
                        if m is not None:
                            new_t, new_m = target, m
                            break
            if (new_ctrl, new_t, new_m) != (self._hover_ctrl, self._hover_target, self._hover_mode):
                self._hover_ctrl = new_ctrl
                self._hover_target = new_t
                self._hover_mode = new_m
                self._update_cursor(new_m, new_ctrl is not None)
                self.queue_draw()
            return True

        dx = ex - self._drag_start[0]
        dy = ey - self._drag_start[1]
        o = self._drag_orig

        if self._drag_target == "panel":
            self._panel_xy = [float(o["panel_x"]) + dx, float(o["panel_y"]) + dy]
            self.queue_draw()
            return True

        if self._drag_target == "pill":
            if self._drag_mode == "move":
                raw_cx = clamp(float(o["pill_x"]) + dx, 120.0, self.mon_w - 120.0)
                raw_y = clamp(float(o["pill_y"]) + dy, 8.0, self.mon_h - 52.0)
                snapped_cx, sx = self._snap_val(raw_cx, [self.mon_w * 0.5])
                snapped_y, sy = self._snap_val(raw_y, [54.0, self.mon_h * 0.5 - 21.0, self.mon_h - 60.0])
                self._snap_x, self._snap_y = sx, sy
                APP_SETTINGS["pill_x"] = None if sx is not None and abs(sx - self.mon_w * 0.5) < 1.0 else round(snapped_cx, 1)
                APP_SETTINGS["pill_y"] = round(snapped_y, 1)
            elif self._drag_mode in ("resize_l", "resize_r"):
                sign = -1.0 if self._drag_mode == "resize_l" else 1.0
                sc = clamp(float(active_pill_geom()[2]), 0.70, 1.55)
                APP_SETTINGS[self._pill_key("width")] = int(round(clamp(float(o["pill_w"]) + sign * dx * 2.0 / sc, 360.0, self.mon_w - 40.0)))
            elif self._drag_mode == "scale":
                APP_SETTINGS[self._pill_key("scale")] = round(clamp(float(o["pill_scale"]) + (dx + dy) * 0.0022, 0.70, 1.55), 3)
        elif self._drag_target == "eq":
            edge = str(o["eq_edge"])
            if self._drag_mode == "move":
                if ex <= 36.0:
                    edge = "left"
                elif ex >= self.mon_w - 36.0:
                    edge = "right"
                elif ey <= 36.0:
                    edge = "top"
                elif ey >= self.mon_h - 36.0:
                    edge = "bottom"
                APP_SETTINGS[self._eq_key("eq_edge")] = edge
                if edge in ("left", "right"):
                    eq_len = max(160.0, self.mon_h * clamp(float(APP_SETTINGS.get(self._eq_key("eq_width_pct"), 1.0)), 0.20, 1.0))
                    thick = clamp(float(APP_SETTINGS.get(self._eq_key("eq_height"), EQ_HEIGHT)), 60.0, 520.0)
                    raw_cy = clamp(float(o["eq_cy"]) + dy, eq_len * 0.5, self.mon_h - eq_len * 0.5)
                    snapped_cy, sy = self._snap_val(raw_cy, [self.mon_h * 0.5])
                    self._snap_y = sy
                    APP_SETTINGS[self._eq_key("eq_x")] = round(clamp(snapped_cy / max(1.0, self.mon_h), 0.0, 1.0), 4)
                    raw_x = clamp(float(o["eq_x"]) + dx, 0.0, max(0.0, self.mon_w - thick))
                    margin = raw_x if edge == "left" else (self.mon_w - thick - raw_x)
                    if margin <= self.SNAP_PX:
                        margin = 0.0
                        self._snap_x = 0.0 if edge == "left" else float(self.mon_w)
                    APP_SETTINGS[self._eq_key("eq_margin")] = int(round(max(0.0, margin)))
                else:
                    eq_w = max(160.0, self.mon_w * clamp(float(APP_SETTINGS.get(self._eq_key("eq_width_pct"), 1.0)), 0.20, 1.0))
                    thick = clamp(float(APP_SETTINGS.get(self._eq_key("eq_height"), EQ_HEIGHT)), 60.0, 520.0)
                    raw_cx = clamp(float(o["eq_cx"]) + dx, eq_w * 0.5, self.mon_w - eq_w * 0.5)
                    snapped_cx, sx = self._snap_val(raw_cx, [self.mon_w * 0.5])
                    self._snap_x = sx
                    APP_SETTINGS[self._eq_key("eq_x")] = round(clamp(snapped_cx / max(1.0, self.mon_w), 0.0, 1.0), 4)
                    raw_y = clamp(float(o["eq_y"]) + dy, 0.0, max(0.0, self.mon_h - thick))
                    margin = raw_y if edge == "top" else (self.mon_h - thick - raw_y)
                    if margin <= self.SNAP_PX:
                        margin = 0.0
                        self._snap_y = 0.0 if edge == "top" else float(self.mon_h)
                    APP_SETTINGS[self._eq_key("eq_margin")] = int(round(max(0.0, margin)))
            elif edge in ("left", "right"):
                if self._drag_mode in ("resize_t", "resize_b"):
                    oy, oh = float(o["eq_y"]), float(o["eq_h"])
                    new_t = clamp(oy + dy, 0.0, oy + oh - 160.0) if self._drag_mode == "resize_t" else oy
                    new_b = (oy + oh) if self._drag_mode == "resize_t" else clamp(oy + oh + dy, oy + 160.0, self.mon_h)
                    snapped_cy, sy = self._snap_val((new_t + new_b) * 0.5, [self.mon_h * 0.5])
                    self._snap_y = sy
                    APP_SETTINGS[self._eq_key("eq_width_pct")] = round(clamp((new_b - new_t) / max(1.0, self.mon_h), 0.20, 1.0), 4)
                    APP_SETTINGS[self._eq_key("eq_x")] = round(clamp(snapped_cy / max(1.0, self.mon_h), 0.0, 1.0), 4)
                else:
                    delta = dx if (edge == "left" and self._drag_mode == "resize_r") or (edge == "right" and self._drag_mode == "resize_l") else -dx
                    APP_SETTINGS[self._eq_key("eq_height")] = int(round(clamp(float(o["eq_w"]) + delta, 60.0, 520.0)))
            else:
                if self._drag_mode in ("resize_l", "resize_r"):
                    ox, ow = float(o["eq_x"]), float(o["eq_w"])
                    new_l = clamp(ox + dx, 0.0, ox + ow - 160.0) if self._drag_mode == "resize_l" else ox
                    new_r = (ox + ow) if self._drag_mode == "resize_l" else clamp(ox + ow + dx, ox + 160.0, self.mon_w)
                    snapped_cx, sx = self._snap_val((new_l + new_r) * 0.5, [self.mon_w * 0.5])
                    self._snap_x = sx
                    APP_SETTINGS[self._eq_key("eq_width_pct")] = round(clamp((new_r - new_l) / max(1.0, self.mon_w), 0.20, 1.0), 4)
                    APP_SETTINGS[self._eq_key("eq_x")] = round(clamp(snapped_cx / max(1.0, self.mon_w), 0.0, 1.0), 4)
                else:
                    delta = dy if (edge == "top" and self._drag_mode == "resize_b") or (edge == "bottom" and self._drag_mode == "resize_t") else -dy
                    APP_SETTINGS[self._eq_key("eq_height")] = int(round(clamp(float(o["eq_h"]) + delta, 60.0, 520.0)))

        self.queue_draw()
        return True

    def _update_cursor(self, mode: str | None, is_ctrl: bool) -> None:
        gdk_win = self.get_window()
        if gdk_win is None:
            return
        display = gdk_win.get_display()
        name = (
            "pointer" if is_ctrl
            else "grab" if mode == "move"
            else "ew-resize" if mode in ("resize_l", "resize_r")
            else "ns-resize" if mode in ("resize_t", "resize_b")
            else "nwse-resize" if mode == "scale"
            else "default"
        )
        gdk_win.set_cursor(Gdk.Cursor.new_from_name(display, name))

    def _draw_text(self, cr, text: str, x: float, cy: float, alpha: float, font=None, color=(0.96, 0.97, 1.0), align: str = "center") -> None:
        layout = PangoCairo.create_layout(cr)
        PangoCairo.context_set_font_options(layout.get_context(), self._font_opts)
        layout.set_font_description(font or self._font)
        layout.set_text(text, -1)
        _ink, lr = layout.get_pixel_extents()
        cr.set_source_rgba(color[0], color[1], color[2], alpha)
        tx = x if align == "left" else (x - lr.width if align == "right" else x - lr.width * 0.5)
        cr.move_to(tx, cy - lr.height * 0.5)
        PangoCairo.show_layout(cr, layout)

    def _draw_badge(self, cr, text: str, cx: float, cy: float, accent, alpha: float) -> None:
        layout = PangoCairo.create_layout(cr)
        PangoCairo.context_set_font_options(layout.get_context(), self._font_opts)
        layout.set_font_description(self._font_sm)
        layout.set_text(text, -1)
        _ink, lr = layout.get_pixel_extents()
        bw, bh = lr.width + 18.0, lr.height + 10.0
        bx = clamp(cx - bw * 0.5, 10.0, self.mon_w - bw - 10.0)
        by = clamp(cy - bh * 0.5, 10.0, self.mon_h - bh - 10.0)
        _rounded_rect(cr, bx, by, bw, bh, 8.0)
        cr.set_source_rgba(0.05, 0.06, 0.09, 0.86 * alpha)
        cr.fill_preserve()
        cr.set_source_rgba(accent[0], accent[1], accent[2], 0.55 * alpha)
        cr.set_line_width(1.0)
        cr.stroke()
        cr.set_source_rgba(0.95, 0.96, 1.0, 0.95 * alpha)
        cr.move_to(bx + 9.0, by + 5.0)
        PangoCairo.show_layout(cr, layout)

    def _draw_styled_pill_surface(self, cr, rx: float, ry: float, rw: float, rh: float, pr: float, p_style: str, p_op: float, accent, oa: float, mini: bool = False, custom_cfg: dict | None = None) -> None:
        ar, ag, ab = accent
        stops = getattr(self.parent, "cur_stops", [accent, accent, accent])
        s0, s1, s2 = (list(stops) + [accent] * 3)[:3]
        t_now = time.monotonic()
        c_bg, _c_fg, c_border = custom_pill_colors(custom_cfg) if p_style == "custom" else ((0.0, 0.0, 0.0), (1.0, 1.0, 1.0), (1.0, 1.0, 1.0))

        _rounded_rect(cr, rx, ry, rw, rh, pr)
        if p_style == "custom":
            cr.set_source_rgba(c_bg[0], c_bg[1], c_bg[2], min(0.99, p_op) * oa)
        elif p_style == "paper":
            cr.set_source_rgba(0.95, 0.92, 0.87, min(0.98, max(0.72, p_op)) * oa)
        elif p_style == "kraft":
            cr.set_source_rgba(0.80, 0.71, 0.57, min(0.98, max(0.72, p_op)) * oa)
        elif p_style == "frost":
            cr.set_source_rgba(0.90, 0.95, 0.99, min(0.92, max(0.55, p_op)) * oa)
        elif p_style == "crt":
            cr.set_source_rgba(0.02, 0.07, 0.04, min(0.96, p_op) * oa)
        elif p_style == "neon":
            cr.set_source_rgba(0.05 + ar * 0.10, 0.05 + ag * 0.10, 0.09 + ab * 0.14, min(0.95, p_op * 0.92) * oa)
        elif p_style == "aurora":
            aur = cairo.LinearGradient(rx, ry, rx + rw, ry + rh)
            aur.add_color_stop_rgba(0.0, s0[0] * 0.58, s0[1] * 0.58, s0[2] * 0.62, min(0.94, p_op * 0.90) * oa)
            aur.add_color_stop_rgba(0.5, s1[0] * 0.52, s1[1] * 0.52, s1[2] * 0.58, min(0.94, p_op * 0.88) * oa)
            aur.add_color_stop_rgba(1.0, s2[0] * 0.58, s2[1] * 0.58, s2[2] * 0.62, min(0.94, p_op * 0.90) * oa)
            cr.set_source(aur)
        elif p_style == "outline":
            cr.set_source_rgba(0.04, 0.05, 0.08, min(0.42, p_op * 0.28) * oa)
        elif p_style == "oled":
            cr.set_source_rgba(0.0, 0.0, 0.0, min(0.99, p_op) * oa)
        elif p_style == "minimal":
            cr.set_source_rgba(0.05, 0.06, 0.09, min(0.84, p_op * 0.62) * oa)
        else:
            cr.set_source_rgba(0.08 + ar * 0.08, 0.08 + ag * 0.08, 0.11 + ab * 0.09, min(0.96, p_op) * oa)
        cr.fill_preserve()

        blob_mult = 2.0 if p_style == "neon" else (1.3 if p_style == "aurora" else (0.10 if p_style == "minimal" else (0.0 if p_style in ("oled", "outline", "paper", "kraft", "frost", "crt", "custom") else 1.0)))
        if blob_mult > 0.01:
            cr.save()
            cr.clip_preserve()
            blob_a = 0.22 * blob_mult * oa
            for idx_b, (col, fx, fy, spd, rad_k) in enumerate((
                (s0, 0.25, 0.35, 0.70, 0.60),
                (s1, 0.78, 0.60, 0.52, 0.65),
                (s2, 0.50, 0.85, 0.85, 0.50),
            )):
                bx = rx + rw * (fx + 0.14 * math.sin(t_now * spd + idx_b * 2.1))
                by = ry + rh * (fy + 0.12 * math.cos(t_now * (spd * 0.8) + idx_b * 1.7))
                grad = cairo.RadialGradient(bx, by, 1.0, bx, by, max(rw, rh) * rad_k)
                grad.add_color_stop_rgba(0.0, col[0], col[1], col[2], min(0.88, blob_a))
                grad.add_color_stop_rgba(0.6, col[0], col[1], col[2], min(0.55, blob_a * 0.38))
                grad.add_color_stop_rgba(1.0, col[0], col[1], col[2], 0.0)
                cr.set_source(grad)
                cr.paint()
            cr.restore()

        if p_style in ("paper", "kraft"):
            cr.save()
            cr.clip_preserve()
            cr.set_source_rgba(0.28, 0.20, 0.12, (0.05 if p_style == "paper" else 0.085) * oa)
            cr.set_line_width(1.0)
            gy = ry + 3.0
            while gy < ry + rh:
                cr.move_to(rx, gy)
                cr.line_to(rx + rw, gy)
                gy += 5.0 if p_style == "paper" else 4.0
            cr.stroke()
            cr.restore()
        elif p_style == "crt":
            cr.save()
            cr.clip_preserve()
            cr.set_source_rgba(0.18, 0.96, 0.44, 0.08 * oa)
            cr.set_line_width(1.0)
            gy = ry + 2.0
            while gy < ry + rh:
                cr.move_to(rx, gy)
                cr.line_to(rx + rw, gy)
                gy += 3.0
            cr.stroke()
            cr.restore()
        elif p_style == "frost":
            cr.save()
            cr.clip_preserve()
            sheen = cairo.LinearGradient(rx, ry, rx + rw, ry + rh)
            sheen.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.42 * oa)
            sheen.add_color_stop_rgba(0.5, 0.85, 0.94, 1.0, 0.06 * oa)
            sheen.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.25 * oa)
            cr.set_source(sheen)
            cr.paint()
            cr.restore()
        elif p_style == "glass":
            cr.save()
            cr.clip_preserve()
            sheen = cairo.LinearGradient(rx, ry, rx, ry + rh * 0.55)
            sheen.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.16 * oa)
            sheen.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
            cr.set_source(sheen)
            cr.paint()
            cr.restore()

        b_w_ovr = float(APP_SETTINGS.get("pill_border_width", 0.0) or 0.0) if not mini else 0.0
        b_alpha_ovr = clamp(float(APP_SETTINGS.get("pill_border_alpha", 1.0)), 0.0, 1.0) if not mini else 1.0
        b_mode_ovr = str(APP_SETTINGS.get("pill_border_mode", "auto")) if not mini else "auto"
        if b_w_ovr > 0.01 or b_mode_ovr == "custom" or b_alpha_ovr < 0.999:
            b_lw = b_w_ovr if b_w_ovr > 0.01 else 1.6
            if b_mode_ovr == "custom":
                bh = clamp(float(APP_SETTINGS.get("pill_border_hue", 0.58)), 0.0, 1.0)
                br, bg_c, bb = colorsys.hls_to_rgb(bh, 0.70, 0.78)
                cr.set_source_rgba(br, bg_c, bb, 0.92 * b_alpha_ovr * oa)
            else:
                edge = cairo.LinearGradient(rx, ry, rx + rw, ry + rh)
                edge.add_color_stop_rgba(0.0, min(1.0, s0[0] + 0.18), min(1.0, s0[1] + 0.18), min(1.0, s0[2] + 0.18), 0.92 * b_alpha_ovr * oa)
                edge.add_color_stop_rgba(1.0, min(1.0, s2[0] + 0.18), min(1.0, s2[1] + 0.18), min(1.0, s2[2] + 0.18), 0.92 * b_alpha_ovr * oa)
                cr.set_source(edge)
            cr.set_line_width(b_lw)
            cr.stroke()
        elif p_style == "neon":
            cr.save()
            cr.clip_preserve()
            edge_in = cairo.LinearGradient(rx, ry, rx + rw, ry + rh)
            edge_in.add_color_stop_rgba(0.0, min(1.0, s0[0] + 0.20), min(1.0, s0[1] + 0.20), min(1.0, s0[2] + 0.20), 0.34 * oa)
            edge_in.add_color_stop_rgba(0.5, min(1.0, s1[0] + 0.18), min(1.0, s1[1] + 0.18), min(1.0, s1[2] + 0.18), 0.40 * oa)
            edge_in.add_color_stop_rgba(1.0, min(1.0, s2[0] + 0.20), min(1.0, s2[1] + 0.20), min(1.0, s2[2] + 0.20), 0.34 * oa)
            cr.set_source(edge_in)
            cr.set_line_width(4.5 if mini else 7.0)
            cr.stroke_preserve()
            cr.restore()
            edge_g = cairo.LinearGradient(rx, ry, rx + rw, ry + rh)
            edge_g.add_color_stop_rgba(0.0, min(1.0, s0[0] + 0.25), min(1.0, s0[1] + 0.25), min(1.0, s0[2] + 0.25), 0.98 * oa)
            edge_g.add_color_stop_rgba(0.5, min(1.0, s1[0] + 0.20), min(1.0, s1[1] + 0.20), min(1.0, s1[2] + 0.20), 0.99 * oa)
            edge_g.add_color_stop_rgba(1.0, min(1.0, s2[0] + 0.25), min(1.0, s2[1] + 0.25), min(1.0, s2[2] + 0.25), 0.96 * oa)
            cr.set_source(edge_g)
            cr.set_line_width(1.6 if mini else 2.0)
            cr.stroke()
        elif p_style == "outline":
            edge_g = cairo.LinearGradient(rx, ry, rx + rw, ry + rh)
            edge_g.add_color_stop_rgba(0.0, min(1.0, s0[0] + 0.18), min(1.0, s0[1] + 0.18), min(1.0, s0[2] + 0.18), 0.92 * oa)
            edge_g.add_color_stop_rgba(1.0, min(1.0, s2[0] + 0.18), min(1.0, s2[1] + 0.18), min(1.0, s2[2] + 0.18), 0.92 * oa)
            cr.set_source(edge_g)
            cr.set_line_width(1.4 if mini else 1.7)
            cr.stroke()
        elif p_style == "aurora":
            edge_g = cairo.LinearGradient(rx, ry, rx + rw, ry + rh)
            edge_g.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.36 * oa)
            edge_g.add_color_stop_rgba(0.5, min(1.0, s1[0] + 0.25), min(1.0, s1[1] + 0.25), min(1.0, s1[2] + 0.25), 0.44 * oa)
            edge_g.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.26 * oa)
            cr.set_source(edge_g)
            cr.set_line_width(1.1 if mini else 1.3)
            cr.stroke()
        elif p_style == "paper":
            cr.set_source_rgba(0.24, 0.19, 0.14, 0.38 * oa)
            cr.set_line_width(1.2)
            cr.stroke()
        elif p_style == "kraft":
            cr.set_source_rgba(0.35, 0.24, 0.13, 0.56 * oa)
            cr.set_line_width(1.3)
            cr.set_dash([4.0, 3.0])
            cr.stroke()
            cr.set_dash([])
        elif p_style == "frost":
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.78 * oa)
            cr.set_line_width(1.3)
            cr.stroke()
        elif p_style == "crt":
            cr.set_source_rgba(0.24, 0.96, 0.50, 0.72 * oa)
            cr.set_line_width(1.4)
            cr.stroke()
        elif p_style == "custom":
            cr.set_source_rgba(c_border[0], c_border[1], c_border[2], 0.72 * oa)
            cr.set_line_width(1.3)
            cr.stroke()
        elif p_style == "minimal":
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.22 * oa)
            cr.set_line_width(0.9)
            cr.stroke()
        elif p_style == "oled":
            cr.set_source_rgba(ar * 0.35 + 0.65, ag * 0.35 + 0.65, ab * 0.35 + 0.65, 0.38 * oa)
            cr.set_line_width(1.1)
            cr.stroke()
        else:
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.24 * oa)
            cr.set_line_width(1.0)
            cr.stroke()

    def _draw_box(self, cr, rect: tuple[float, float, float, float], target: str, accent, oa: float) -> None:
        rx, ry, rw, rh = rect
        active = (self._drag_target == target) or (self._hover_target == target) or (self._inspector_open and self._inspector_target == target)
        ar, ag, ab = accent
        flash = self._style_flash if self._style_flash_target == target else 0.0
        edge = self._eq_edge()

        if target == "eq":
            _rounded_rect(cr, rx, ry, rw, rh, 10.0)
            cr.set_source_rgba(ar, ag, ab, (0.09 if active else 0.04) * oa)
            cr.fill_preserve()
            cr.save()
            cr.clip_preserve()
            cr.translate(rx, ry)
            sample = self.parent.smooth if any(v > 0.02 for v in self.parent.smooth) else [
                0.18 + 0.34 * abs(math.sin(i * 0.23)) for i in range(len(self.parent.smooth) or 72)
            ]
            eq_h_val = float(APP_SETTINGS.get(self._eq_key("eq_height"), EQ_HEIGHT))
            draw_equalizer_bars(
                cr, int(rw), int(rh), sample, self.parent.color_at,
                vis=0.98 * oa, edge=edge, eq_height_override=eq_h_val, style_override=self._eq_style(),
            )
            cr.restore()
            box_r = 10.0
        else:
            p_op_cfg, p_rad_cfg, p_sc_cfg, _p_mw_cfg = active_pill_geom()
            sc = clamp(p_sc_cfg, 0.70, 1.55)
            box_r = clamp(p_rad_cfg, 6.0, 22.0) * sc
            p_st = APP_SETTINGS.get("pill_style", "glass")
            p_op = clamp(p_op_cfg, 0.30, 1.0)
            self._draw_styled_pill_surface(cr, rx, ry, rw, rh, box_r, p_st, p_op, accent, oa)
            has_wave = bool(APP_SETTINGS.get("show_mini_wave", True))
            if has_wave:
                wx0 = rx + 14.0 * sc
                smooth = self.parent.smooth
                for bi in range(5):
                    lv = smooth[min(len(smooth) - 1, bi * 8)] if smooth else (0.25 + 0.18 * (bi % 3))
                    bh = max(3.0, min(16.0, 3.0 + lv * 16.0)) * sc
                    _rounded_rect(cr, wx0 + bi * 4.2 * sc, ry + (rh - bh) * 0.5, 2.4 * sc, bh, 1.2 * sc)
                    cr.set_source_rgba(ar, ag, ab, 0.90 * oa)
                    cr.fill()
            preview_txt = self.parent.lyrics_bar.cur_line or tr("sample_line")
            if p_st == "custom":
                _, p_fg, _ = custom_pill_colors()
            else:
                p_fg = (0.14, 0.12, 0.10) if p_st == "paper" else ((0.20, 0.14, 0.08) if p_st == "kraft" else ((0.09, 0.15, 0.24) if p_st == "frost" else ((0.40, 1.0, 0.62) if p_st == "crt" else (0.96, 0.97, 1.0))))
            p_fam = str(APP_SETTINGS.get("font_family") or "").strip() or "Adwaita Sans"
            p_fsz = int(APP_SETTINGS.get("font_size") or 0) or 10
            preview_font = Pango.FontDescription(f"{p_fam} SemiBold {max(8.5, min(20.0, p_fsz * 0.9)):g}")
            self._draw_text(cr, preview_txt, rx + rw * 0.5 + (8.0 * sc if has_wave else 0.0), ry + rh * 0.5, 0.96 * oa, preview_font, color=p_fg)

        if flash > 0.01:
            _rounded_rect(cr, rx, ry, rw, rh, box_r)
            cr.set_source_rgba(ar, ag, ab, 0.44 * flash * oa)
            cr.set_line_width(4.0 + 14.0 * (1.0 - flash))
            cr.stroke()

        if active or target == "eq":
            _rounded_rect(cr, rx, ry, rw, rh, box_r)
            cr.set_source_rgba(ar, ag, ab, (0.90 if active else 0.45) * oa)
            cr.set_line_width(1.8 if active else 1.2)
            cr.set_dash([] if active else [7.0, 5.0])
            cr.stroke()
            cr.set_dash([])

        if active:
            handle_col = (1.0, 1.0, 1.0, 0.94 * oa)
            if target == "eq":
                if edge in ("left", "right"):
                    hx = (rx + rw - 3.5) if edge == "left" else (rx - 3.5)
                    handles = ((rx + rw * 0.5 - 12.0, ry - 3.5, 24.0, 7.0), (rx + rw * 0.5 - 12.0, ry + rh - 3.5, 24.0, 7.0), (hx, ry + rh * 0.5 - 24.0, 7.0, 48.0))
                    bx = (rx + rw + 125.0) if edge == "left" else (rx - 125.0)
                    by = ry + rh * 0.5
                else:
                    hy = (ry + rh - 3.5) if edge == "top" else (ry - 3.5)
                    handles = ((rx - 3.5, ry + rh * 0.5 - 12.0, 7.0, 24.0), (rx + rw - 3.5, ry + rh * 0.5 - 12.0, 7.0, 24.0), (rx + rw * 0.5 - 24.0, hy, 48.0, 7.0))
                    bx = rx + rw * 0.5
                    by = (ry - 22.0) if (ry >= 42.0) else (ry + rh + 22.0)
                for hx, hy, hw, hh in handles:
                    _rounded_rect(cr, hx, hy, hw, hh, 3.5)
                    cr.set_source_rgba(*handle_col)
                    cr.fill()
                edge_lbl = _eq_edge_label(edge).lower()
                pct = int(round(clamp(float(APP_SETTINGS.get(self._eq_key("eq_width_pct"), 1.0)), 0.2, 1.0) * 100))
                self._draw_badge(cr, f"EQ · {int(round(rw))}×{int(round(rh))} ({pct}%) · {edge_lbl}", bx, by, accent, oa)
            else:
                for hx, hy, hw, hh in ((rx - 3.5, ry + rh * 0.5 - 12.0, 7.0, 24.0), (rx + rw - 3.5, ry + rh * 0.5 - 12.0, 7.0, 24.0)):
                    _rounded_rect(cr, hx, hy, hw, hh, 3.5)
                    cr.set_source_rgba(*handle_col)
                    cr.fill()
                for cx_h, cy_h in ((rx, ry), (rx + rw, ry), (rx, ry + rh), (rx + rw, ry + rh)):
                    cr.arc(cx_h, cy_h, 5.5, 0.0, 2.0 * math.pi)
                    cr.set_source_rgba(*handle_col)
                    cr.fill()
                    cr.arc(cx_h, cy_h, 5.5, 0.0, 2.0 * math.pi)
                    cr.set_source_rgba(ar, ag, ab, 0.9 * oa)
                    cr.set_line_width(1.2)
                    cr.stroke()
                _op_b, _rad_b, sc_b, mw_b = active_pill_geom()
                sc_pct = int(round(clamp(sc_b, 0.7, 1.55) * 100))
                max_w = int(round(mw_b))
                arrow = "↑" if ry >= self.mon_h * 0.5 else "↓"
                self._draw_badge(cr, f"{tr('pill')} {arrow} · {max_w} px · {sc_pct}%", rx + rw * 0.5, (ry + rh + 22.0) if (ry + rh + 44.0 < self.mon_h) else (ry - 22.0), accent, oa)

    def _draw_chip(self, cr, x: float, y: float, w: float, h: float, label: str, active: bool, kind: str, payload, accent, alpha: float, is_accent: bool = False, store: list | None = None, font=None) -> None:
        ar, ag, ab = accent
        hov_key = f"tb:{kind}:{payload}" if store is self._toolbar_hitboxes else f"{kind}:{payload}"
        hov_a = self._anim_val(f"hov_{hov_key}", 1.0 if self._hover_ctrl == hov_key else 0.0)
        act_a = self._anim_val(f"act_{hov_key}", 1.0 if active else 0.0)
        _rounded_rect(cr, x, y, w, h, 8.0)
        if is_accent:
            cr.set_source_rgba(ar, ag, ab, (0.28 + 0.14 * hov_a) * alpha)
        else:
            cr.set_source_rgba(
                1.0 + (ar - 1.0) * act_a, 1.0 + (ag - 1.0) * act_a, 1.0 + (ab - 1.0) * act_a,
                ((0.06 + 0.08 * hov_a) + (0.16 + 0.05 * hov_a) * act_a) * alpha,
            )
        cr.fill_preserve()
        cr.set_source_rgba(
            ar if (act_a > 0.3 or is_accent) else 1.0,
            ag if (act_a > 0.3 or is_accent) else 1.0,
            ab if (act_a > 0.3 or is_accent) else 1.0,
            ((0.12 + 0.16 * hov_a) + 0.36 * act_a + (0.42 if is_accent else 0.0)) * alpha,
        )
        cr.set_line_width(1.0)
        cr.stroke()
        self._draw_text(cr, label, x + w * 0.5, y + h * 0.5, (0.72 + 0.24 * max(act_a, hov_a, 1.0 if is_accent else 0.0)) * alpha, font or self._font_sm)
        (self._ui_hitboxes if store is None else store).append((kind, (x, y, w, h), payload))

    def _draw_selector(self, cr, x0: float, y: float, inner_w: float, items, active_val: str, anim_key: str, kind: str, accent, alpha: float) -> None:
        ar, ag, ab = accent
        gap = 6.0
        cw = (inner_w - gap * (len(items) - 1)) / len(items)
        idx = next((i for i, (k, _) in enumerate(items) if k == active_val), 0)
        pos = self._anim_val(anim_key, float(idx))
        ix = x0 + pos * (cw + gap)
        _rounded_rect(cr, ix, y, cw, 26.0, 8.0)
        cr.set_source_rgba(ar, ag, ab, 0.26 * alpha)
        cr.fill_preserve()
        cr.set_source_rgba(ar, ag, ab, 0.62 * alpha)
        cr.set_line_width(1.0)
        cr.stroke()
        for i, (k, lbl) in enumerate(items):
            sx = x0 + i * (cw + gap)
            hov_a = self._anim_val(f"hov_{kind}_{k}", 1.0 if self._hover_ctrl == f"{kind}:{k}" else 0.0)
            on = active_val == k
            if not on:
                _rounded_rect(cr, sx, y, cw, 26.0, 8.0)
                cr.set_source_rgba(1.0, 1.0, 1.0, (0.05 + 0.08 * hov_a) * alpha)
                cr.fill()
            self._draw_text(cr, lbl, sx + cw * 0.5, y + 13.0, (0.98 if on else (0.64 + 0.24 * hov_a)) * alpha, self._font_sm)
            self._ui_hitboxes.append((kind, (sx, y, cw, 26.0), k))

    def _draw_slider(self, cr, x0: float, y: float, inner_w: float, key: str, label: str, lo: float, hi: float, step: float, is_int: bool, fmt, accent, alpha: float) -> None:
        ar, ag, ab = accent
        fallback = DEFAULT_SETTINGS.get(key, DEFAULT_SETTINGS.get(key.removeprefix("sec_"), lo))
        val = float(APP_SETTINGS.get(key, fallback))
        frac = self._anim_val(f"sl_{key}", clamp((val - lo) / max(1e-6, hi - lo), 0.0, 1.0))
        bar_w = 176.0
        bar_x = x0 + inner_w - bar_w - 60.0
        spec = (bar_x, bar_w, lo, hi, step, is_int, key)
        is_hov = (self._hover_ctrl == f"slider:{spec}") or (self._drag_slider is not None and self._drag_slider[6] == key)
        hov_a = self._anim_val(f"hov_sl_{key}", 1.0 if is_hov else 0.0)
        by = y + 9.0

        self._draw_text(cr, label, x0, y + 11.0, (0.80 + 0.14 * hov_a) * alpha, self._font_sm, align="left")
        self._draw_text(cr, fmt(val), x0 + inner_w, y + 11.0, (0.80 + 0.16 * hov_a) * alpha, self._font_sm, color=accent, align="right")

        if key == "pill_custom_hue":
            rain = cairo.LinearGradient(bar_x, 0, bar_x + bar_w, 0)
            for s in (0.0, 0.17, 0.33, 0.50, 0.67, 0.83, 1.0):
                rr, gg, bb = colorsys.hls_to_rgb(s, 0.55, 0.82)
                rain.add_color_stop_rgba(s, rr, gg, bb, 0.92 * alpha)
            _rounded_rect(cr, bar_x, by - 1.0, bar_w, 6.0, 3.0)
            cr.set_source(rain)
            cr.fill()
        else:
            _rounded_rect(cr, bar_x, by, bar_w, 4.0, 2.0)
            cr.set_source_rgba(1.0, 1.0, 1.0, (0.13 + 0.08 * hov_a) * alpha)
            cr.fill()
            if frac > 0.005:
                _rounded_rect(cr, bar_x, by, max(4.0, bar_w * frac), 4.0, 2.0)
                cr.set_source_rgba(ar, ag, ab, (0.82 + 0.15 * hov_a) * alpha)
                cr.fill()
        kx = bar_x + bar_w * frac
        if hov_a > 0.02:
            kg = cairo.RadialGradient(kx, by + 2.0, 2.0, kx, by + 2.0, 11.0)
            kg.add_color_stop_rgba(0.0, ar, ag, ab, 0.42 * hov_a * alpha)
            kg.add_color_stop_rgba(1.0, ar, ag, ab, 0.0)
            cr.set_source(kg)
            cr.arc(kx, by + 2.0, 11.0, 0.0, 2.0 * math.pi)
            cr.fill()
        cr.arc(kx, by + 2.0, 5.0 + 1.3 * hov_a, 0.0, 2.0 * math.pi)
        cr.set_source_rgba(0.98, 0.99, 1.0, 0.98 * alpha)
        cr.fill()
        self._ui_hitboxes.append(("slider", (bar_x - 8.0, y, bar_w + 16.0, 22.0), spec))

    def _draw_mini_eq_preview(self, cr, x: float, y: float, w: float, h: float, style: str, accent, alpha: float) -> None:
        t = time.monotonic()
        sample = [0.22 + 0.56 * abs(math.sin(i * 0.34 + t * 2.1)) for i in range(24)]
        cr.save()
        _rounded_rect(cr, x, y, w, h, 7.0)
        cr.set_source_rgba(0.03, 0.04, 0.07, 0.72 * alpha)
        cr.fill_preserve()
        cr.clip()
        cr.translate(x + 4.0, y + 4.0)
        draw_equalizer_bars(
            cr, int(w - 8.0), int(h - 8.0), sample, self.parent.color_at,
            from_top=False, vis=0.95 * alpha, edge="bottom", eq_height_override=h - 4.0, style_override=style,
        )
        cr.restore()

    def _draw_style_button(self, cr, x0: float, y: float, inner_w: float, target: str, accent, alpha: float) -> None:
        ar, ag, ab = accent
        hov_a = self._anim_val("hov_open_gallery", 1.0 if self._hover_ctrl == "open_gallery:open" else 0.0)
        _rounded_rect(cr, x0, y, inner_w, 40.0, 10.0)
        cr.set_source_rgba(1.0 + (ar - 1.0) * 0.25, 1.0 + (ag - 1.0) * 0.25, 1.0 + (ab - 1.0) * 0.25, (0.07 + 0.07 * hov_a) * alpha)
        cr.fill_preserve()
        cr.set_source_rgba(ar, ag, ab, (0.30 + 0.32 * hov_a) * alpha)
        cr.set_line_width(1.0)
        cr.stroke()

        if target == "pill":
            cur = APP_SETTINGS.get("pill_style", "glass")
            label = _pill_style_label(cur)
            self._draw_styled_pill_surface(cr, x0 + 10.0, y + 9.0, 54.0, 22.0, 7.0, cur, 0.85, accent, alpha, mini=True)
        else:
            cur = self._eq_style()
            label = _eq_style_label(cur)
            self._draw_mini_eq_preview(cr, x0 + 10.0, y + 7.0, 54.0, 26.0, cur, accent, alpha)

        self._draw_text(cr, tr("style_row", label=label), x0 + 76.0, y + 20.0, 0.94 * alpha, self._font_sm, align="left")
        self._draw_text(cr, tr("pick"), x0 + inner_w - 12.0, y + 20.0, (0.64 + 0.30 * hov_a) * alpha, self._font_sm, color=accent, align="right")
        self._ui_hitboxes.append(("open_gallery", (x0, y, inner_w, 40.0), "open"))

    def _draw_toolbar(self, cr, accent, oa: float) -> None:
        self._toolbar_hitboxes = []
        gap = 6.0
        pad = 8.0
        btns: list[tuple[str, str, float, object, bool, bool]] = []
        if self.n_monitors > 1:
            for mi in range(self.n_monitors):
                btns.append(("monitor", tr("mon_short", n=mi + 1), 62.0, mi, self.monitor_idx == mi, False))
        btns.append(("themes", tr("themes"), 70.0, "themes", self._inspector_open and self._inspector_target == "themes", False))
        btns.append(("undo", "↶", 32.0, "undo", False, False))
        btns.append(("redo", "↷", 32.0, "redo", False, False))
        btns.append(("compare", tr("before_after_on") if self._compare_before else tr("before_after_off"), 94.0, "compare", self._compare_before, False))
        btns.append(("grid", tr("grid"), 60.0, "grid", self._show_grid, False))
        btns.append(("done", tr("btn_done"), 72.0, "done", False, True))

        bar_w = sum(w for _, _, w, _, _, _ in btns) + gap * (len(btns) - 1) + pad * 2
        bar_h = 40.0
        bx = (self.mon_w - bar_w) * 0.5
        by = 14.0

        _rounded_rect(cr, bx, by, bar_w, bar_h, 13.0)
        cr.set_source_rgba(0.05, 0.06, 0.10, 0.88 * oa)
        cr.fill_preserve()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.15 * oa)
        cr.set_line_width(1.0)
        cr.stroke()

        cx = bx + pad
        for kind, lbl, bw, payload, active, is_acc in btns:
            self._draw_chip(cr, cx, by + 6.0, bw, 28.0, lbl, active, kind, payload, accent, oa, is_accent=is_acc, store=self._toolbar_hitboxes)
            cx += bw + gap

    def _draw_inspector(self, cr, accent, oa: float) -> None:
        self._ui_hitboxes = []
        target = self._inspector_target
        if target is None:
            return
        pa = ease_in_out_cubic(self._panel_anim) * oa
        if pa <= 0.02:
            return
        px, py, pw, ph = self._current_panel_rect()
        self._panel_rect = (px, py, pw, ph)
        ar, ag, ab = accent
        gap = 6.0

        cr.save()
        sc = 0.94 + 0.06 * pa
        pcx, pcy = px + pw * 0.5, py + ph * 0.5
        cr.translate(pcx, pcy)
        cr.scale(sc, sc)
        cr.translate(-pcx, -pcy)

        _rounded_rect(cr, px, py, pw, ph, 16.0)
        cr.set_source_rgba(0.05, 0.06, 0.10, 0.92 * pa)
        cr.fill_preserve()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.16 * pa)
        cr.set_line_width(1.0)
        cr.stroke()

        x0 = px + 16.0
        inner_w = pw - 32.0
        y = py + 14.0

        if self._subview in ("fonts", "import", "name_input"):
            self._draw_chip(cr, x0, y, 78.0, 28.0, tr("back"), False, "subview_back", "back", accent, pa)
            stitle = tr("choose_font") if self._subview == "fonts" else (tr("import_theme") if self._subview == "import" else (tr("theme_rename") if self._input_mode == "rename" else tr("theme_name_prompt")))
            self._draw_text(cr, stitle, x0 + 88.0, y + 14.0, 0.92 * pa, self._font_sm, align="left")
        elif target == "themes":
            title = tr("themes")
            if self._theme_status and time.monotonic() < self._theme_status_until:
                title = f"{title} · {self._theme_status}"
            self._draw_text(cr, title, x0, y + 14.0, 0.95 * pa, self._font, align="left")
        elif self._gallery_open:
            self._draw_chip(cr, x0, y, 78.0, 28.0, tr("back"), False, "back_gallery", "back", accent, pa)
            title = tr("pill_style_title") if target == "pill" else tr("eq_style_title")
            self._draw_text(cr, title, x0 + 88.0, y + 14.0, 0.92 * pa, self._font_sm, align="left")
        else:
            mon_suffix = f" · {tr('mon_short', n=self.monitor_idx + 1)}" if (target == "eq" and self.n_monitors > 1) else ""
            title = tr("pill") if target == "pill" else f"{tr('eq')}{mon_suffix}"
            self._draw_text(cr, title, x0, y + 14.0, 0.95 * pa, self._font, align="left")
            self._draw_chip(cr, x0 + inner_w - 94.0, y, 58.0, 28.0, tr("btn_reset"), False, "reset_target", target, accent, pa)
        self._draw_chip(cr, x0 + inner_w - 30.0, y, 30.0, 28.0, "×", False, "close_panel", "close", accent, pa)
        y += 40.0

        cr.save()
        _rounded_rect(cr, px + 8.0, y - 4.0, pw - 16.0, max(1.0, ph - (y - py) - 6.0), 10.0)
        cr.clip()

        if self._subview == "fonts":
            _rounded_rect(cr, x0, y, inner_w, 26.0, 8.0)
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.08 * pa)
            cr.fill_preserve()
            cr.set_source_rgba(ar, ag, ab, 0.55 * pa)
            cr.set_line_width(1.0)
            cr.stroke()
            cur_q = self._font_search
            cursor = "|" if int(time.monotonic() * 2.0) % 2 == 0 else ""
            search_lbl = f"{cur_q}{cursor}" if cur_q else f"{tr('font_label')}..."
            self._draw_text(cr, search_lbl, x0 + 10.0, y + 13.0, (0.95 if cur_q else 0.48) * pa, self._font_sm, align="left")
            by = y + 34.0
            fams = self._filtered_fonts()
            cur_fam = str(APP_SETTINGS.get("font_family") or "").strip()
            for fam in fams[self._font_scroll : self._font_scroll + 8]:
                f_desc = Pango.FontDescription(f"{fam} 10")
                self._draw_chip(cr, x0, by, inner_w, 24.0, fam, fam == cur_fam, "font_pick_item", fam, accent, pa, font=f_desc)
                by += 28.0
            cr.restore()
            cr.restore()
            return

        if self._subview == "import":
            by = y
            if not self._import_files:
                self._draw_text(cr, tr("no_themes"), x0 + inner_w * 0.5, by + 16.0, 0.62 * pa, self._font_sm)
            else:
                for fn, full in self._import_files[self._import_scroll : self._import_scroll + 8]:
                    self._draw_chip(cr, x0, by, inner_w, 28.0, fn, False, "import_pick_item", full, accent, pa)
                    by += 32.0
            cr.restore()
            cr.restore()
            return

        if self._subview == "name_input":
            _rounded_rect(cr, x0, y + 4.0, inner_w, 30.0, 8.0)
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.09 * pa)
            cr.fill_preserve()
            cr.set_source_rgba(ar, ag, ab, 0.72 * pa)
            cr.set_line_width(1.2)
            cr.stroke()
            cursor = "|" if int(time.monotonic() * 2.0) % 2 == 0 else ""
            self._draw_text(cr, f"{self._input_text}{cursor}", x0 + 10.0, y + 19.0, 0.96 * pa, self._font, align="left")
            hw = (inner_w - gap) * 0.5
            self._draw_chip(cr, x0, y + 46.0, hw, 28.0, tr("back"), False, "input_cancel", "cancel", accent, pa)
            self._draw_chip(cr, x0 + hw + gap, y + 46.0, hw, 28.0, tr("btn_done"), False, "input_ok", "ok", accent, pa, is_accent=True)
            cr.restore()
            cr.restore()
            return

        if target == "themes":
            self._draw_chip(cr, x0, y, inner_w, 28.0, tr("save_theme"), False, "theme_save_new", "save", accent, pa, is_accent=True)
            by = y + 36.0
            if not self._themes_cache:
                self._draw_text(cr, tr("no_themes"), x0 + inner_w * 0.5, by + 16.0, 0.62 * pa, self._font_sm)
                by += 36.0
            else:
                for ti, t in enumerate(self._themes_cache[:6]):
                    row_w = inner_w - 4 * 26.0 - 4.0
                    self._draw_chip(cr, x0, by, row_w, 28.0, t["name"], False, "theme_apply", ti, accent, pa)
                    rx_btn = x0 + row_w + 4.0
                    for bkind, blbl in (("theme_update", "↻"), ("theme_rename", "✎"), ("theme_export", "↗"), ("theme_delete", "×")):
                        self._draw_chip(cr, rx_btn, by, 24.0, 28.0, blbl, False, bkind, ti, accent, pa)
                        rx_btn += 26.0
                    by += 34.0
            by += 6.0
            hw = (inner_w - gap) * 0.5
            self._draw_chip(cr, x0, by, hw, 28.0, tr("import_theme"), False, "theme_import", "import", accent, pa)
            self._draw_chip(cr, x0 + hw + gap, by, hw, 28.0, tr("export_theme"), False, "theme_export", "current", accent, pa)
            cr.restore()
            cr.restore()
            return

        gal_a = self._gallery_anim * pa
        set_a = (1.0 - self._gallery_anim) * pa

        if set_a > 0.02:
            by = y
            bx0 = x0 - self._gallery_anim * 22.0
            if target == "pill":
                tw_tab = (inner_w - gap * 2.0) / 3.0
                self._draw_chip(cr, bx0, by, tw_tab, 26.0, tr("tab_look"), self._pill_tab == "look", "pill_tab", "look", accent, set_a)
                self._draw_chip(cr, bx0 + tw_tab + gap, by, tw_tab, 26.0, tr("tab_font"), self._pill_tab == "font", "pill_tab", "font", accent, set_a)
                self._draw_chip(cr, bx0 + (tw_tab + gap) * 2.0, by, tw_tab, 26.0, tr("tab_sync"), self._pill_tab == "sync", "pill_tab", "sync", accent, set_a)
                by += 34.0
                if self._pill_tab == "sync":
                    ms_u = tr("ms_unit")
                    for spec in (
                        ("sync_offset_ms", tr("sync_offset"), -500, 500, 10, True, lambda v: f"{int(round(v)):+d} {ms_u}"),
                        ("progress_smooth", tr("smoothness"), 0.05, 0.35, 0.01, False, lambda v: f"{v:.2f}"),
                    ):
                        self._draw_slider(cr, bx0, by, inner_w, *spec, accent, set_a)
                        by += 27.0
                    by += 8.0
                    tw = (inner_w - gap) * 0.5
                    self._draw_chip(cr, bx0, by, tw, 28.0, tr("word_sync"), bool(APP_SETTINGS.get("use_lyricsplus", True)), "toggle", "use_lyricsplus", accent, set_a)
                    self._draw_chip(cr, bx0 + tw + gap, by, tw, 28.0, tr("pseudo_karaoke"), bool(APP_SETTINGS.get("word_fallback_sweep", False)), "toggle", "word_fallback_sweep", accent, set_a)
                elif self._pill_tab == "font":
                    cur_fam = str(APP_SETTINGS.get("font_family") or "").strip() or tr("font_default")
                    self._draw_chip(cr, bx0, by, inner_w - 64.0, 28.0, f"{tr('font_label')}: {cur_fam}", False, "pick_font", "font", accent, set_a, is_accent=True)
                    self._draw_chip(cr, bx0 + inner_w - 58.0, by, 58.0, 28.0, tr("btn_reset"), False, "reset_font", "font", accent, set_a)
                    by += 36.0
                    cur_fsz = int(APP_SETTINGS.get("font_size") or 0)
                    for spec in (
                        ("font_size", tr("font_size"), 0, 28, 1, True, lambda v: tr("font_default") if int(round(v)) <= 0 else f"{int(round(v))} pt"),
                        ("glow_intensity", tr("glow"), 0.0, 2.0, 0.05, False, lambda v: f"{int(round(v * 100))}%"),
                        ("word_swell", tr("word_swell"), 0.0, 0.14, 0.005, False, lambda v: f"+{v * 100:.1f}%"),
                    ):
                        self._draw_slider(cr, bx0, by, inner_w, *spec, accent, set_a)
                        by += 27.0
                    by += 8.0
                    self._draw_chip(cr, bx0, by, inner_w, 28.0, tr("show_dots"), bool(APP_SETTINGS.get("show_embers", True)), "toggle", "show_embers", accent, set_a)
                else:
                    self._draw_style_button(cr, bx0, by, inner_w, target, accent, set_a)
                    by += 50.0
                    max_pill_w = int(max(520, self.mon_w - 40))
                    for spec in (
                        (self._pill_key("opacity"), tr("opacity"), 0.35, 1.0, 0.02, False, lambda v: f"{int(round(v * 100))}%"),
                        (self._pill_key("radius"), tr("radius"), 6, 22, 1, True, lambda v: f"{int(round(v))} px"),
                        (self._pill_key("scale"), tr("scale"), 0.70, 1.55, 0.02, False, lambda v: f"{int(round(v * 100))}%"),
                        (self._pill_key("width"), tr("width"), 360, max_pill_w, 10, True, lambda v: f"{int(round(v))} px"),
                    ):
                        self._draw_slider(cr, bx0, by, inner_w, *spec, accent, set_a)
                        by += 27.0
                    if APP_SETTINGS.get("pill_style", "glass") == "custom":
                        by += 4.0
                        for spec in (
                            ("pill_custom_hue", tr("custom_hue"), 0.0, 1.0, 0.01, False, lambda v: f"{int(round(v * 360))}°"),
                            ("pill_custom_luma", tr("custom_luma"), 0.02, 0.96, 0.01, False, lambda v: f"{int(round(v * 100))}%"),
                            ("pill_custom_text", tr("custom_text"), 0.06, 1.0, 0.02, False, lambda v: f"{int(round(v * 100))}%"),
                        ):
                            self._draw_slider(cr, bx0, by, inner_w, *spec, accent, set_a)
                            by += 27.0
                    by += 4.0
                    bm_cur = str(APP_SETTINGS.get("pill_border_mode", "auto"))
                    self._draw_selector(cr, bx0, by, inner_w, (("auto", tr("border_auto")), ("custom", tr("border_custom"))), bm_cur, "pill_border_mode_pos", "border_mode", accent, set_a)
                    by += 30.0
                    for spec in (
                        ("pill_border_width", tr("border_width"), 0.0, 4.5, 0.1, False, lambda v: tr("border_auto") if v <= 0.05 else f"{v:.1f} px"),
                        ("pill_border_alpha", tr("border_alpha"), 0.0, 1.0, 0.02, False, lambda v: f"{int(round(v * 100))}%"),
                    ):
                        self._draw_slider(cr, bx0, by, inner_w, *spec, accent, set_a)
                        by += 27.0
                    if bm_cur == "custom":
                        self._draw_slider(cr, bx0, by, inner_w, "pill_border_hue", tr("border_hue"), 0.0, 1.0, 0.01, False, lambda v: f"{int(round(v * 360))}°", accent, set_a)
                        by += 27.0
                    by += 8.0
                    tw = (inner_w - gap) * 0.5
                    self._draw_chip(cr, bx0, by, tw, 28.0, tr("mini_wave"), bool(APP_SETTINGS.get("show_mini_wave", True)), "toggle", "show_mini_wave", accent, set_a)
                    self._draw_chip(cr, bx0 + tw + gap, by, tw, 28.0, tr("on_top"), bool(APP_SETTINGS.get("lyrics_on_top", False)), "toggle", "lyrics_on_top", accent, set_a)
            else:
                self._draw_style_button(cr, bx0, by, inner_w, target, accent, set_a)
                by += 50.0
                self._draw_selector(cr, bx0, by, inner_w, _eq_edges(), self._eq_edge(), f"{self._eq_prefix}eq_edge_pos", "eq_edge", accent, set_a)
                by += 36.0
                is_vert = self._eq_edge() in ("left", "right")
                for spec in (
                    (self._eq_key("eq_height"), tr("thickness") if is_vert else tr("height"), 60, 520, 10, True, lambda v: f"{int(round(v))} px"),
                    (self._eq_key("eq_width_pct"), tr("length") if is_vert else tr("width"), 0.20, 1.0, 0.02, False, lambda v: f"{int(round(v * 100))}%"),
                    ("eq_bars", tr("bars"), 24, 72, 4, True, lambda v: f"{int(round(v))}"),
                    ("eq_smooth", tr("smoothness"), 0.08, 0.65, 0.02, False, lambda v: f"{v:.2f}"),
                    ("eq_gap", tr("gap"), 0.10, 0.65, 0.03, False, lambda v: f"{int(round(v * 100))}%"),
                    ("eq_alpha", tr("eq_alpha"), 0.20, 1.0, 0.02, False, lambda v: f"{int(round(v * 100))}%"),
                ):
                    self._draw_slider(cr, bx0, by, inner_w, *spec, accent, set_a)
                    by += 27.0
                ec_mode = str(APP_SETTINGS.get("eq_color_mode", "cover"))
                self._draw_selector(cr, bx0, by, inner_w, (("cover", tr("eq_color_cover")), ("custom", tr("eq_color_custom"))), ec_mode, "eq_cm_pos", "eq_color_mode", accent, set_a)
                by += 30.0
                if ec_mode == "custom":
                    self._draw_slider(cr, bx0, by, inner_w, "eq_custom_hue", tr("eq_hue"), 0.0, 1.0, 0.01, False, lambda v: f"{int(round(v * 360))}°", accent, set_a)
                    by += 27.0
                by += 8.0
                show_lbl = tr("show_on_mon", n=self.monitor_idx + 1) if self.n_monitors > 1 else tr("show_eq")
                self._draw_chip(cr, bx0, by, inner_w, 28.0, show_lbl, bool(APP_SETTINGS.get(self._eq_show_key, True)), "toggle", self._eq_show_key, accent, set_a)

        if gal_a > 0.02:
            bx0 = x0 + (1.0 - self._gallery_anim) * 22.0
            items = _pill_styles() if target == "pill" else _eq_styles()
            cur_val = APP_SETTINGS.get("pill_style", "glass") if target == "pill" else self._eq_style()
            hit_kind = "pill_style" if target == "pill" else "eq_style"
            cols, cg = 2, 6.0
            cw = (inner_w - cg) / cols
            ch = 54.0
            for idx, (skey, slbl) in enumerate(items):
                is_last_odd = (idx == len(items) - 1) and (len(items) % cols == 1)
                col_i, row_i = idx % cols, idx // cols
                cx = bx0 if is_last_odd else (bx0 + col_i * (cw + cg))
                card_w = inner_w if is_last_odd else cw
                cy = y + row_i * (ch + cg)
                active = cur_val == skey
                hov_a = self._anim_val(f"hov_gal_{hit_kind}_{skey}", 1.0 if self._hover_ctrl == f"{hit_kind}:{skey}" else 0.0)
                _rounded_rect(cr, cx, cy, card_w, ch, 10.0)
                cr.set_source_rgba(ar if active else 1.0, ag if active else 1.0, ab if active else 1.0, (0.14 if active else (0.04 + 0.06 * hov_a)) * gal_a)
                cr.fill_preserve()
                cr.set_source_rgba(ar if active else 1.0, ag if active else 1.0, ab if active else 1.0, (0.78 if active else (0.12 + 0.20 * hov_a)) * gal_a)
                cr.set_line_width(1.6 if active else 1.0)
                cr.stroke()

                if target == "pill":
                    self._draw_styled_pill_surface(cr, cx + 12.0, cy + 7.0, card_w - 24.0, 22.0, 7.0, skey, _PILL_STYLE_PRESETS[skey][0], accent, gal_a, mini=True)
                    if skey == "custom":
                        _, aa_col, _ = custom_pill_colors()
                    else:
                        aa_col = (0.96, 0.97, 1.0)
                    self._draw_text(cr, "Aa", cx + card_w * 0.5, cy + 18.0, 0.92 * gal_a, self._font_xs, color=aa_col)
                else:
                    self._draw_mini_eq_preview(cr, cx + 10.0, cy + 5.0, card_w - 20.0, 28.0, skey, accent, gal_a)

                lbl_show = tr("custom_configure") if (target == "pill" and skey == "custom" and active) else slbl
                self._draw_text(cr, lbl_show, cx + card_w * 0.5, cy + ch - 10.0, (0.98 if active else 0.72 + 0.2 * hov_a) * gal_a, self._font_xs)
                if self._gallery_anim > 0.45:
                    self._ui_hitboxes.append((hit_kind, (cx, cy, card_w, ch), skey))

            b_rows = (len(items) + 1) // 2
            py_sec = y + b_rows * ch + max(0, b_rows - 1) * cg + 12.0
            self._draw_text(cr, tr("my_presets"), bx0, py_sec + 10.0, 0.78 * gal_a, self._font_xs, align="left")
            if self._gallery_anim > 0.45:
                self._draw_chip(cr, bx0, py_sec + 22.0, inner_w, 26.0, tr("save_preset"), False, "save_preset", target, accent, gal_a, is_accent=True)
            presets = self._get_presets(target)
            py_cards = py_sec + 54.0
            for pi, p in enumerate(presets):
                col_i, row_i = pi % cols, pi // cols
                cx = bx0 + col_i * (cw + cg)
                cy = py_cards + row_i * (ch + cg)
                _rounded_rect(cr, cx, cy, cw, ch, 10.0)
                hov_p = self._hover_ctrl == f"apply_preset:{(target, pi)}"
                cr.set_source_rgba(1.0, 1.0, 1.0, (0.10 if hov_p else 0.045) * gal_a)
                cr.fill_preserve()
                cr.set_source_rgba(1.0, 1.0, 1.0, (0.28 if hov_p else 0.12) * gal_a)
                cr.set_line_width(1.0)
                cr.stroke()

                if target == "pill":
                    ps = str(p.get("style", "glass"))
                    pcfg = {"pill_custom_hue": p.get("hue", 0.62), "pill_custom_luma": p.get("luma", 0.14), "pill_custom_text": p.get("text", 0.96)}
                    self._draw_styled_pill_surface(cr, cx + 10.0, cy + 7.0, cw - 36.0, 22.0, 7.0, ps, float(p.get("opacity", 0.78)), accent, gal_a, mini=True, custom_cfg=pcfg)
                    if ps == "custom":
                        _, aa_col, _ = custom_pill_colors(pcfg)
                    else:
                        aa_col = (0.14, 0.12, 0.10) if ps in ("paper", "kraft", "frost") else ((0.40, 1.0, 0.62) if ps == "crt" else (0.96, 0.97, 1.0))
                    self._draw_text(cr, "Aa", cx + (cw - 26.0) * 0.5 + 5.0, cy + 18.0, 0.92 * gal_a, self._font_xs, color=aa_col)
                else:
                    self._draw_mini_eq_preview(cr, cx + 8.0, cy + 5.0, cw - 34.0, 28.0, str(p.get("style", "wave")), accent, gal_a)

                self._draw_text(cr, str(p.get("name", tr("preset_name", n=pi + 1))), cx + cw * 0.5, cy + ch - 10.0, 0.88 * gal_a, self._font_xs)
                dx_b, dy_b = cx + cw - 21.0, cy + 5.0
                hov_d = self._hover_ctrl == f"del_preset:{(target, pi)}"
                _rounded_rect(cr, dx_b, dy_b, 16.0, 16.0, 5.0)
                cr.set_source_rgba(0.95, 0.35, 0.35, (0.55 if hov_d else 0.18) * gal_a)
                cr.fill()
                self._draw_text(cr, "×", dx_b + 8.0, dy_b + 8.0, (0.98 if hov_d else 0.76) * gal_a, self._font_xs)
                if self._gallery_anim > 0.45:
                    self._ui_hitboxes.append(("del_preset", (dx_b - 2.0, dy_b - 2.0, 20.0, 20.0), (target, pi)))
                    self._ui_hitboxes.append(("apply_preset", (cx, cy, cw, ch), (target, pi)))

        cr.restore()
        cr.restore()

    def _get_bg_surface(self, accent) -> cairo.ImageSurface:
        qa = tuple(round(c, 2) for c in accent)
        key = (self.mon_w, self.mon_h, self._show_grid, qa)
        if self._bg_surf is not None and self._bg_key == key:
            return self._bg_surf
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, self.mon_w, self.mon_h)
        gcr = cairo.Context(surf)
        gcr.set_source_rgba(0.02, 0.03, 0.06, 0.30)
        gcr.paint()
        if self._show_grid:
            step = 80
            gcr.set_source_rgba(1.0, 1.0, 1.0, 0.05)
            gcr.set_line_width(1.0)
            for gx in range(step, self.mon_w, step):
                gcr.move_to(gx + 0.5, 0)
                gcr.line_to(gx + 0.5, self.mon_h)
            for gy in range(step, self.mon_h, step):
                gcr.move_to(0, gy + 0.5)
                gcr.line_to(self.mon_w, gy + 0.5)
            gcr.stroke()
            gcr.set_source_rgba(qa[0], qa[1], qa[2], 0.16)
            gcr.set_dash([5.0, 6.0])
            gcr.move_to(self.mon_w * 0.5, 0)
            gcr.line_to(self.mon_w * 0.5, self.mon_h)
            gcr.move_to(0, self.mon_h * 0.5)
            gcr.line_to(self.mon_w, self.mon_h * 0.5)
            gcr.stroke()
        self._bg_surf = surf
        self._bg_key = key
        return surf

    def on_draw(self, widget, cr) -> bool:
        del widget
        oa = ease_in_out_cubic(self._open_anim)
        cr.save()
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.restore()
        if oa <= 0.005:
            return False

        accent = tuple(self.parent.cur_stops[0])
        cr.save()
        cr.set_source_surface(self._get_bg_surface(accent), 0.0, 0.0)
        cr.paint_with_alpha(oa)
        cr.restore()

        if self._snap_x is not None:
            cr.set_source_rgba(accent[0], accent[1], accent[2], 0.78 * oa)
            cr.set_line_width(1.5)
            cr.move_to(self._snap_x, 0)
            cr.line_to(self._snap_x, self.mon_h)
            cr.stroke()
        if self._snap_y is not None:
            cr.set_source_rgba(accent[0], accent[1], accent[2], 0.78 * oa)
            cr.set_line_width(1.5)
            cr.move_to(0, self._snap_y)
            cr.line_to(self.mon_w, self._snap_y)
            cr.stroke()

        self._draw_box(cr, self._eq_rect(), "eq", accent, oa)
        if not self._is_sec:
            self._draw_box(cr, self._pill_rect(), "pill", accent, oa)
        self._draw_toolbar(cr, accent, oa)
        self._draw_inspector(cr, accent, oa)
        return False
