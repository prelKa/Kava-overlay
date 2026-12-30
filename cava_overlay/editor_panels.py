from __future__ import annotations

import math
import time

import cairo
from gi.repository import Pango

from .config import APP_SETTINGS, DEFAULT_SETTINGS, EQ_HEIGHT, clamp
from .equalizer import draw_equalizer_bars
from .i18n import tr
from .themes import EQ_EDGE_KEYS, EQ_STYLE_KEYS, PILL_STYLE_KEYS, PILL_STYLE_PRESETS
from .ui_cairo import (
    draw_glass_panel,
    draw_liquid_segmented_control,
    draw_pango_text,
    draw_pill_surface,
    draw_ui_chip,
    draw_ui_icon,
    draw_ui_slider,
    pill_ink_colors,
    rounded_rect,
)


def pill_style_label(key: str) -> str:
    return tr(f"ps_{key}") if key in (*PILL_STYLE_KEYS, "paper", "kraft", "frost", "crt") else tr("ps_glass")


def eq_style_label(key: str) -> str:
    return tr(f"eq_{key}") if key in EQ_STYLE_KEYS else tr("eq_wave")


def eq_edge_label(key: str) -> str:
    return tr(f"edge_{key}") if key in EQ_EDGE_KEYS else tr("edge_bottom")


class EditorInspector:
    """Renders the floating inspector panel, style gallery, themes manager, and subviews."""

    def __init__(self, editor) -> None:
        self.ed = editor

    def _draw_text(self, cr, text: str, x: float, cy: float, alpha: float, font=None, color=(0.96, 0.97, 1.0), align: str = "center", max_w: float | None = None) -> None:
        draw_pango_text(cr, text, x, cy, font or self.ed._font, self.ed._font_opts, alpha, color=color, align=align, max_w=max_w)

    def _draw_chip(self, cr, x: float, y: float, w: float, h: float, label: str, active: bool, kind: str, payload, accent, alpha: float, is_accent: bool = False, store: list | None = None, font=None, enabled: bool = True, icon_kind: str | None = None) -> None:
        ed = self.ed
        hov_key = f"tb:{kind}:{payload}" if store is ed._toolbar_hitboxes else f"{kind}:{payload}"
        hov_a = ed._anim_val(f"hov_{hov_key}", 1.0 if ed._hover_ctrl == hov_key else 0.0)
        act_a = ed._anim_val(f"act_{hov_key}", 1.0 if active else 0.0)
        draw_ui_chip(
            cr, x, y, w, h, label, active, hov_a, act_a, accent, alpha,
            font or ed._font_sm, ed._font_opts, is_accent=is_accent, enabled=enabled, icon_kind=icon_kind,
        )
        if enabled:
            (ed._ui_hitboxes if store is None else store).append((kind, (x, y, w, h), payload))

    def _draw_selector(self, cr, x0: float, y: float, inner_w: float, items, active_val: str, anim_key: str, kind: str, accent, alpha: float) -> None:
        del anim_key
        ed = self.ed
        idx = next((i for i, (k, _) in enumerate(items) if k == active_val), 0)
        pos, vel, press_t = ed.get_seg_anim(kind, float(idx))

        def _draw_lbl(lx: float, ly: float, mw: float, ta: float, lbl: str, sc: float) -> None:
            if abs(sc - 1.0) > 0.002:
                cr.save()
                cr.translate(lx, ly)
                cr.scale(sc, sc)
                cr.translate(-lx, -ly)
            self._draw_text(cr, lbl, lx, ly, ta, ed._font_sm, max_w=mw)
            if abs(sc - 1.0) > 0.002:
                cr.restore()

        draw_liquid_segmented_control(
            cr,
            x0,
            y,
            inner_w,
            items,
            active_val,
            pos,
            vel,
            press_t,
            accent,
            6.0,
            alpha,
            _draw_lbl,
            hover_check=lambda k: ed._hover_ctrl == f"{kind}:{k}",
            hitbox_out=ed._ui_hitboxes,
            hit_kind=kind,
            height=26.0,
            radius=10.0,
        )

    def _draw_slider(self, cr, x0: float, y: float, inner_w: float, key: str, label: str, lo: float, hi: float, step: float, is_int: bool, fmt, accent, alpha: float) -> None:
        ed = self.ed
        fallback = DEFAULT_SETTINGS.get(key, DEFAULT_SETTINGS.get(key.removeprefix("sec_"), lo))
        val = float(APP_SETTINGS.get(key, fallback))
        frac = ed._anim_val(f"sl_{key}", clamp((val - lo) / max(1e-6, hi - lo), 0.0, 1.0))
        bar_w = 176.0
        val_w = 60.0
        bar_x = x0 + inner_w - bar_w - val_w
        spec = (bar_x, bar_w, lo, hi, step, is_int, key)
        is_hov = (ed._hover_ctrl == f"slider:{spec}") or (ed._drag_slider is not None and ed._drag_slider[6] == key)
        hov_a = ed._anim_val(f"hov_sl_{key}", 1.0 if is_hov else 0.0)
        draw_ui_slider(
            cr, x0, y, inner_w, bar_w, val_w, key, label, val, frac, fmt, hov_a, accent, alpha, ed._font_sm, ed._font_opts
        )
        ed._ui_hitboxes.append(("slider", (bar_x - 8.0, y, bar_w + 16.0, 22.0), spec))

    def _draw_mini_eq_preview(self, cr, x: float, y: float, w: float, h: float, style: str, accent, alpha: float) -> None:
        ed = self.ed
        t = time.monotonic()
        sample = [0.22 + 0.56 * abs(math.sin(i * 0.34 + t * 2.1)) for i in range(24)]
        cr.save()
        rounded_rect(cr, x, y, w, h, 7.0)
        cr.set_source_rgba(0.03, 0.04, 0.07, 0.72 * alpha)
        cr.fill_preserve()
        cr.clip()
        cr.translate(x + 4.0, y + 4.0)
        draw_equalizer_bars(
            cr, int(w - 8.0), int(h - 8.0), sample, ed.parent.color_at,
            from_top=False, vis=0.95 * alpha, edge="bottom", eq_height_override=h - 4.0, style_override=style,
        )
        cr.restore()

    def _draw_style_button(self, cr, x0: float, y: float, inner_w: float, target: str, accent, alpha: float) -> None:
        ed = self.ed
        ar, ag, ab = accent
        hov_a = ed._anim_val("hov_open_gallery", 1.0 if ed._hover_ctrl == "open_gallery:open" else 0.0)
        rounded_rect(cr, x0, y, inner_w, 40.0, 10.0)
        cr.set_source_rgba(1.0 + (ar - 1.0) * 0.25, 1.0 + (ag - 1.0) * 0.25, 1.0 + (ab - 1.0) * 0.25, (0.07 + 0.07 * hov_a) * alpha)
        cr.fill_preserve()
        cr.set_source_rgba(ar, ag, ab, (0.30 + 0.32 * hov_a) * alpha)
        cr.set_line_width(1.0)
        cr.stroke()

        if target == "pill":
            cur = str(APP_SETTINGS.get("pill_style", "glass"))
            label = pill_style_label(cur)
            stops = getattr(ed.parent, "cur_stops", [accent, accent, accent])
            draw_pill_surface(
                cr, x0 + 10.0, y + 9.0, 54.0, 22.0, 7.0, cur, 0.85, stops, accent, alpha, mini=True, animate_neon=False
            )
        else:
            cur = ed._eq_style()
            label = eq_style_label(cur)
            self._draw_mini_eq_preview(cr, x0 + 10.0, y + 7.0, 54.0, 26.0, cur, accent, alpha)

        self._draw_text(cr, tr("style_row", label=label), x0 + 76.0, y + 20.0, 0.94 * alpha, ed._font_sm, align="left")
        self._draw_text(cr, tr("pick"), x0 + inner_w - 12.0, y + 20.0, (0.64 + 0.30 * hov_a) * alpha, ed._font_sm, color=accent, align="right")
        ed._ui_hitboxes.append(("open_gallery", (x0, y, inner_w, 40.0), "open"))

    def draw(self, cr, accent, oa: float) -> None:
        ed = self.ed
        ed._ui_hitboxes = []
        target = ed._inspector_target
        if target is None:
            return
        pa = min(1.0, max(0.0, ed._panel_anim))
        # Use same cubic curve as LayoutEditor
        pa = (4.0 * pa * pa * pa if pa < 0.5 else 1.0 - pow(-2.0 * pa + 2.0, 3) / 2.0) * oa
        if pa <= 0.02:
            return
        px, py, pw, ph = ed._current_panel_rect()
        ed._panel_rect = (px, py, pw, ph)
        ar, ag, ab = accent
        gap = 6.0

        cr.save()
        sc = 0.94 + 0.06 * pa
        pcx, pcy = px + pw * 0.5, py + ph * 0.5
        cr.translate(pcx, pcy)
        cr.scale(sc, sc)
        cr.translate(-pcx, -pcy)

        draw_glass_panel(
            cr, px, py, pw, ph, 16.0, accent, pa,
            blur_surf=ed.parent.lyrics_bar.blur_surf,
            mon_size=(ed.mon_w, ed.mon_h),
        )

        x0 = px + 16.0
        inner_w = pw - 32.0
        y = py + 14.0

        if ed._subview in ("fonts", "import", "name_input"):
            self._draw_chip(cr, x0, y, 78.0, 28.0, tr("back"), False, "subview_back", "back", accent, pa)
            stitle = tr("choose_font") if ed._subview == "fonts" else (tr("import_theme") if ed._subview == "import" else (tr("theme_rename") if ed._input_mode == "rename" else tr("theme_name_prompt")))
            self._draw_text(cr, stitle, x0 + 88.0, y + 14.0, 0.92 * pa, ed._font_sm, align="left")
        elif target == "themes":
            title = tr("themes")
            if ed._theme_status and time.monotonic() < ed._theme_status_until:
                title = f"{title} · {ed._theme_status}"
            self._draw_text(cr, title, x0, y + 14.0, 0.95 * pa, ed._font, align="left")
        elif ed._gallery_open:
            self._draw_chip(cr, x0, y, 78.0, 28.0, tr("back"), False, "back_gallery", "back", accent, pa)
            title = tr("pill_style_title") if target == "pill" else tr("eq_style_title")
            self._draw_text(cr, title, x0 + 88.0, y + 14.0, 0.92 * pa, ed._font_sm, align="left")
        else:
            mon_suffix = f" · {tr('mon_short', n=ed.monitor_idx + 1)}" if (target == "eq" and ed.n_monitors > 1) else ""
            title = tr("pill") if target == "pill" else f"{tr('eq')}{mon_suffix}"
            self._draw_text(cr, title, x0, y + 14.0, 0.95 * pa, ed._font, align="left")
            self._draw_chip(cr, x0 + inner_w - 94.0, y, 58.0, 28.0, tr("btn_reset"), False, "reset_target", target, accent, pa)
        self._draw_chip(cr, x0 + inner_w - 30.0, y, 30.0, 28.0, "", False, "close_panel", "close", accent, pa, icon_kind="close")
        y += 40.0

        cr.save()
        rounded_rect(cr, px + 8.0, y - 4.0, pw - 16.0, max(1.0, ph - (y - py) - 6.0), 10.0)
        cr.clip()

        if ed._subview == "fonts":
            self._draw_fonts_subview(cr, x0, y, inner_w, accent, pa)
            cr.restore()
            cr.restore()
            return
        if ed._subview == "import":
            self._draw_import_subview(cr, x0, y, inner_w, accent, pa)
            cr.restore()
            cr.restore()
            return
        if ed._subview == "name_input":
            self._draw_name_input_subview(cr, x0, y, inner_w, gap, accent, pa)
            cr.restore()
            cr.restore()
            return
        if target == "themes":
            self._draw_themes_panel(cr, x0, y, inner_w, gap, accent, pa)
            cr.restore()
            cr.restore()
            return

        gal_a = ed._gallery_anim * pa
        set_a = (1.0 - ed._gallery_anim) * pa

        if set_a > 0.02:
            bx0 = x0 - ed._gallery_anim * 22.0
            if target == "pill":
                self._draw_pill_settings(cr, bx0, y, inner_w, gap, accent, set_a)
            else:
                self._draw_eq_settings(cr, bx0, y, inner_w, accent, set_a)

        if gal_a > 0.02:
            bx0 = x0 + (1.0 - ed._gallery_anim) * 22.0
            self._draw_gallery(cr, bx0, y, inner_w, target, accent, gal_a)

        cr.restore()
        cr.restore()

    def _draw_fonts_subview(self, cr, x0: float, y: float, inner_w: float, accent, pa: float) -> None:
        ed = self.ed
        ar, ag, ab = accent
        rounded_rect(cr, x0, y, inner_w, 26.0, 8.0)
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.08 * pa)
        cr.fill_preserve()
        cr.set_source_rgba(ar, ag, ab, 0.55 * pa)
        cr.set_line_width(1.0)
        cr.stroke()
        cur_q = ed._font_search
        cursor = "|" if int(time.monotonic() * 2.0) % 2 == 0 else ""
        search_lbl = f"{cur_q}{cursor}" if cur_q else f"{tr('font_label')}..."
        self._draw_text(cr, search_lbl, x0 + 10.0, y + 13.0, (0.95 if cur_q else 0.48) * pa, ed._font_sm, align="left")
        by = y + 34.0
        fams = ed._filtered_fonts()
        cur_fam = str(APP_SETTINGS.get("font_family") or "").strip()
        for fam in fams[ed._font_scroll : ed._font_scroll + 8]:
            f_desc = Pango.FontDescription(f"{fam} 10")
            self._draw_chip(cr, x0, by, inner_w, 24.0, fam, fam == cur_fam, "font_pick_item", fam, accent, pa, font=f_desc)
            by += 28.0

    def _draw_import_subview(self, cr, x0: float, y: float, inner_w: float, accent, pa: float) -> None:
        ed = self.ed
        by = y
        if not ed._import_files:
            self._draw_text(cr, tr("no_themes"), x0 + inner_w * 0.5, by + 16.0, 0.62 * pa, ed._font_sm)
        else:
            for fn, full in ed._import_files[ed._import_scroll : ed._import_scroll + 8]:
                self._draw_chip(cr, x0, by, inner_w, 28.0, fn, False, "import_pick_item", full, accent, pa)
                by += 32.0

    def _draw_name_input_subview(self, cr, x0: float, y: float, inner_w: float, gap: float, accent, pa: float) -> None:
        ed = self.ed
        ar, ag, ab = accent
        rounded_rect(cr, x0, y + 4.0, inner_w, 30.0, 8.0)
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.09 * pa)
        cr.fill_preserve()
        cr.set_source_rgba(ar, ag, ab, 0.72 * pa)
        cr.set_line_width(1.2)
        cr.stroke()
        cursor = "|" if int(time.monotonic() * 2.0) % 2 == 0 else ""
        self._draw_text(cr, f"{ed._input_text}{cursor}", x0 + 10.0, y + 19.0, 0.96 * pa, ed._font, align="left")
        hw = (inner_w - gap) * 0.5
        self._draw_chip(cr, x0, y + 46.0, hw, 28.0, tr("back"), False, "input_cancel", "cancel", accent, pa)
        self._draw_chip(cr, x0 + hw + gap, y + 46.0, hw, 28.0, tr("btn_done"), False, "input_ok", "ok", accent, pa, is_accent=True)

    def _draw_themes_panel(self, cr, x0: float, y: float, inner_w: float, gap: float, accent, pa: float) -> None:
        ed = self.ed
        self._draw_chip(cr, x0, y, inner_w, 28.0, tr("save_theme"), False, "theme_save_new", "save", accent, pa, is_accent=True)
        by = y + 36.0
        themes = ed._themes_cache
        if not themes:
            self._draw_text(cr, tr("no_themes"), x0 + inner_w * 0.5, by + 16.0, 0.62 * pa, ed._font_sm)
            by += 36.0
        else:
            start = max(0, min(max(0, len(themes) - 6), ed._themes_scroll))
            for off, t in enumerate(themes[start : start + 6]):
                ti = start + off
                row_w = inner_w - 4 * 26.0 - 4.0
                self._draw_chip(cr, x0, by, row_w, 28.0, t["name"], False, "theme_apply", ti, accent, pa)
                rx_btn = x0 + row_w + 4.0
                for bkind, bicon in (("theme_update", "update"), ("theme_rename", "rename"), ("theme_export", "export"), ("theme_delete", "close")):
                    self._draw_chip(cr, rx_btn, by, 24.0, 28.0, "", False, bkind, ti, accent, pa, icon_kind=bicon)
                    rx_btn += 26.0
                by += 34.0
        by += 6.0
        hw = (inner_w - gap) * 0.5
        self._draw_chip(cr, x0, by, hw, 28.0, tr("import_theme"), False, "theme_import", "import", accent, pa)
        self._draw_chip(cr, x0 + hw + gap, by, hw, 28.0, tr("export_theme"), False, "theme_export", "current", accent, pa)

    def _draw_pill_settings(self, cr, bx0: float, y: float, inner_w: float, gap: float, accent, set_a: float) -> None:
        ed = self.ed
        by = y
        self._draw_selector(
            cr,
            bx0,
            by,
            inner_w,
            (("look", tr("tab_look")), ("font", tr("tab_font")), ("sync", tr("tab_sync"))),
            ed._pill_tab,
            "pill_tab_pos",
            "pill_tab",
            accent,
            set_a,
        )
        by += 34.0
        if ed._pill_tab == "sync":
            ms_u = tr("ms_unit")
            for spec in (
                ("sync_offset_ms", tr("sync_offset"), -1500, 1500, 10, True, lambda v: f"{int(round(v)):+d} {ms_u}"),
                ("progress_smooth", tr("smoothness"), 0.05, 0.35, 0.01, False, lambda v: f"{v:.2f}"),
            ):
                self._draw_slider(cr, bx0, by, inner_w, *spec, accent, set_a)
                by += 27.0
            by += 8.0
            tw = (inner_w - gap * 2.0) / 3.0
            self._draw_chip(cr, bx0, by, tw, 28.0, tr("auto_sync"), bool(APP_SETTINGS.get("auto_sync", True)), "toggle", "auto_sync", accent, set_a)
            self._draw_chip(cr, bx0 + tw + gap, by, tw, 28.0, tr("word_sync"), bool(APP_SETTINGS.get("use_lyricsplus", True)), "toggle", "use_lyricsplus", accent, set_a)
            self._draw_chip(cr, bx0 + (tw + gap) * 2.0, by, tw, 28.0, tr("pseudo_karaoke"), bool(APP_SETTINGS.get("word_fallback_sweep", False)), "toggle", "word_fallback_sweep", accent, set_a)
        elif ed._pill_tab == "font":
            cur_fam = str(APP_SETTINGS.get("font_family") or "").strip() or tr("font_default")
            self._draw_chip(cr, bx0, by, inner_w - 64.0, 28.0, f"{tr('font_label')}: {cur_fam}", False, "pick_font", "font", accent, set_a, is_accent=True)
            self._draw_chip(cr, bx0 + inner_w - 58.0, by, 58.0, 28.0, tr("btn_reset"), False, "reset_font", "font", accent, set_a)
            by += 36.0
            for spec in (
                ("font_size", tr("font_size"), 0, 28, 1, True, lambda v: tr("font_default") if int(round(v)) <= 0 else f"{int(round(v))} pt"),
                ("glow_intensity", tr("glow"), 0.0, 2.0, 0.05, False, lambda v: f"{int(round(v * 100))}%"),
                ("word_swell", tr("word_swell"), 0.0, 0.14, 0.005, False, lambda v: f"+{v * 100:.1f}%"),
            ):
                self._draw_slider(cr, bx0, by, inner_w, *spec, accent, set_a)
                by += 27.0
            by += 8.0
            self._draw_chip(cr, bx0, by, inner_w, 28.0, tr("show_dots"), bool(APP_SETTINGS.get("show_embers", True)), "toggle", "show_embers", accent, set_a)
            by += 36.0
            self._draw_text(cr, tr("wait_style"), bx0, by + 8.0, 0.72 * set_a, ed._font_xs, align="left")
            by += 18.0
            ws_cur = str(APP_SETTINGS.get("pill_wait_style", "auto") or "auto")
            if ws_cur == "pulse":
                ws_cur = "dots"
            if ws_cur not in ("auto", "dots", "wave", "bars", "orb"):
                ws_cur = "auto"
            self._draw_selector(
                cr, bx0, by, inner_w,
                (("auto", tr("wait_auto")), ("dots", tr("wait_dots")), ("wave", tr("wait_wave")), ("bars", tr("wait_bars")), ("orb", tr("wait_orb"))),
                ws_cur, "pill_ws_pos", "pill_wait_style", accent, set_a,
            )
            by += 34.0
            self._draw_text(cr, tr("wait_morph"), bx0, by + 8.0, 0.72 * set_a, ed._font_xs, align="left")
            by += 18.0
            wm_cur = str(APP_SETTINGS.get("pill_wait_morph", "auto") or "auto")
            if wm_cur not in ("auto", "breath", "liquid", "beat", "steady"):
                wm_cur = "auto"
            self._draw_selector(
                cr, bx0, by, inner_w,
                (("auto", tr("wait_auto")), ("breath", tr("morph_breath")), ("liquid", tr("morph_liquid")), ("beat", tr("morph_beat")), ("steady", tr("morph_steady"))),
                wm_cur, "pill_wm_pos", "pill_wait_morph", accent, set_a,
            )
        else:
            self._draw_style_button(cr, bx0, by, inner_w, "pill", accent, set_a)
            by += 50.0
            max_pill_w = int(max(520, ed.mon_w - 40))
            for spec in (
                (ed._pill_key("opacity"), tr("opacity"), 0.35, 1.0, 0.02, False, lambda v: f"{int(round(v * 100))}%"),
                (ed._pill_key("radius"), tr("radius"), 6, 22, 1, True, lambda v: f"{int(round(v))} px"),
                (ed._pill_key("scale"), tr("scale"), 0.70, 1.55, 0.02, False, lambda v: f"{int(round(v * 100))}%"),
                (ed._pill_key("width"), tr("width"), 360, max_pill_w, 10, True, lambda v: f"{int(round(v))} px"),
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
            by += 36.0
            self._draw_text(cr, tr("romanize"), bx0, by + 8.0, 0.72 * set_a, ed._font_xs, align="left")
            by += 18.0
            rom_cur = str(APP_SETTINGS.get("pill_romanize", "off") or "off")
            if rom_cur not in ("off", "sub", "replace"):
                rom_cur = "off"
            self._draw_selector(
                cr, bx0, by, inner_w,
                (("off", tr("rom_off")), ("sub", tr("rom_sub")), ("replace", tr("rom_replace"))),
                rom_cur, "pill_rom_pos", "pill_romanize", accent, set_a,
            )

    def _draw_eq_settings(self, cr, bx0: float, y: float, inner_w: float, accent, set_a: float) -> None:
        ed = self.ed
        by = y
        self._draw_style_button(cr, bx0, by, inner_w, "eq", accent, set_a)
        by += 50.0
        eq_edges = tuple((k, eq_edge_label(k)) for k in EQ_EDGE_KEYS)
        self._draw_selector(cr, bx0, by, inner_w, eq_edges, ed._eq_edge(), f"{ed._eq_prefix}eq_edge_pos", "eq_edge", accent, set_a)
        by += 36.0
        is_vert = ed._eq_edge() in ("left", "right")
        for spec in (
            (ed._eq_key("eq_height"), tr("thickness") if is_vert else tr("height"), 60, 520, 10, True, lambda v: f"{int(round(v))} px"),
            (ed._eq_key("eq_width_pct"), tr("length") if is_vert else tr("width"), 0.20, 1.0, 0.02, False, lambda v: f"{int(round(v * 100))}%"),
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
        show_lbl = tr("show_on_mon", n=ed.monitor_idx + 1) if ed.n_monitors > 1 else tr("show_eq")
        self._draw_chip(cr, bx0, by, inner_w, 28.0, show_lbl, bool(APP_SETTINGS.get(ed._eq_show_key, True)), "toggle", ed._eq_show_key, accent, set_a)

    def _draw_gallery(self, cr, bx0: float, y: float, inner_w: float, target: str, accent, gal_a: float) -> None:
        ed = self.ed
        ar, ag, ab = accent
        if target == "pill":
            items = tuple((k, pill_style_label(k)) for k in PILL_STYLE_KEYS)
        else:
            items = tuple((k, eq_style_label(k)) for k in EQ_STYLE_KEYS)
        cur_val = str(APP_SETTINGS.get("pill_style", "glass")) if target == "pill" else ed._eq_style()
        hit_kind = "pill_style" if target == "pill" else "eq_style"
        cols, cg = 2, 6.0
        cw = (inner_w - cg) / cols
        ch = 54.0
        stops = getattr(ed.parent, "cur_stops", [accent, accent, accent])

        _px, py_p, _pw, ph_p = ed._panel_rect
        vis_h = max(120.0, (py_p + ph_p - 12.0) - y)
        b_rows = (len(items) + 1) // 2
        presets = ed._get_presets(target)
        p_rows = (len(presets) + 1) // 2
        total_h = b_rows * ch + max(0, b_rows - 1) * cg + 10.0 + 24.0 + 30.0 + (p_rows * (ch + cg) if p_rows else 0.0)
        max_sc = max(0.0, total_h - vis_h)
        ed._gallery_scroll = clamp(ed._gallery_scroll, 0.0, max_sc)
        y_off = y - ed._gallery_scroll
        view_bot = y + vis_h

        for idx, (skey, slbl) in enumerate(items):
            is_last_odd = (idx == len(items) - 1) and (len(items) % cols == 1)
            col_i, row_i = idx % cols, idx // cols
            cx = bx0 if is_last_odd else (bx0 + col_i * (cw + cg))
            card_w = inner_w if is_last_odd else cw
            cy = y_off + row_i * (ch + cg)
            if cy + ch < y - 4.0 or cy > view_bot + 4.0:
                continue
            active = cur_val == skey
            hov_a = ed._anim_val(f"hov_gal_{hit_kind}_{skey}", 1.0 if ed._hover_ctrl == f"{hit_kind}:{skey}" else 0.0)
            rounded_rect(cr, cx, cy, card_w, ch, 10.0)
            cr.set_source_rgba(ar if active else 1.0, ag if active else 1.0, ab if active else 1.0, (0.14 if active else (0.05 + 0.06 * hov_a)) * gal_a)
            cr.fill_preserve()
            if active or hov_a > 0.02:
                cr.set_source_rgba(ar if active else 1.0, ag if active else 1.0, ab if active else 1.0, (0.78 if active else 0.24 * hov_a) * gal_a)
                cr.set_line_width(1.6 if active else 1.0)
                cr.stroke()
            else:
                cr.new_path()

            if target == "pill":
                op_p = PILL_STYLE_PRESETS.get(skey, (0.78, 12, 1.0))[0]
                draw_pill_surface(
                    cr, cx + 12.0, cy + 7.0, card_w - 24.0, 22.0, 7.0, skey, op_p, stops, accent, gal_a, mini=True, animate_neon=False
                )
                aa_col, _, _ = pill_ink_colors(skey, 0.0)
                self._draw_text(cr, "Aa", cx + card_w * 0.5, cy + 18.0, 0.92 * gal_a, ed._font_xs, color=aa_col)
            else:
                self._draw_mini_eq_preview(cr, cx + 10.0, cy + 5.0, card_w - 20.0, 28.0, skey, accent, gal_a)

            lbl_show = tr("custom_configure") if (target == "pill" and skey == "custom" and active) else slbl
            self._draw_text(cr, lbl_show, cx + card_w * 0.5, cy + ch - 10.0, (0.98 if active else 0.72 + 0.2 * hov_a) * gal_a, ed._font_xs)
            if ed._gallery_anim > 0.45 and cy >= y - 6.0 and cy + ch <= view_bot + 6.0:
                ed._ui_hitboxes.append((hit_kind, (cx, cy, card_w, ch), skey))

        py_sec = y_off + b_rows * ch + max(0, b_rows - 1) * cg + 10.0
        if py_sec + 48.0 >= y and py_sec <= view_bot:
            self._draw_text(cr, tr("my_presets"), bx0, py_sec + 10.0, 0.78 * gal_a, ed._font_xs, align="left")
            if ed._gallery_anim > 0.45:
                self._draw_chip(cr, bx0, py_sec + 22.0, inner_w, 26.0, tr("save_preset"), False, "save_preset", target, accent, gal_a, is_accent=True)
        py_cards = py_sec + 54.0
        for pi, p in enumerate(presets):
            col_i, row_i = pi % cols, pi // cols
            cx = bx0 + col_i * (cw + cg)
            cy = py_cards + row_i * (ch + cg)
            if cy + ch < y - 4.0 or cy > view_bot + 4.0:
                continue
            rounded_rect(cr, cx, cy, cw, ch, 10.0)
            hov_p = ed._hover_ctrl == f"apply_preset:{(target, pi)}"
            cr.set_source_rgba(1.0, 1.0, 1.0, (0.10 if hov_p else 0.05) * gal_a)
            cr.fill_preserve()
            if hov_p:
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.28 * gal_a)
                cr.set_line_width(1.0)
                cr.stroke()
            else:
                cr.new_path()

            if target == "pill":
                ps = str(p.get("style", "glass"))
                pcfg = {"pill_custom_hue": p.get("hue", 0.62), "pill_custom_luma": p.get("luma", 0.14), "pill_custom_text": p.get("text", 0.96)}
                draw_pill_surface(
                    cr, cx + 10.0, cy + 7.0, cw - 36.0, 22.0, 7.0, ps, float(p.get("opacity", 0.78)),
                    stops, accent, gal_a, mini=True, custom_cfg=pcfg, animate_neon=False,
                )
                aa_col, _, _ = pill_ink_colors(ps, 0.0, custom_cfg=pcfg)
                self._draw_text(cr, "Aa", cx + (cw - 26.0) * 0.5 + 5.0, cy + 18.0, 0.92 * gal_a, ed._font_xs, color=aa_col)
            else:
                self._draw_mini_eq_preview(cr, cx + 8.0, cy + 5.0, cw - 34.0, 28.0, str(p.get("style", "wave")), accent, gal_a)

            self._draw_text(cr, str(p.get("name", tr("preset_name", n=pi + 1))), cx + cw * 0.5, cy + ch - 10.0, 0.88 * gal_a, ed._font_xs)
            dx_b, dy_b = cx + cw - 21.0, cy + 5.0
            hov_d = ed._hover_ctrl == f"del_preset:{(target, pi)}"
            rounded_rect(cr, dx_b, dy_b, 16.0, 16.0, 5.0)
            cr.set_source_rgba(0.95, 0.35, 0.35, (0.55 if hov_d else 0.18) * gal_a)
            cr.fill()
            draw_ui_icon(cr, "close", dx_b + 8.0, dy_b + 8.0, (0.98 if hov_d else 0.76) * gal_a, size=7.5)
            if ed._gallery_anim > 0.45 and cy >= y - 6.0 and cy + ch <= view_bot + 6.0:
                ed._ui_hitboxes.append(("del_preset", (dx_b - 2.0, dy_b - 2.0, 20.0, 20.0), (target, pi)))
                ed._ui_hitboxes.append(("apply_preset", (cx, cy, cw, ch), (target, pi)))
