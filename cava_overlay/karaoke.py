from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import math
import re

import cairo
from gi.repository import Pango, PangoCairo

from .config import APP_SETTINGS, clamp
from .lyrics_models import WordSpan

_WORD_RE = re.compile(r"\S+")
_PAD = 6


@dataclass(slots=True)
class _WordGeom:
    text: str
    wx: float  # offset relative to text_left
    ww: float
    wh: float
    char_start: int
    char_end: int
    mask: cairo.ImageSurface
    glow_mask: cairo.ImageSurface | None
    mask_x: int
    mask_y: float
    spans: list[tuple[WordSpan, float, float]]  # (span, frac_start, frac_end) within word


@dataclass(slots=True)
class _LineCache:
    text: str
    layout: Pango.Layout
    logical_x: float
    logical_w: float
    logical_h: float
    is_ellipsized: bool
    words: list[_WordGeom]
    spans_sig: tuple[tuple[float, float, int, int], ...]


def _make_word_mask(w_layout: Pango.Layout, ww: int, wh: int, with_glow: bool = True) -> tuple[cairo.ImageSurface, cairo.ImageSurface | None]:
    sw = max(1, ww + _PAD * 2)
    sh = max(1, wh + _PAD * 2)
    mask = cairo.ImageSurface(cairo.FORMAT_A8, sw, sh)
    mcr = cairo.Context(mask)
    mcr.set_source_rgba(1.0, 1.0, 1.0, 1.0)
    mcr.move_to(_PAD, _PAD)
    PangoCairo.show_layout(mcr, w_layout)

    glow = None
    if with_glow:
        glow = cairo.ImageSurface(cairo.FORMAT_A8, sw, sh)
        gcr = cairo.Context(glow)
        gcr.set_source_rgba(1.0, 1.0, 1.0, 0.25)
        for ox, oy in ((-1.6, 0.0), (1.6, 0.0), (0.0, -1.6), (0.0, 1.6), (-1.1, -1.1), (1.1, -1.1), (-1.1, 1.1), (1.1, 1.1)):
            gcr.move_to(_PAD + ox, _PAD + oy)
            PangoCairo.show_layout(gcr, w_layout)
    return mask, glow


def _word_progress_and_active(word: _WordGeom, now_pos: float) -> tuple[float, bool]:
    if not word.spans:
        return 0.0, False
    first_st = word.spans[0][0].start
    last_en = word.spans[-1][0].end
    if now_pos <= first_st:
        return 0.0, False
    if now_pos >= last_en:
        return 1.0, False

    best_p = 0.0
    for sp, f0, f1 in word.spans:
        if now_pos >= sp.end:
            best_p = max(best_p, f1)
        elif now_pos > sp.start:
            sp_p = sp.progress_at(now_pos)
            best_p = max(best_p, f0 + (f1 - f0) * sp_p)
            return clamp(best_p, 0.0, 1.0), True
        else:
            break
    return clamp(best_p, 0.0, 1.0), (0.0 < best_p < 1.0)


class KaraokeRenderer:

    def __init__(self) -> None:
        self._font_opts = cairo.FontOptions()
        self._font_opts.set_hint_style(cairo.HintStyle.NONE)
        self._font_opts.set_hint_metrics(cairo.HintMetrics.OFF)
        self._line_cache: OrderedDict[tuple, _LineCache] = OrderedDict()
        self._sub_cache: OrderedDict[tuple, tuple[Pango.Layout, int, int]] = OrderedDict()
        self._scratch: cairo.ImageSurface | None = None
        self._scratch_w = 0
        self._scratch_h = 0

    def _ensure_scratch(self, w: int, h: int) -> cairo.ImageSurface:
        if self._scratch is None or w > self._scratch_w or h > self._scratch_h:
            nw = max(w, self._scratch_w, 160)
            nh = max(h, self._scratch_h, 48)
            self._scratch = cairo.ImageSurface(cairo.FORMAT_ARGB32, nw, nh)
            self._scratch_w = nw
            self._scratch_h = nh
        return self._scratch

    def measure_text(self, cr, text: str, font_desc: Pango.FontDescription, max_w: float) -> float:
        if not text:
            return 0.0
        key = (text, font_desc.to_string(), int(max_w), int(Pango.Alignment.CENTER))
        cached = self._sub_cache.get(key)
        if cached is not None:
            self._sub_cache.move_to_end(key)
            return float(cached[1])
        layout = PangoCairo.create_layout(cr)
        PangoCairo.context_set_font_options(layout.get_context(), self._font_opts)
        layout.set_font_description(font_desc)
        layout.set_width(int(max(1, max_w) * Pango.SCALE))
        layout.set_ellipsize(Pango.EllipsizeMode.END)
        layout.set_alignment(Pango.Alignment.CENTER)
        layout.set_text(text, -1)
        _ink, logical = layout.get_pixel_extents()
        self._sub_cache[key] = (layout, logical.width, logical.height)
        while len(self._sub_cache) > 128:
            self._sub_cache.popitem(last=False)
        return float(logical.width)

    def draw_sub_text(
        self,
        cr,
        text: str,
        x_anchor: float,
        cy: float,
        max_w: float,
        alpha: float,
        font: Pango.FontDescription,
        color: tuple[float, float, float] = (0.94, 0.95, 0.98),
        align: Pango.Alignment = Pango.Alignment.CENTER,
        scale: float = 1.0,
    ) -> None:
        if not text or alpha <= 0.01:
            return
        mw = max(1, int(max_w))
        key = (text, font.to_string(), mw, int(align))
        cached = self._sub_cache.get(key)
        if cached is not None:
            self._sub_cache.move_to_end(key)
            layout, _lw, lh = cached
        else:
            layout = PangoCairo.create_layout(cr)
            PangoCairo.context_set_font_options(layout.get_context(), self._font_opts)
            layout.set_font_description(font)
            layout.set_width(mw * Pango.SCALE)
            layout.set_ellipsize(Pango.EllipsizeMode.END)
            layout.set_alignment(align)
            layout.set_text(text, -1)
            _ink, logical = layout.get_pixel_extents()
            lh = logical.height
            self._sub_cache[key] = (layout, logical.width, lh)
            while len(self._sub_cache) > 128:
                self._sub_cache.popitem(last=False)
        tx = x_anchor if align == Pango.Alignment.LEFT else (x_anchor - mw * 0.5)
        cr.save()
        if abs(scale - 1.0) > 0.002:
            cr.translate(x_anchor, cy)
            cr.scale(scale, scale)
            cr.translate(-x_anchor, -cy)
        cr.set_source_rgba(color[0], color[1], color[2], alpha)
        if abs(scale - 1.0) <= 0.002:
            cr.move_to(round(tx), round(cy - lh * 0.5))
        else:
            cr.move_to(tx, cy - lh * 0.5)
        PangoCairo.show_layout(cr, layout)
        cr.restore()

    def _get_line_cache(
        self,
        cr,
        text: str,
        font_desc: Pango.FontDescription,
        max_w: float,
        align: Pango.Alignment,
        word_spans: list[WordSpan],
    ) -> _LineCache:
        mw = max(1, int(max_w))
        font_str = font_desc.to_string()
        spans_sig = tuple((round(s.start, 3), round(s.end, 3), s.char_start, s.char_end) for s in word_spans)
        key = (text, font_str, mw, int(align))
        cached = self._line_cache.get(key)
        if cached is not None and cached.spans_sig == spans_sig:
            self._line_cache.move_to_end(key)
            return cached

        layout = PangoCairo.create_layout(cr)
        PangoCairo.context_set_font_options(layout.get_context(), self._font_opts)
        layout.set_font_description(font_desc)
        layout.set_width(mw * Pango.SCALE)
        layout.set_ellipsize(Pango.EllipsizeMode.END)
        layout.set_alignment(align)
        layout.set_text(text, -1)
        _ink, logical = layout.get_pixel_extents()
        line_baseline = layout.get_baseline() / Pango.SCALE
        ellipsized = bool(layout.is_ellipsized())

        words: list[_WordGeom] = []
        if not ellipsized and 0 < len(text) <= 140:
            for m in _WORD_RE.finditer(text):
                ws, we = m.start(), m.end()
                wtxt = m.group(0)
                byte_idx = len(text[:ws].encode("utf-8"))
                wx = layout.index_to_pos(byte_idx).x / Pango.SCALE - logical.x
                w_layout = PangoCairo.create_layout(cr)
                PangoCairo.context_set_font_options(w_layout.get_context(), self._font_opts)
                w_layout.set_font_description(font_desc)
                w_layout.set_text(wtxt, -1)
                _wi, wlog = w_layout.get_pixel_extents()
                w_baseline = w_layout.get_baseline() / Pango.SCALE
                ww = max(1, int(math.ceil(wlog.width)))
                wh = max(1, int(math.ceil(wlog.height)))
                mask, glow_mask = _make_word_mask(w_layout, ww, wh, with_glow=True)

                attached: list[tuple[WordSpan, float, float]] = []
                wlen = max(1, we - ws)
                for sp in word_spans:
                    if sp.char_end <= ws or sp.char_start >= we:
                        continue
                    f0 = clamp((sp.char_start - ws) / wlen, 0.0, 1.0)
                    f1 = clamp((sp.char_end - ws) / wlen, f0 + 0.02, 1.0)
                    attached.append((sp, f0, f1))
                attached.sort(key=lambda item: (item[0].start, item[1]))
                words.append(
                    _WordGeom(
                        text=wtxt,
                        wx=wx,
                        ww=float(wlog.width),
                        wh=float(wlog.height),
                        char_start=ws,
                        char_end=we,
                        mask=mask,
                        glow_mask=glow_mask,
                        mask_x=0,
                        mask_y=line_baseline - w_baseline,
                        spans=attached,
                    )
                )

        if words and word_spans and all(not w.spans for w in words):
            first_st = word_spans[0].start
            last_en = word_spans[-1].end
            dur = max(0.1, last_en - first_st)
            total_c = max(1, len(text))
            for w in words:
                ws = first_st + dur * (w.char_start / total_c)
                we = first_st + dur * (w.char_end / total_c)
                w.spans.append((WordSpan(ws, max(ws + 0.04, we), w.text, w.char_start, w.char_end), 0.0, 1.0))

        entry = _LineCache(
            text=text,
            layout=layout,
            logical_x=float(logical.x),
            logical_w=float(logical.width),
            logical_h=float(logical.height),
            is_ellipsized=ellipsized,
            words=words,
            spans_sig=spans_sig,
        )
        self._line_cache[key] = entry
        while len(self._line_cache) > 64:
            self._line_cache.popitem(last=False)
        return entry

    def draw_karaoke_line(
        self,
        cr,
        text: str,
        x_anchor: float,
        cy: float,
        max_w: float,
        alpha: float,
        now_pos: float,
        word_spans: list[WordSpan],
        fallback_progress: float,
        accent_rgb: tuple[float, float, float],
        font_desc: Pango.FontDescription,
        align: Pango.Alignment = Pango.Alignment.CENTER,
        scale: float = 1.0,
        allow_lift: bool = True,
        line_only: bool = False,
        dark_text: bool = False,
        fg_rgb: tuple[float, float, float] | None = None,
    ) -> None:
        if not text or alpha <= 0.01:
            return
        cache = self._get_line_cache(cr, text, font_desc, max_w, align, word_spans)
        tx = x_anchor if align == Pango.Alignment.LEFT else (x_anchor - max(1, int(max_w)) * 0.5)
        text_left = x_anchor if align == Pango.Alignment.LEFT else (x_anchor - cache.logical_w * 0.5)
        ty = cy - cache.logical_h * 0.5

        cr.save()
        if abs(scale - 1.0) > 0.002:
            pivot_x = text_left if align == Pango.Alignment.LEFT else x_anchor
            cr.translate(pivot_x, cy)
            cr.scale(scale, scale)
            cr.translate(-pivot_x, -cy)

        r_c, g_c, b_c = accent_rgb
        if fg_rgb is not None:
            base_rgb = fg_rgb
            sung_rgb = fg_rgb
            glow_k = 0.0 if (0.299 * fg_rgb[0] + 0.587 * fg_rgb[1] + 0.114 * fg_rgb[2]) < 0.5 else max(0.0, float(APP_SETTINGS.get("glow_intensity", 1.0)) * 0.5)
        elif dark_text:
            base_rgb = (0.14, 0.12, 0.10)
            sung_rgb = (0.06, 0.05, 0.04)
            glow_k = 0.0
        else:
            base_rgb = (0.95, 0.96, 0.99)
            sung_rgb = (
                min(1.0, r_c * 0.14 + 0.88),
                min(1.0, g_c * 0.14 + 0.88),
                min(1.0, b_c * 0.14 + 0.88),
            )
            glow_k = max(0.0, float(APP_SETTINGS.get("glow_intensity", 1.0)))
        bloom_rgb = (
            min(1.0, r_c * 0.35 + 0.65),
            min(1.0, g_c * 0.35 + 0.65),
            min(1.0, b_c * 0.35 + 0.65),
        )
        swell_k = max(0.0, float(APP_SETTINGS.get("word_swell", 0.06))) * 0.42

        if line_only:
            p = clamp(fallback_progress, 0.0, 1.0)
            p_s = p * p * (3.0 - 2.0 * p)
            p_soft = p * 0.62 + p_s * 0.38
            pad = 8
            sw = max(1, int(math.ceil(cache.logical_w)) + pad * 2)
            sh = max(1, int(math.ceil(cache.logical_h)) + pad * 2)
            ly = pad

            cr.set_source_rgba(base_rgb[0], base_rgb[1], base_rgb[2], (0.34 + 0.14 * min(1.0, p / 0.25)) * alpha)
            cr.move_to(tx, ty)
            PangoCairo.show_layout(cr, cache.layout)

            scratch = self._ensure_scratch(sw, sh)
            scr = cairo.Context(scratch)
            scr.set_operator(cairo.OPERATOR_CLEAR)
            scr.rectangle(0, 0, sw, sh)
            scr.fill()
            scr.set_operator(cairo.OPERATOR_OVER)

            if glow_k > 0.02:
                scr.set_source_rgba(1.0, 1.0, 1.0, min(0.30, 0.18 * glow_k) * alpha)
                for ox, oy in ((-1.3, 0.0), (1.3, 0.0), (0.0, -1.3), (0.0, 1.3)):
                    scr.move_to(pad - (text_left - tx) + ox, ly + oy)
                    PangoCairo.show_layout(scr, cache.layout)
            scr.set_source_rgba(sung_rgb[0], sung_rgb[1], sung_rgb[2], alpha)
            scr.move_to(pad - (text_left - tx), ly)
            PangoCairo.show_layout(scr, cache.layout)

            feather = max(44.0, cache.logical_w * 0.38)
            pos_x = (pad - feather * 0.16) + (cache.logical_w + feather * 0.98) * p_soft
            grad = cairo.LinearGradient(pos_x - feather * 0.82, 0, pos_x + feather * 0.16, 0)
            grad.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 1.0)
            grad.add_color_stop_rgba(0.62, 1.0, 1.0, 1.0, 0.78)
            grad.add_color_stop_rgba(0.86, 1.0, 1.0, 1.0, 0.24)
            grad.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
            scr.set_operator(cairo.OPERATOR_DEST_IN)
            scr.set_source(grad)
            scr.rectangle(0, 0, sw, sh)
            scr.fill()

            cr.save()
            cr.rectangle(text_left - pad, ty - pad, sw, sh)
            cr.clip()
            cr.set_source_surface(scratch, text_left - pad, ty - pad)
            cr.paint()
            cr.restore()

            if glow_k > 0.02 and p_soft < 0.99:
                fade_in = min(1.0, p_soft / 0.12)
                fade_out = min(1.0, (1.0 - p_soft) / 0.22)
                env = (fade_in * fade_in * (3.0 - 2.0 * fade_in)) * (fade_out * fade_out * (3.0 - 2.0 * fade_out))
                if env > 0.01:
                    hx = text_left + cache.logical_w * p_soft
                    hr = 36.0
                    halo = cairo.RadialGradient(hx, cy, 2.0, hx, cy, hr)
                    halo.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, min(0.32, 0.17 * glow_k * env * alpha))
                    halo.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
                    cr.set_source(halo)
                    cr.arc(hx, cy, hr, 0.0, 2.0 * math.pi)
                    cr.fill()
            cr.restore()
            return

        if not cache.words:
            cr.set_source_rgba(base_rgb[0], base_rgb[1], base_rgb[2], 0.36 * alpha)
            cr.move_to(tx, ty)
            PangoCairo.show_layout(cr, cache.layout)
            sweep_w = max(0.0, cache.logical_w * clamp(fallback_progress, 0.0, 1.0))
            if sweep_w > 0.5:
                cr.save()
                cr.rectangle(text_left, ty - 4.0, sweep_w, cache.logical_h + 8.0)
                cr.clip()
                cr.set_source_rgba(sung_rgb[0], sung_rgb[1], sung_rgb[2], 0.98 * alpha)
                cr.move_to(tx, ty)
                PangoCairo.show_layout(cr, cache.layout)
                cr.restore()
            cr.restore()
            return

        has_timed_spans = bool(word_spans)
        total_c = max(1, len(text))

        word_states: list[tuple[_WordGeom, float, bool]] = []
        active_idx = -1
        last_sung_idx = -1
        first_unsung_idx = -1
        for i_w, wg in enumerate(cache.words):
            if has_timed_spans and wg.spans:
                wp, is_active = _word_progress_and_active(wg, now_pos)
            else:
                f_idx = clamp(fallback_progress, 0.0, 1.0) * total_c
                wp = clamp((f_idx - wg.char_start) / max(1, wg.char_end - wg.char_start), 0.0, 1.0)
                is_active = 0.0 < wp < 1.0
            word_states.append((wg, wp, is_active))
            if is_active and active_idx == -1:
                active_idx = i_w
            if wp >= 0.999:
                last_sung_idx = i_w
            elif first_unsung_idx == -1:
                first_unsung_idx = i_w

        if glow_k > 0.02 and word_states:
            line_p = clamp(fallback_progress, 0.0, 1.0)
            fade_in = min(1.0, line_p / 0.08)
            fade_out = min(1.0, (1.0 - line_p) / 0.18)
            env = (fade_in * fade_in * (3.0 - 2.0 * fade_in)) * (fade_out * fade_out * (3.0 - 2.0 * fade_out))
            hx: float | None = None
            hr = 24.0
            if active_idx != -1:
                wg_a, wp_a, _ = word_states[active_idx]
                hx = text_left + wg_a.wx + wg_a.ww * wp_a
                hr = max(18.0, min(30.0, wg_a.ww * 0.42 + 12.0))
                env *= 0.72 + 0.28 * math.sin(math.pi * wp_a)
            elif last_sung_idx != -1 and first_unsung_idx != -1:
                wg_prev = word_states[last_sung_idx][0]
                wg_next = word_states[first_unsung_idx][0]
                x0 = text_left + wg_prev.wx + wg_prev.ww
                x1 = text_left + wg_next.wx
                t_prev = wg_prev.spans[-1][0].end if wg_prev.spans else now_pos
                t_next = wg_next.spans[0][0].start if wg_next.spans else now_pos
                gap_t = t_next - t_prev
                frac = clamp((now_pos - t_prev) / gap_t, 0.0, 1.0) if gap_t > 1e-3 else 0.5
                hx = x0 + (x1 - x0) * frac
                if gap_t > 0.35:
                    env *= max(0.0, 1.0 - (gap_t - 0.35) / 1.2)
            elif last_sung_idx == len(word_states) - 1:
                wg_last = word_states[-1][0]
                t_end = wg_last.spans[-1][0].end if wg_last.spans else now_pos
                tail = clamp(1.0 - (now_pos - t_end) / 0.55, 0.0, 1.0)
                env = tail * tail * (3.0 - 2.0 * tail) * 0.72
                hx = text_left + wg_last.wx + wg_last.ww

            if hx is not None and env > 0.01:
                halo_a = min(0.50, 0.22 * glow_k * env * alpha)
                halo = cairo.RadialGradient(hx, cy, 1.0, hx, cy, hr)
                halo.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, halo_a)
                halo.add_color_stop_rgba(0.55, 1.0, 1.0, 1.0, halo_a * 0.32)
                halo.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
                cr.set_source(halo)
                cr.arc(hx, cy, hr, 0.0, 2.0 * math.pi)
                cr.fill()

        for wg, wp, is_active in word_states:
            wx = text_left + wg.wx
            w_cx = wx + wg.ww * 0.5

            swell = (0.5 - 0.5 * math.cos(2.0 * math.pi * wp)) if is_active else 0.0
            sc = 1.0 + swell_k * swell

            bloom_a = 0.0
            if glow_k > 0.02:
                if is_active:
                    bloom_a = min(0.90, (0.14 + 0.36 * swell) * glow_k * alpha)
                elif wp >= 0.999:
                    bloom_a = min(0.45, 0.14 * glow_k * alpha)

            cr.save()
            if sc != 1.0 and swell > 0.002:
                cr.translate(w_cx, cy)
                cr.scale(sc, sc)
                cr.translate(-w_cx, -cy)

            mx = wx - _PAD
            my = ty + wg.mask_y - _PAD

            if wp < 0.999:
                cr.set_source_rgba(base_rgb[0], base_rgb[1], base_rgb[2], (0.34 if dark_text else 0.36) * alpha)
                cr.mask_surface(wg.mask, mx, my)

            if wp >= 0.999:
                if bloom_a > 0.015 and wg.glow_mask is not None:
                    cr.set_source_rgba(bloom_rgb[0], bloom_rgb[1], bloom_rgb[2], bloom_a)
                    cr.mask_surface(wg.glow_mask, mx, my)
                cr.set_source_rgba(sung_rgb[0], sung_rgb[1], sung_rgb[2], alpha)
                cr.mask_surface(wg.mask, mx, my)
            elif wp > 0.002:
                sw = wg.mask.get_width()
                sh = wg.mask.get_height()
                feather = min(20.0, max(10.0, wg.ww * 0.52))
                sweep_local = _PAD - feather * 0.45 + (wg.ww + feather * 1.35) * wp

                scratch = self._ensure_scratch(sw, sh)
                scr = cairo.Context(scratch)
                scr.set_operator(cairo.OPERATOR_CLEAR)
                scr.rectangle(0, 0, sw, sh)
                scr.fill()
                scr.set_operator(cairo.OPERATOR_OVER)

                if bloom_a > 0.015 and wg.glow_mask is not None:
                    scr.set_source_rgba(bloom_rgb[0], bloom_rgb[1], bloom_rgb[2], bloom_a)
                    scr.mask_surface(wg.glow_mask, 0, 0)
                scr.set_source_rgba(sung_rgb[0], sung_rgb[1], sung_rgb[2], alpha)
                scr.mask_surface(wg.mask, 0, 0)

                fade_mask = cairo.LinearGradient(sweep_local - feather, 0, sweep_local + feather * 0.45, 0)
                fade_mask.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 1.0)
                fade_mask.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
                scr.set_operator(cairo.OPERATOR_DEST_IN)
                scr.set_source(fade_mask)
                scr.rectangle(0, 0, sw, sh)
                scr.fill()

                cr.save()
                cr.rectangle(mx, my, sw, sh)
                cr.clip()
                cr.set_source_surface(scratch, mx, my)
                cr.paint()
                cr.restore()

            cr.restore()

        cr.restore()
