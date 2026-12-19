from __future__ import annotations

import math
import os
import threading

import cairo
from gi.repository import Gdk, GdkPixbuf, GLib, Pango

from .config import APP_SETTINGS, DEFAULT_SETTINGS, WALLPAPER_DIR, ease_in_out_cubic
from .ide_sync import detect_ide_env


class SettingsPanel:

    TAB_KEYS = ("lyrics", "eq", "wp", "style", "ide")

    def __init__(self, bar) -> None:
        self.bar = bar
        self._wp_thumbs: dict[str, cairo.ImageSurface] = {}
        self._wp_thumbs_loading: set[str] = set()

    @staticmethod
    def draw_rounded_rect(cr, x: float, y: float, w: float, h: float, r: float) -> None:
        cr.new_sub_path()
        cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
        cr.arc(x + w - r, y + r, r, 1.5 * math.pi, 2.0 * math.pi)
        cr.arc(x + w - r, y + h - r, r, 0.0, 0.5 * math.pi)
        cr.arc(x + r, y + h - r, r, 0.5 * math.pi, math.pi)
        cr.close_path()

    def _draw_tabs(self, cr, x0: float, y: float, inner_w: float, sa: float, alpha: float) -> None:
        b = self.bar
        r_c, g_c, b_c = b.accent_rgb
        tab_defs = (
            ("lyrics", "Лирика"),
            ("eq", "Эквалайзер"),
            ("wp", "Обои"),
            ("style", "Стиль"),
            ("ide", detect_ide_env()["label"]),
        )
        gap = 6.0
        tab_w = (inner_w - gap * (len(tab_defs) - 1)) / len(tab_defs)
        ind_x = x0 + b._tab_anim * (tab_w + gap)
        cr.set_source_rgba(r_c, g_c, b_c, 0.24 * sa * alpha)
        self.draw_rounded_rect(cr, ind_x, y, tab_w, 24.0, 8.0)
        cr.fill()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.22 * sa * alpha)
        cr.set_line_width(1.0)
        self.draw_rounded_rect(cr, ind_x, y, tab_w, 24.0, 8.0)
        cr.stroke()

        for ti, (tkey, tlabel) in enumerate(tab_defs):
            tx = x0 + ti * (tab_w + gap)
            active_t = max(0.0, 1.0 - abs(b._tab_anim - ti))
            if b._hover_key == tkey and active_t < 0.5:
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.07 * sa * alpha)
                self.draw_rounded_rect(cr, tx, y, tab_w, 24.0, 8.0)
                cr.fill()
            b.renderer.draw_sub_text(
                cr,
                tlabel,
                tx + tab_w * 0.5,
                y + 12.0,
                tab_w - 6.0,
                (0.58 + 0.38 * active_t) * sa * alpha,
                b.meta_font_desc,
                (0.96, 0.97, 1.0),
            )
            b._setting_hitboxes.append(("tab", (tx, y, tab_w, 24.0), tkey))

    def _draw_selector(self, cr, bx0, ty_cur, inner_w, items, active_val, anim_key, hit_kind, gap, tab_alpha, is_interactive) -> None:
        b = self.bar
        r_c, g_c, b_c = b.accent_rgb
        cw = (inner_w - gap * (len(items) - 1)) / len(items)
        idx = next((i for i, it in enumerate(items) if it[0] == active_val), 0)
        pos = b._anim_val(anim_key, float(idx))
        ix = bx0 + pos * (cw + gap)
        cr.set_source_rgba(r_c, g_c, b_c, 0.22 * tab_alpha)
        self.draw_rounded_rect(cr, ix, ty_cur, cw, 24.0, 8.0)
        cr.fill()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.24 * tab_alpha)
        cr.set_line_width(1.0)
        self.draw_rounded_rect(cr, ix, ty_cur, cw, 24.0, 8.0)
        cr.stroke()
        for i, (key, label) in enumerate(items):
            sx = bx0 + i * (cw + gap)
            on = active_val == key
            if not on:
                cr.set_source_rgba(1.0, 1.0, 1.0, (0.11 if b._hover_key == key else 0.05) * tab_alpha)
                self.draw_rounded_rect(cr, sx, ty_cur, cw, 24.0, 8.0)
                cr.fill()
            b.renderer.draw_sub_text(
                cr,
                label,
                sx + cw * 0.5,
                ty_cur + 12.0,
                cw - 2.0,
                (0.96 if on else 0.62) * tab_alpha,
                b.meta_font_desc,
                (0.96, 0.97, 1.0),
            )
            if is_interactive:
                b._setting_hitboxes.append((hit_kind, (sx, ty_cur, cw, 24.0), key))

    def _draw_sliders(self, cr, bx0, ty_cur, inner_w, sliders, sa, tab_alpha, is_interactive) -> float:
        b = self.bar
        r_c, g_c, b_c = b.accent_rgb
        bar_w = 144.0
        bar_x = bx0 + inner_w - bar_w - 64.0
        for idx_s, (key, label, lo, hi, step, is_int, fmt) in enumerate(sliders):
            row_y = ty_cur + (1.0 - sa) * (8.0 + idx_s * 3.5)
            is_hov = (b._hover_key == key) or (b._drag_slider is not None and b._drag_slider[6] == key)
            hov_a = b._anim_val(f"hov_{key}", 1.0 if is_hov else 0.0)
            val = float(APP_SETTINGS.get(key, DEFAULT_SETTINGS[key]))
            frac = b._anim_val(f"sl_{key}", max(0.0, min(1.0, (val - lo) / max(1e-6, hi - lo))))
            b.renderer.draw_sub_text(
                cr, label, bx0, row_y + 10.0, 145.0, (0.80 + 0.15 * hov_a) * tab_alpha, b.meta_font_desc, (0.95, 0.96, 0.99), Pango.Alignment.LEFT
            )
            b.renderer.draw_sub_text(
                cr, fmt(val), bx0 + inner_w - 56.0, row_y + 10.0, 56.0, (0.72 + 0.24 * hov_a) * tab_alpha, b.meta_font_desc, (r_c, g_c, b_c), Pango.Alignment.LEFT
            )
            by = row_y + 8.0
            cr.set_source_rgba(1.0, 1.0, 1.0, (0.13 + 0.07 * hov_a) * tab_alpha)
            self.draw_rounded_rect(cr, bar_x, by, bar_w, 4.0, 2.0)
            cr.fill()
            if frac > 0.01:
                cr.set_source_rgba(r_c, g_c, b_c, (0.80 + 0.16 * hov_a) * tab_alpha)
                self.draw_rounded_rect(cr, bar_x, by, max(4.0, bar_w * frac), 4.0, 2.0)
                cr.fill()
            kx = bar_x + bar_w * frac
            if hov_a > 0.02:
                kg = cairo.RadialGradient(kx, by + 2.0, 2.0, kx, by + 2.0, 11.0)
                kg.add_color_stop_rgba(0.0, r_c, g_c, b_c, 0.40 * hov_a * tab_alpha)
                kg.add_color_stop_rgba(1.0, r_c, g_c, b_c, 0.0)
                cr.set_source(kg)
                cr.arc(kx, by + 2.0, 11.0, 0, 2.0 * math.pi)
                cr.fill()
            cr.set_source_rgba(0.98, 0.98, 1.0, 0.96 * tab_alpha)
            cr.arc(kx, by + 2.0, 5.0 + 1.2 * hov_a, 0, 2.0 * math.pi)
            cr.fill()
            if is_interactive:
                b._setting_hitboxes.append(("slider", (bar_x - 8.0, row_y, bar_w + 16.0, 22.0), (bar_x, bar_w, lo, hi, step, is_int, key)))
            ty_cur += 28.0
        return ty_cur

    def _draw_toggles(self, cr, bx0, t_y, inner_w, toggles, tab_alpha, is_interactive) -> None:
        b = self.bar
        r_c, g_c, b_c = b.accent_rgb
        tw_chip = (inner_w - 8.0 * (len(toggles) - 1)) / max(1, len(toggles))
        for ti, (key, label) in enumerate(toggles):
            tx = bx0 + ti * (tw_chip + 8.0)
            on_a = b._anim_val(f"tg_{key}", 1.0 if APP_SETTINGS.get(key, DEFAULT_SETTINGS[key]) else 0.0)
            hov_a = b._anim_val(f"hov_{key}", 1.0 if b._hover_key == key else 0.0)
            cr.set_source_rgba(
                1.0 + (r_c - 1.0) * on_a,
                1.0 + (g_c - 1.0) * on_a,
                1.0 + (b_c - 1.0) * on_a,
                ((0.06 + 0.06 * hov_a) + (0.14 + 0.04 * hov_a) * on_a) * tab_alpha,
            )
            self.draw_rounded_rect(cr, tx, t_y, tw_chip, 26.0, 9.0)
            cr.fill()
            cr.set_source_rgba(1.0, 1.0, 1.0, (0.10 + 0.08 * hov_a + 0.22 * on_a) * tab_alpha)
            cr.set_line_width(1.0)
            self.draw_rounded_rect(cr, tx, t_y, tw_chip, 26.0, 9.0)
            cr.stroke()
            b.renderer.draw_sub_text(
                cr, label, tx + tw_chip * 0.5, t_y + 13.0, tw_chip - 10.0, (0.62 + 0.34 * on_a) * tab_alpha, b.meta_font_desc, (0.96, 0.97, 1.0)
            )
            if is_interactive:
                b._setting_hitboxes.append(("toggle", (tx, t_y, tw_chip, 26.0), key))

    def _get_wp_thumb(self, fname: str) -> cairo.ImageSurface | None:
        if fname in self._wp_thumbs:
            return self._wp_thumbs[fname]
        if fname in self._wp_thumbs_loading:
            return None
        self._wp_thumbs_loading.add(fname)

        def load_thumb() -> None:
            try:
                fpath = os.path.join(WALLPAPER_DIR, fname)
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(fpath, 72, 40, False)
                if pb is not None:
                    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 72, 40)
                    tcr = cairo.Context(surf)
                    Gdk.cairo_set_source_pixbuf(tcr, pb, 0, 0)
                    tcr.paint()
                    GLib.idle_add(self._store_wp_thumb, fname, surf)
                    return
            except Exception:
                pass
            GLib.idle_add(self._wp_thumbs_loading.discard, fname)

        threading.Thread(target=load_thumb, daemon=True, name="wp-thumb").start()
        return None

    def _store_wp_thumb(self, fname: str, surf: cairo.ImageSurface) -> bool:
        self._wp_thumbs[fname] = surf
        self._wp_thumbs_loading.discard(fname)
        self.bar.queue_draw()
        return False

    def _draw_wp_picker(self, cr, bx0, ty_cur, inner_w, tab_alpha, is_interactive) -> None:
        b = self.bar
        r_c, g_c, b_c = b.accent_rgb
        po = b.parent_overlay
        files = po.get_wallpaper_list() if po is not None else []
        cur_name = po.current_wp_name if po is not None else ""

        btn_w, act_w, gap, th_h = 24.0, 28.0, 6.0, 38.0
        n_vis = 4
        strip_w = inner_w - (btn_w * 2 + act_w * 2 + gap * 4)
        th_w = (strip_w - gap * (n_vis - 1)) / n_vis

        for act, lbl, ax, aw in (
            ("scroll_prev", "◀", bx0, btn_w),
            ("scroll_next", "▶", bx0 + btn_w + gap + strip_w + gap, btn_w),
            ("rand", "", bx0 + btn_w * 2 + strip_w + gap * 3, act_w),
            ("file", "+", bx0 + btn_w * 2 + strip_w + act_w + gap * 4, act_w),
        ):
            hov_a = b._anim_val(f"hov_wp_{act}", 1.0 if b._hover_key == f"wp_{act}" else 0.0)
            is_add = act == "file"
            cr.set_source_rgba(
                r_c if is_add else 1.0,
                g_c if is_add else 1.0,
                b_c if is_add else 1.0,
                ((0.20 + 0.12 * hov_a) if is_add else (0.07 + 0.08 * hov_a)) * tab_alpha,
            )
            self.draw_rounded_rect(cr, ax, ty_cur, aw, th_h, 8.0)
            cr.fill()
            cr.set_source_rgba(1.0, 1.0, 1.0, (0.14 + 0.12 * hov_a) * tab_alpha)
            cr.set_line_width(1.0)
            self.draw_rounded_rect(cr, ax, ty_cur, aw, th_h, 8.0)
            cr.stroke()
            if act == "rand":
                dcx, dcy = ax + aw * 0.5, ty_cur + th_h * 0.5
                cr.set_source_rgba(0.96, 0.97, 1.0, (0.86 + 0.14 * hov_a) * tab_alpha)
                cr.set_line_width(1.3)
                self.draw_rounded_rect(cr, dcx - 6.0, dcy - 6.0, 12.0, 12.0, 2.8)
                cr.stroke()
                for dx, dy in ((-2.8, -2.8), (2.8, -2.8), (0.0, 0.0), (-2.8, 2.8), (2.8, 2.8)):
                    cr.arc(dcx + dx, dcy + dy, 1.15, 0.0, math.pi * 2.0)
                    cr.fill()
            else:
                b.renderer.draw_sub_text(cr, lbl, ax + aw * 0.5, ty_cur + th_h * 0.5, aw - 4.0, 0.90 * tab_alpha, b.meta_font_desc, (0.96, 0.97, 1.0))
            if is_interactive:
                b._setting_hitboxes.append(("wp_nav", (ax, ty_cur, aw, th_h), act))

        tx0 = bx0 + btn_w + gap
        if not files:
            b.renderer.draw_sub_text(cr, "Нет обоев в папке", tx0 + strip_w * 0.5, ty_cur + th_h * 0.5, strip_w, 0.55 * tab_alpha, b.meta_font_desc)
            return

        base_i = b._wp_scroll % len(files)
        for slot in range(min(n_vis, len(files))):
            fname = files[(base_i + slot) % len(files)]
            tx = tx0 + slot * (th_w + gap)
            is_cur = fname == cur_name
            is_hov = b._hover_key == ("pick", fname)
            hov_a = b._anim_val(f"hov_th_{slot}", 1.0 if is_hov else 0.0)
            cur_a = b._anim_val(f"cur_th_{slot}", 1.0 if is_cur else 0.0)
            sc = 1.0 + 0.04 * hov_a + 0.03 * cur_a

            cr.save()
            if sc > 1.001:
                tcx, tcy = tx + th_w * 0.5, ty_cur + th_h * 0.5
                cr.translate(tcx, tcy)
                cr.scale(sc, sc)
                cr.translate(-tcx, -tcy)

            self.draw_rounded_rect(cr, tx, ty_cur, th_w, th_h, 8.0)
            surf = self._get_wp_thumb(fname)
            if surf is not None:
                cr.save()
                cr.clip_preserve()
                cr.translate(tx, ty_cur)
                cr.scale(th_w / 72.0, th_h / 40.0)
                cr.set_source_surface(surf, 0, 0)
                cr.paint_with_alpha((0.78 + 0.22 * max(hov_a, cur_a)) * tab_alpha)
                cr.restore()
            else:
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.08 * tab_alpha)
                cr.fill_preserve()

            cr.set_source_rgba(
                1.0 + (r_c - 1.0) * cur_a,
                1.0 + (g_c - 1.0) * cur_a,
                1.0 + (b_c - 1.0) * cur_a,
                (0.18 + 0.35 * hov_a + 0.72 * cur_a) * tab_alpha,
            )
            cr.set_line_width(2.0 if cur_a > 0.3 else 1.0)
            cr.stroke()
            cr.restore()

            if is_interactive:
                b._setting_hitboxes.append(("wp_nav", (tx, ty_cur, th_w, th_h), ("pick", fname)))

    def _draw_tab_body(self, cr, x0, y, inner_w, tab_name, tab_alpha, slide_x, sa) -> None:
        if tab_alpha <= 0.02:
            return
        b = self.bar
        ty_cur, is_interactive, bx0 = y, tab_alpha > 0.5, x0 + slide_x
        if tab_name == "eq":
            styles = [("bars", "Столбики"), ("wave", "Волна"), ("capsules", "Капсулы"), ("dots", "Точки")]
            self._draw_selector(cr, bx0, ty_cur, inner_w, styles, APP_SETTINGS.get("eq_style", "bars"), "eq_style_pos", "eq_style", 6.0, tab_alpha, is_interactive)
            ty_cur += 32.0
            sliders = [
                ("eq_height", "Высота", 80, 340, 10, True, lambda v: f"{int(round(v))} px"),
                ("eq_bars", "Полосы", 24, 72, 4, True, lambda v: f"{int(round(v))}"),
                ("eq_smooth", "Плавность", 0.08, 0.65, 0.02, False, lambda v: f"{v:.2f}"),
                ("eq_gap", "Промежуток", 0.10, 0.65, 0.03, False, lambda v: f"{int(round(v * 100))}%"),
            ]
            toggles = [("show_bottom_cava", "Нижний эквалайзер")] + (
                [("show_secondary_cava", "Второй монитор")] if b.has_secondary_mon else []
            )
        elif tab_name == "wp":
            modes = [("random", "Авто"), ("parallax", "Слайд"), ("parallax_up", "Вверх"), ("keynote_zoom", "Зум"), ("fade", "Фейд"), ("p3_wipe", "P3"), ("p5_cut", "P5")]
            self._draw_selector(cr, bx0, ty_cur, inner_w, modes, APP_SETTINGS.get("wp_trans_mode", "random"), "wp_mode_pos", "wp_mode", 4.0, tab_alpha, is_interactive)
            ty_cur += 34.0
            ty_cur = self._draw_sliders(
                cr, bx0, ty_cur, inner_w, [("wp_trans_ms", "Длительность", 120, 2500, 40, True, lambda v: f"{int(round(v))} мс")], sa, tab_alpha, is_interactive
            )
            ty_cur += 4.0
            self._draw_wp_picker(cr, bx0, ty_cur, inner_w, tab_alpha, is_interactive)
            ty_cur += 44.0
            self._draw_toggles(cr, bx0, ty_cur + 4.0 + (1.0 - sa) * 16.0, inner_w, [("wp_enabled", "Смена обоев под трек")], tab_alpha, is_interactive)
            return
        elif tab_name == "style":
            styles = [("glass", "Стекло"), ("neon", "Неон"), ("minimal", "Минимал"), ("oled", "OLED")]
            self._draw_selector(cr, bx0, ty_cur, inner_w, styles, APP_SETTINGS.get("pill_style", "glass"), "pill_style_pos", "pill_style", 6.0, tab_alpha, is_interactive)
            ty_cur += 32.0
            sliders = [
                ("pill_opacity", "Прозрачность", 0.35, 1.0, 0.03, False, lambda v: f"{int(round(v * 100))}%"),
                ("pill_radius", "Радиус углов", 6, 22, 1, True, lambda v: f"{int(round(v))} px"),
                ("pill_max_width", "Ширина пилюли", 520, 1280, 20, True, lambda v: f"{int(round(v))} px"),
                ("pill_y_offset", "Отступ сверху", 0, 60, 1, True, lambda v: f"{int(round(v))} px"),
            ]
            toggles = [("show_mini_wave", "Мини-эквалайзер")]
        elif tab_name == "ide":
            sliders = [
                ("ide_eq_opacity", "Прозрачность EQ", 0.05, 0.55, 0.02, False, lambda v: f"{int(round(v * 100))}%"),
                ("ide_eq_height", "Высота EQ", 40, 220, 5, True, lambda v: f"{int(round(v))} px"),
                ("ide_sticker_size", "Размер стикера", 100, 320, 10, True, lambda v: f"{int(round(v))} px"),
            ]
            toggles = [
                ("codium_doki_sync", f"Тема {detect_ide_env()['label']}"),
                ("ide_eq_enabled", "Эквалайзер в IDE"),
                ("ide_sticker_enabled", "Стикер"),
                ("ide_wp_enabled", "Обои в IDE"),
            ]
        else:
            sliders = [
                ("sync_offset_ms", "Синхронизация", -500, 500, 10, True, lambda v: f"{int(round(v)):+d} мс"),
                ("progress_smooth", "Плавность", 0.05, 0.35, 0.01, False, lambda v: f"{v:.2f}"),
                ("word_swell", "Пульс слов", 0.0, 0.14, 0.005, False, lambda v: f"+{v * 100:.1f}%"),
                ("glow_intensity", "Свечение", 0.0, 2.0, 0.05, False, lambda v: f"{int(round(v * 100))}%"),
            ]
            toggles = [
                ("show_embers", "Точки"),
                ("lyrics_on_top", "Поверх окон"),
                ("use_lyricsplus", "Word-sync"),
                ("word_fallback_sweep", "Псевдо-караоке"),
            ]

        ty_cur = self._draw_sliders(cr, bx0, ty_cur, inner_w, sliders, sa, tab_alpha, is_interactive)
        if tab_name == "lyrics":
            ty_cur += 4.0
        self._draw_toggles(cr, bx0, ty_cur + 4.0 + (1.0 - sa) * 16.0, inner_w, toggles, tab_alpha, is_interactive)

    def draw(self, cr, pill_x: float, pill_y: float, pill_w: float, pill_h: float, alpha: float) -> None:
        del pill_h
        b = self.bar
        b._setting_hitboxes = []
        if alpha <= 0.02:
            return
        sa = ease_in_out_cubic(b.settings_anim)
        r_c, g_c, b_c = b.accent_rgb
        x0, inner_w, cx_pill, y = pill_x + 22.0, pill_w - 44.0, pill_x + pill_w * 0.5, pill_y + 22.0

        if b.cur_line and not b.is_instrumental:
            b.renderer.draw_karaoke_line(
                cr,
                b.cur_line,
                cx_pill,
                y,
                inner_w,
                sa * alpha,
                b.now_pos,
                b.cur_words,
                b.display_progress,
                b.accent_rgb,
                b.font_desc,
                align=Pango.Alignment.CENTER,
                line_only=not (b.cur_is_word or APP_SETTINGS.get("word_fallback_sweep", False)),
            )
        else:
            b.draw_embers(cr, cx_pill, y, sa * alpha)

        y += 18.0
        div = cairo.LinearGradient(x0, y, x0 + inner_w, y)
        div.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.0)
        div.add_color_stop_rgba(0.5, 1.0, 1.0, 1.0, 0.16 * sa * alpha)
        div.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
        cr.set_source(div)
        cr.set_line_width(1.0)
        cr.move_to(x0, y)
        cr.line_to(x0 + inner_w, y)
        cr.stroke()
        y += 10.0

        self._draw_tabs(cr, x0, y, inner_w, sa, alpha)
        y += 32.0
        for ti, tname in enumerate(self.TAB_KEYS):
            self._draw_tab_body(
                cr, x0, y, inner_w, tname, max(0.0, 1.0 - abs(b._tab_anim - ti)) * sa * alpha, (ti - b._tab_anim) * 22.0, sa
            )

        y += 4.0 * 28.0 + 32.0 + 4.0 + 38.0
        aw = (inner_w - 16.0) / 3.0
        a_y = y + 2.0 + (1.0 - sa) * 20.0
        for ai, (kind, label) in enumerate((("reset", "Сброс"), ("reload", "Обновить текст"), ("close_settings", "Готово"))):
            ax = x0 + ai * (aw + 8.0)
            is_done = kind == "close_settings"
            hov_a = b._anim_val(f"hov_{kind}", 1.0 if b._hover_key == kind else 0.0)
            cr.set_source_rgba(
                r_c if is_done else 1.0,
                g_c if is_done else 1.0,
                b_c if is_done else 1.0,
                ((0.22 + 0.10 * hov_a) if is_done else (0.07 + 0.07 * hov_a)) * sa * alpha,
            )
            self.draw_rounded_rect(cr, ax, a_y, aw, 27.0, 9.0)
            cr.fill()
            b.renderer.draw_sub_text(cr, label, ax + aw * 0.5, a_y + 13.5, aw - 8.0, 0.92 * sa * alpha, b.meta_font_desc, (0.96, 0.97, 1.0))
            b._setting_hitboxes.append((kind, (ax, a_y, aw, 27.0), None))
