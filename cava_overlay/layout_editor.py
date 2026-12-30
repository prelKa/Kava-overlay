from __future__ import annotations

import json
import math
import os
import re
import time

import cairo
from gi.repository import Gdk, Gtk, GtkLayerShell, Pango, PangoCairo

from .config import APP_SETTINGS, DEFAULT_SETTINGS, EQ_HEIGHT, active_pill_geom, clamp, ease_in_out_cubic, save_settings
from .editor_panels import EditorInspector, eq_edge_label
from .equalizer import compute_eq_geometry, draw_equalizer_bars
from .i18n import tr
from .lyrics_models import WordSpan
from .romanize import romanize_text
from .themes import (
    EQ_STYLE_KEYS,
    PILL_STYLE_KEYS,
    PILL_STYLE_PRESETS,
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
from .ui_cairo import (
    compute_seg_drag,
    draw_glass_panel,
    draw_pango_text,
    draw_pill_surface,
    get_seg_anim as _get_seg_anim,
    step_seg_springs,
    pill_ink_colors,
    rounded_rect,
)

_PILL_RESET_KEYS = (
    "pill_x", "pill_y", "pill_scale", "pill_max_width",
    "pill_style", "pill_opacity", "pill_radius", "show_mini_wave",
    "pill_custom_hue", "pill_custom_luma", "pill_custom_text",
    "pill_custom_opacity", "pill_custom_radius", "pill_custom_scale", "pill_custom_width",
    "pill_border_width", "pill_border_alpha", "pill_border_mode", "pill_border_hue",
    "font_family", "font_size", "pill_romanize", "pill_wait_style", "pill_wait_morph",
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
        self._preview_wait_anim = 0.0
        self._wait_hover_hold_until = 0.0
        self._demo_words_cache: tuple[str, list[WordSpan]] = ("", [])
        self._closing = False
        self._history = ThemeHistory(limit=40)
        self._before_snap = snapshot_current_theme()
        self._compare_before = False
        self._after_snap: dict | None = None
        self._theme_status = ""
        self._theme_status_until = 0.0
        self._themes_cache: list[dict] = list_themes()
        self._themes_scroll = 0
        self._gallery_scroll = 0.0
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
        self._seg_state: dict[str, dict[str, float | None]] = {}
        self._last_anim_t = time.monotonic()

        self._panel_xy: list[float] | None = None
        self._panel_target_xy: list[float] | None = None
        self._panel_h_cur = 250.0
        self._panel_rect = (0.0, 0.0, self.PANEL_W, 250.0)

        self._drag_target: str | None = None
        self._drag_mode: str | None = None
        self._drag_recorded = False
        self._drag_slider: tuple | None = None
        self._drag_seg_kind: str | None = None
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
        self.inspector = EditorInspector(self)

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

    def get_seg_anim(self, key: str, target_idx: float) -> tuple[float, float, float]:
        return _get_seg_anim(self._seg_state, key, target_idx)

    def _clear_seg_drag(self) -> None:
        self._drag_seg_kind = None
        for st in self._seg_state.values():
            st["drag_pos"] = None

    def _apply_seg_value(self, kind: str, payload) -> None:
        if kind == "pill_tab":
            self._pill_tab = str(payload)
        elif kind == "pill_romanize" and APP_SETTINGS.get("pill_romanize") != str(payload):
            APP_SETTINGS["pill_romanize"] = str(payload)
            save_settings(APP_SETTINGS, immediate=False)
            if hasattr(self.parent, "sync"):
                self.parent.sync.clear_snapshot()
            self._wait_hover_hold_until = 0.0
            self._style_flash = 0.7
            self._style_flash_target = "pill"
        elif kind == "pill_wait_style":
            self._wait_hover_hold_until = time.monotonic() + 1.2
            if APP_SETTINGS.get("pill_wait_style") != str(payload):
                APP_SETTINGS["pill_wait_style"] = str(payload)
                save_settings(APP_SETTINGS, immediate=False)
                self._style_flash = 0.7
                self._style_flash_target = "pill"
        elif kind == "pill_wait_morph":
            self._wait_hover_hold_until = time.monotonic() + 1.2
            if APP_SETTINGS.get("pill_wait_morph") != str(payload):
                APP_SETTINGS["pill_wait_morph"] = str(payload)
                save_settings(APP_SETTINGS, immediate=False)
                self._style_flash = 0.7
                self._style_flash_target = "pill"
        elif kind == "border_mode" and APP_SETTINGS.get("pill_border_mode") != str(payload):
            APP_SETTINGS["pill_border_mode"] = str(payload)
            save_settings(APP_SETTINGS, immediate=False)
            self._style_flash = 0.7
            self._style_flash_target = "pill"
        elif kind == "eq_color_mode" and APP_SETTINGS.get("eq_color_mode") != str(payload):
            APP_SETTINGS["eq_color_mode"] = str(payload)
            save_settings(APP_SETTINGS, immediate=False)
            self._style_flash = 0.7
            self._style_flash_target = "eq"
        elif kind == "eq_edge" and APP_SETTINGS.get(self._eq_key("eq_edge")) != str(payload):
            APP_SETTINGS[self._eq_key("eq_edge")] = str(payload)
            APP_SETTINGS[self._eq_key("eq_margin")] = 0
            APP_SETTINGS[self._eq_key("eq_x")] = 0.5
            save_settings(APP_SETTINGS, immediate=False)
            self._style_flash = 0.85
            self._style_flash_target = "eq"

    def _apply_seg_drag(self, kind: str, ex: float) -> None:
        chosen = compute_seg_drag(self._ui_hitboxes, self._seg_state, kind, ex)
        if chosen is not None:
            self._apply_seg_value(kind, chosen)
        self.queue_draw()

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
            items = PILL_STYLE_KEYS if target == "pill" else EQ_STYLE_KEYS
            ch = 54.0
            b_rows = (len(items) + 1) // 2
            presets = self._get_presets(target)
            p_rows = (len(presets) + 1) // 2
            p_block = 24.0 + 30.0 + (p_rows * (ch + 6.0) if p_rows else 0.0)
            raw_h = 14.0 + 40.0 + b_rows * ch + max(0, b_rows - 1) * 6.0 + 10.0 + p_block + 12.0
            return min(raw_h, max(320.0, self.mon_h - 88.0))
        if target == "pill":
            if self._pill_tab == "font":
                return 14.0 + 40.0 + 34.0 + 36.0 + 3 * 27.0 + 8.0 + 36.0 + 18.0 + 34.0 + 18.0 + 26.0 + 14.0
            if self._pill_tab == "sync":
                return 14.0 + 40.0 + 34.0 + 2 * 27.0 + 8.0 + 28.0 + 14.0
            extra = (4.0 + 3 * 27.0) if APP_SETTINGS.get("pill_style", "glass") == "custom" else 0.0
            border_extra = 4.0 + 30.0 + 2 * 27.0 + (27.0 if APP_SETTINGS.get("pill_border_mode", "auto") == "custom" else 0.0)
            return 14.0 + 40.0 + 34.0 + 50.0 + 4 * 27.0 + extra + border_extra + 8.0 + 36.0 + 18.0 + 26.0 + 14.0
        eq_color_extra = 27.0 if APP_SETTINGS.get("eq_color_mode", "cover") == "custom" else 0.0
        return 14.0 + 40.0 + 50.0 + 36.0 + 6 * 27.0 + 30.0 + eq_color_extra + 8.0 + 28.0 + 14.0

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

        if step_seg_springs(self._seg_state, self._drag_seg_kind, dt):
            changed = True

        in_wait = self._want_wait_preview(t)
        tgt_wait = 1.0 if in_wait else 0.0
        if tgt_wait > self._preview_wait_anim:
            self._preview_wait_anim = min(1.0, self._preview_wait_anim + dt / 0.42)
            changed = True
        elif tgt_wait < self._preview_wait_anim:
            self._preview_wait_anim = max(0.0, self._preview_wait_anim - dt / 0.38)
            changed = True

        if in_wait or (not self._is_sec and APP_SETTINGS.get("pill_style", "glass") in ("glass", "neon", "aurora")):
            changed = True
        return changed

    def _want_wait_preview(self, now_t: float | None = None) -> bool:
        if not (
            self._inspector_open
            and self._inspector_target == "pill"
            and self._pill_tab == "font"
            and self._subview is None
            and not self._gallery_open
        ):
            self._wait_hover_hold_until = 0.0
            return False
        t = time.monotonic() if now_t is None else now_t
        hov = str(self._hover_ctrl or "")
        hov_wait = hov.startswith(("pill_wait_style:", "pill_wait_morph:", "toggle:show_embers"))
        hov_text = (
            hov.startswith(("pick_font:", "reset_font:", "pill_romanize:"))
            or ("slider:" in hov and any(f"'{k}'" in hov for k in ("font_size", "glow_intensity", "word_swell")))
        )
        drag_wait = self._drag_seg_kind in ("pill_wait_style", "pill_wait_morph")
        if drag_wait or hov_wait:
            self._wait_hover_hold_until = t + 0.26
            return True
        if hov_text:
            self._wait_hover_hold_until = 0.0
            return False
        return t < self._wait_hover_hold_until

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
        eq_h = float(APP_SETTINGS.get(self._eq_key("eq_height"), EQ_HEIGHT))
        w_pct = float(APP_SETTINGS.get(self._eq_key("eq_width_pct"), 1.0))
        pos_f = float(APP_SETTINGS.get(self._eq_key("eq_x"), 0.5))
        margin = float(APP_SETTINGS.get(self._eq_key("eq_margin"), 0))
        x, y, rw, rh, *_ = compute_eq_geometry(self.mon_w, self.mon_h, edge, eq_h, w_pct, pos_f, margin)
        return (float(x), float(y), float(rw), float(rh))

    def _editable_boxes(self) -> list[tuple[str, tuple[float, float, float, float]]]:
        return [("eq", self._eq_rect())] if self._is_sec else [("pill", self._pill_rect()), ("eq", self._eq_rect())]

    def _open_inspector_for(self, target: str, rect: tuple[float, float, float, float], click_xy: tuple[float, float] | None = None) -> None:
        if self._inspector_target != target:
            self._gallery_open = False
        self._inspector_target = target
        ph = self._target_panel_height()
        rx, ry, rw, rh = rect
        cx, cy = click_xy if click_xy is not None else (rx + rw * 0.5, ry + rh * 0.5)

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
        if key in ("font_size", "glow_intensity", "word_swell"):
            self._wait_hover_hold_until = 0.0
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
        if self._subview is None and self._gallery_open:
            self._gallery_scroll = max(0.0, self._gallery_scroll + delta * 38.0)
            self.queue_draw()
            return True
        if self._subview is None and self._inspector_target == "themes":
            max_sc = max(0, len(self._themes_cache) - 6)
            self._themes_scroll = int(clamp(self._themes_scroll + delta, 0, max_sc))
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
            self._do_redo() if shift else self._do_undo()
            self.queue_draw()
            return True
        if ctrl and event.keyval in (Gdk.KEY_y, Gdk.KEY_Y):
            self._do_redo()
            self.queue_draw()
            return True
        if event.keyval == Gdk.KEY_Escape:
            if self._subview is not None:
                self._subview = None
            elif self._gallery_open:
                self._gallery_open = False
            elif self._inspector_open:
                self._inspector_open = False
            else:
                self._close()
            self.queue_draw()
            return True
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._close()
            return True
        if event.keyval in (Gdk.KEY_g, Gdk.KEY_G):
            self._show_grid = not self._show_grid
            self.queue_draw()
            return True
        return False

    def _handle_toolbar_click(self, kind: str, payload) -> None:
        if kind == "monitor":
            save_settings(APP_SETTINGS, immediate=True)
            self.parent.switch_layout_editor_monitor(int(payload))
        elif kind == "themes":
            if self._inspector_open and self._inspector_target == "themes":
                self._inspector_open = False
            else:
                self._themes_cache = list_themes()
                self._themes_scroll = 0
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

    def _handle_inspector_click(self, kind: str, payload, ex: float) -> None:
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
            self._wait_hover_hold_until = 0.0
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
            self._gallery_scroll = 0.0
        elif kind == "back_gallery":
            self._gallery_open = False
            self._gallery_scroll = 0.0
        elif kind in ("pill_tab", "pill_romanize", "pill_wait_style", "pill_wait_morph", "border_mode", "eq_color_mode", "eq_edge"):
            if kind != "pill_tab":
                self._record_undo()
            self._drag_seg_kind = kind
            self._apply_seg_drag(kind, ex)
        elif kind == "pick_font":
            self._open_font_picker()
        elif kind == "reset_font":
            self._record_undo()
            APP_SETTINGS["font_family"] = ""
            APP_SETTINGS["font_size"] = 0
            save_settings(APP_SETTINGS, immediate=True)
            self._wait_hover_hold_until = 0.0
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
                self._themes_scroll = min(self._themes_scroll, max(0, len(self._themes_cache) - 6))
        elif kind == "reset_target":
            self._record_undo()
            self._reset_target(str(payload))
        elif kind == "pill_style":
            self._record_undo()
            APP_SETTINGS["pill_style"] = payload
            if payload != "custom" and payload in PILL_STYLE_PRESETS:
                APP_SETTINGS["pill_opacity"], APP_SETTINGS["pill_radius"], APP_SETTINGS["glow_intensity"] = PILL_STYLE_PRESETS[payload]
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
            if payload == "show_embers" and APP_SETTINGS[payload]:
                self._wait_hover_hold_until = time.monotonic() + 1.2
            save_settings(APP_SETTINGS, immediate=True)
            self._style_flash = 0.65
            self._style_flash_target = self._inspector_target or "pill"

    def on_press(self, _widget, event) -> bool:
        if self._closing:
            return True
        if event.type != Gdk.EventType.BUTTON_PRESS:
            return False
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
                self._handle_toolbar_click(kind, payload)
                self.queue_draw()
                return True

        if self._inspector_open and self._panel_anim > 0.35:
            for kind, (bx, by, bw, bh), payload in self._ui_hitboxes:
                if bx <= ex <= bx + bw and by <= ey <= by + bh:
                    self._handle_inspector_click(kind, payload, ex)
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
                self._drag_recorded = False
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
        dirty = self._drag_target is not None or self._drag_slider is not None or self._drag_seg_kind is not None
        if self._drag_slider is not None:
            self._drag_slider = None
            save_settings(APP_SETTINGS, immediate=True)
        if self._drag_seg_kind is not None:
            if self._drag_seg_kind != "pill_tab":
                save_settings(APP_SETTINGS, immediate=True)
            self._clear_seg_drag()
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
        if not (event.state & Gdk.ModifierType.BUTTON1_MASK):
            if self._drag_seg_kind is not None or self._drag_slider is not None:
                self._drag_slider = None
                self._clear_seg_drag()
                self.queue_draw()
        if self._drag_slider is not None:
            self._apply_slider_x(self._drag_slider, ex)
            return True
        if self._drag_seg_kind is not None:
            self._apply_seg_drag(self._drag_seg_kind, ex)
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

        if not self._drag_recorded and (abs(dx) >= 2.0 or abs(dy) >= 2.0):
            self._record_undo()
            self._drag_recorded = True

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
            self._drag_eq(ex, ey, dx, dy, o)

        self.queue_draw()
        return True

    def _drag_eq(self, ex: float, ey: float, dx: float, dy: float, o: dict[str, object]) -> None:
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

    def _draw_badge(self, cr, text: str, cx: float, cy: float, accent, alpha: float) -> None:
        layout = PangoCairo.create_layout(cr)
        PangoCairo.context_set_font_options(layout.get_context(), self._font_opts)
        layout.set_font_description(self._font_sm)
        layout.set_text(text, -1)
        _ink, lr = layout.get_pixel_extents()
        bw, bh = lr.width + 18.0, lr.height + 10.0
        bx = clamp(cx - bw * 0.5, 10.0, self.mon_w - bw - 10.0)
        by = clamp(cy - bh * 0.5, 10.0, self.mon_h - bh - 10.0)
        rounded_rect(cr, bx, by, bw, bh, 8.0)
        cr.set_source_rgba(0.05, 0.06, 0.09, 0.86 * alpha)
        cr.fill_preserve()
        cr.set_source_rgba(accent[0], accent[1], accent[2], 0.55 * alpha)
        cr.set_line_width(1.0)
        cr.stroke()
        cr.set_source_rgba(0.95, 0.96, 1.0, 0.95 * alpha)
        cr.move_to(bx + 9.0, by + 5.0)
        PangoCairo.show_layout(cr, layout)

    def _demo_word_spans(self, txt: str) -> list[WordSpan]:
        if self._demo_words_cache[0] == txt:
            return self._demo_words_cache[1]
        matches = list(re.finditer(r"\S+", txt))
        n = max(1, len(matches))
        spans = [
            WordSpan(start=i / n, end=(i + 1) / n, text=m.group(0), char_start=m.start(), char_end=m.end())
            for i, m in enumerate(matches)
        ]
        self._demo_words_cache = (txt, spans)
        return spans

    def _draw_box(self, cr, rect: tuple[float, float, float, float], target: str, accent, oa: float) -> None:
        rx, ry, rw, rh = rect
        active = (self._drag_target == target) or (self._hover_target == target) or (self._inspector_open and self._inspector_target == target)
        ar, ag, ab = accent
        flash = self._style_flash if self._style_flash_target == target else 0.0
        edge = self._eq_edge()
        now_t = time.monotonic()

        if target == "eq":
            rounded_rect(cr, rx, ry, rw, rh, 10.0)
            cr.set_source_rgba(ar, ag, ab, (0.09 if active else 0.04) * oa)
            cr.fill_preserve()
            cr.save()
            cr.clip()
            cr.translate(rx, ry)
            sample = self.parent.smooth if any(v > 0.02 for v in self.parent.smooth) else [
                0.16 + 0.34 * abs(math.sin(i * 0.23 - now_t * 2.4)) for i in range(len(self.parent.smooth) or 72)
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
            p_st = str(APP_SETTINGS.get("pill_style", "glass"))
            stops = getattr(self.parent, "cur_stops", [accent, accent, accent])
            lb = self.parent.lyrics_bar
            hov = str(self._hover_ctrl or "")
            wk = ease_in_out_cubic(clamp(self._preview_wait_anim, 0.0, 1.0))
            if self._preview_wait_anim <= 0.003 and self._want_wait_preview():
                # Fallback if rendered synchronously in tests without step_animation
                wk = 1.0

            bw_add = bh_add = r_morph = breath_wave = wait_tilt = 0.0
            saved_p = lb.display_progress
            saved_pl = lb.is_playing
            saved_lt = lb._line_times
            saved_e = lb.energy
            saved_mb = list(lb.mini_bars)
            saved_widx = lb._wait_cycle_idx
            saved_ws = APP_SETTINGS.get("pill_wait_style")
            saved_wm = APP_SETTINGS.get("pill_wait_morph")
            try:
                if wk > 0.005:
                    if hov.startswith("pill_wait_style:"):
                        APP_SETTINGS["pill_wait_style"] = hov.split(":", 1)[1]
                    elif hov.startswith("pill_wait_morph:"):
                        APP_SETTINGS["pill_wait_morph"] = hov.split(":", 1)[1]

                has_live_audio = self.parent.spotify.playing and any(v > 0.02 for v in self.parent.smooth)
                if not has_live_audio:
                    lb.mini_bars = [0.22 + 0.24 * (0.5 + 0.5 * math.sin(now_t * (2.6 + bi * 0.45) - bi * 0.9)) for bi in range(5)]
                    lb.energy = 0.24 + 0.16 * (0.5 + 0.5 * math.sin(now_t * 2.2))

                px_d, py_d, pw_d, ph_d, pr_d = rx, ry, rw, rh, box_r
                if wk > 0.003:
                    loop_idx, frac_p = divmod(now_t * 0.22, 1.0)
                    lb.display_progress = frac_p
                    lb.is_playing = True
                    lb._line_times = []
                    is_auto_cycle = (
                        APP_SETTINGS.get("pill_wait_style", "auto") == "auto"
                        or APP_SETTINGS.get("pill_wait_morph", "auto") == "auto"
                    )
                    if is_auto_cycle:
                        lb._wait_cycle_idx = int(loop_idx)
                        wait_env = min(1.0, min(frac_p, 1.0 - frac_p) / 0.08)
                    else:
                        wait_env = 1.0
                    bw_add, bh_add, r_morph, breath_wave, wait_tilt = lb.waiting_shape_deltas(now_t, wait_env)
                    wait_tilt *= wk
                    tgt_w = (128.0 + bw_add) * sc
                    tgt_h = (36.0 + bh_add) * sc
                    tgt_r = (p_rad_cfg + r_morph) * sc
                    pw_d = rw + (tgt_w - rw) * wk
                    ph_d = rh + (tgt_h - rh) * wk
                    pcx = rx + rw * 0.5
                    pcy = ry + rh * 0.5
                    px_d = pcx - pw_d * 0.5
                    py_d = pcy - ph_d * 0.5
                    pr_d = max(10.0, min(ph_d * 0.5, box_r + (tgt_r - box_r) * wk))

                cr.save()
                if abs(wait_tilt) > 0.0005:
                    cr.translate(px_d + pw_d * 0.5, py_d + ph_d * 0.5)
                    cr.rotate(wait_tilt)
                    cr.translate(-(px_d + pw_d * 0.5), -(py_d + ph_d * 0.5))
                draw_pill_surface(
                    cr, px_d, py_d, pw_d, ph_d, pr_d, p_st, p_op_cfg, stops, accent, oa,
                    energy=max(lb.energy, (0.04 + 0.14 * breath_wave) * wk),
                    blur_surf=lb.blur_surf,
                    blur_win_xy=(0.0, 0.0),
                    mon_size=(self.mon_w, self.mon_h),
                )

                text_a = max(0.0, 1.0 - wk * 2.15)
                wait_a = max(0.0, (wk - 0.36) / 0.64)
                cr.save()
                rounded_rect(cr, px_d + 8.0, py_d + 2.0, max(12.0, pw_d - 16.0), max(12.0, ph_d - 4.0), max(8.0, pr_d - 2.0))
                cr.clip()

                if wait_a > 0.01:
                    lb.draw_embers(cr, px_d + pw_d * 0.5, py_d + ph_d * 0.5, oa * wait_a, dot_spread=max(14.5, min(21.5, 18.0 + bw_add * 0.22)))

                if text_a > 0.01:
                    txt_sc = 0.94 + 0.06 * (1.0 - wk)
                    if abs(txt_sc - 1.0) > 0.002:
                        tcx, tcy = px_d + pw_d * 0.5, py_d + ph_d * 0.5
                        cr.translate(tcx, tcy)
                        cr.scale(txt_sc, txt_sc)
                        cr.translate(-tcx, -tcy)
                    has_wave = bool(APP_SETTINGS.get("show_mini_wave", True))
                    if has_wave:
                        wx0 = px_d + 14.0 * sc
                        for bi, lv in enumerate(lb.mini_bars):
                            bh = max(3.0, min(16.0, 3.0 + lv * 16.0)) * sc
                            rounded_rect(cr, wx0 + bi * 4.2 * sc, py_d + (ph_d - bh) * 0.5, 2.4 * sc, bh, 1.2 * sc)
                            cr.set_source_rgba(ar, ag, ab, 0.90 * oa * text_a)
                            cr.fill()
                    preview_txt = lb.cur_line or tr("sample_line")
                    if str(APP_SETTINGS.get("pill_romanize", "off")) == "replace":
                        preview_txt = romanize_text(preview_txt) or preview_txt
                    p_fg, use_dark_ink, custom_fg_arg = pill_ink_colors(p_st, 0.0)
                    p_fam = str(APP_SETTINGS.get("font_family") or "").strip() or "Adwaita Sans"
                    p_fsz = int(APP_SETTINGS.get("font_size") or 0) or 10
                    q_sz = round(max(8.5, min(22.0, p_fsz * 0.92 * sc)) * 2.0) / 2.0
                    preview_font = Pango.FontDescription(f"{p_fam} SemiBold {q_sz:g}")
                    demo_p = (now_t * 0.26) % 1.0
                    demo_spans = self._demo_word_spans(preview_txt)
                    lb.renderer.draw_karaoke_line(
                        cr, preview_txt, px_d + pw_d * 0.5 + (8.0 * sc if has_wave else 0.0), py_d + ph_d * 0.5,
                        max(80.0, pw_d - (56.0 if has_wave else 44.0) * sc), 0.96 * oa * text_a,
                        demo_p, demo_spans, demo_p, accent, preview_font,
                        allow_lift=True, line_only=False, dark_text=use_dark_ink, fg_rgb=custom_fg_arg,
                    )

                cr.restore()
                cr.restore()
            finally:
                lb.display_progress = saved_p
                lb.is_playing = saved_pl
                lb._line_times = saved_lt
                lb.energy = saved_e
                lb.mini_bars = saved_mb
                lb._wait_cycle_idx = saved_widx
                if saved_ws is not None:
                    APP_SETTINGS["pill_wait_style"] = saved_ws
                else:
                    APP_SETTINGS.pop("pill_wait_style", None)
                if saved_wm is not None:
                    APP_SETTINGS["pill_wait_morph"] = saved_wm
                else:
                    APP_SETTINGS.pop("pill_wait_morph", None)

        if flash > 0.01:
            rounded_rect(cr, rx, ry, rw, rh, box_r)
            cr.set_source_rgba(ar, ag, ab, 0.44 * flash * oa)
            cr.set_line_width(4.0 + 14.0 * (1.0 - flash))
            cr.stroke()

        if active or target == "eq":
            rounded_rect(cr, rx, ry, rw, rh, box_r)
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
                    rounded_rect(cr, hx, hy, hw, hh, 3.5)
                    cr.set_source_rgba(*handle_col)
                    cr.fill()
                edge_lbl = eq_edge_label(edge).lower()
                pct = int(round(clamp(float(APP_SETTINGS.get(self._eq_key("eq_width_pct"), 1.0)), 0.2, 1.0) * 100))
                self._draw_badge(cr, f"EQ · {int(round(rw))}×{int(round(rh))} ({pct}%) · {edge_lbl}", bx, by, accent, oa)
            else:
                for hx, hy, hw, hh in ((rx - 3.5, ry + rh * 0.5 - 12.0, 7.0, 24.0), (rx + rw - 3.5, ry + rh * 0.5 - 12.0, 7.0, 24.0)):
                    rounded_rect(cr, hx, hy, hw, hh, 3.5)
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

    def _draw_toolbar(self, cr, accent, oa: float) -> None:
        self._toolbar_hitboxes = []
        gap = 6.0
        pad = 8.0
        btns: list[tuple[str, str, float, object, bool, bool, bool, str | None]] = []
        if self.n_monitors > 1:
            for mi in range(self.n_monitors):
                btns.append(("monitor", tr("mon_short", n=mi + 1), 62.0, mi, self.monitor_idx == mi, False, True, None))
        btns.append(("themes", tr("themes"), 70.0, "themes", self._inspector_open and self._inspector_target == "themes", False, True, None))
        btns.append(("undo", "", 32.0, "undo", False, False, self._history.can_undo(), "undo"))
        btns.append(("redo", "", 32.0, "redo", False, False, self._history.can_redo(), "redo"))
        btns.append(("compare", tr("before_after_on") if self._compare_before else tr("before_after_off"), 94.0, "compare", self._compare_before, False, True, None))
        btns.append(("grid", tr("grid"), 60.0, "grid", self._show_grid, False, True, None))
        btns.append(("done", tr("btn_done"), 72.0, "done", False, True, True, None))

        bar_w = sum(w for _, _, w, *_ in btns) + gap * (len(btns) - 1) + pad * 2
        bar_h = 40.0
        bx = (self.mon_w - bar_w) * 0.5
        by = 14.0

        draw_glass_panel(
            cr, bx, by, bar_w, bar_h, 13.0, accent, oa,
            blur_surf=self.parent.lyrics_bar.blur_surf,
            mon_size=(self.mon_w, self.mon_h),
        )

        cx = bx + pad
        for kind, lbl, bw, payload, active, is_acc, enabled, icon_k in btns:
            self.inspector._draw_chip(
                cr, cx, by + 6.0, bw, 28.0, lbl, active, kind, payload, accent, oa,
                is_accent=is_acc, store=self._toolbar_hitboxes, enabled=enabled, icon_kind=icon_k,
            )
            cx += bw + gap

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
        self.inspector.draw(cr, accent, oa)
        return False
