from __future__ import annotations

import colorsys
import math
import time
from typing import Any, Callable

import colorsys
import math
import time
from typing import Any, Callable

try:
    import cairo
    import gi

    gi.require_version("Pango", "1.0")
    gi.require_version("PangoCairo", "1.0")
    from gi.repository import Pango, PangoCairo
except (ImportError, ValueError):
    cairo = None  # type: ignore[assignment]
    Pango = None  # type: ignore[assignment]
    PangoCairo = None  # type: ignore[assignment]

from .config import APP_SETTINGS, DEFAULT_SETTINGS, clamp, custom_pill_colors


def rounded_rect(cr, x: float, y: float, w: float, h: float, r: float) -> None:
    r = max(0.0, min(r, w * 0.5, h * 0.5))
    cr.new_sub_path()
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.arc(x + w - r, y + r, r, 1.5 * math.pi, 2.0 * math.pi)
    cr.arc(x + w - r, y + h - r, r, 0.0, 0.5 * math.pi)
    cr.arc(x + r, y + h - r, r, 0.5 * math.pi, math.pi)
    cr.close_path()


def pill_ink_colors(
    style: str,
    settings_anim: float = 0.0,
    custom_cfg: dict[str, Any] | None = None,
) -> tuple[tuple[float, float, float], bool, tuple[float, float, float] | None]:
    """Return (fg_rgb, use_dark_ink, custom_fg_arg) for a pill style."""
    if style == "custom":
        _, c_fg, _ = custom_pill_colors(custom_cfg)
        is_dark = (0.299 * c_fg[0] + 0.587 * c_fg[1] + 0.114 * c_fg[2]) < 0.5
        if settings_anim < 0.25:
            return c_fg, is_dark, c_fg
        return (0.95, 0.96, 1.0), False, None

    use_dark = style in ("paper", "kraft", "frost") and settings_anim < 0.25
    if style == "paper":
        fg = (0.14, 0.12, 0.10)
    elif style == "kraft":
        fg = (0.20, 0.14, 0.08)
    elif style == "frost":
        fg = (0.09, 0.15, 0.24)
    elif style == "crt" and settings_anim < 0.25:
        fg = (0.58, 1.0, 0.72)
    else:
        fg = (0.95, 0.96, 1.0)
    return fg, use_dark, None


def draw_pill_surface(
    cr,
    x: float,
    y: float,
    w: float,
    h: float,
    radius: float,
    style: str,
    opacity: float,
    stops: list[list[float]] | list[tuple[float, float, float]],
    accent_rgb: list[float] | tuple[float, float, float],
    alpha: float,
    *,
    exp: float = 0.0,
    energy: float = 0.0,
    press_p: float = 0.0,
    pop_impulse: float = 0.0,
    settings_anim: float = 0.0,
    blur_surf: cairo.ImageSurface | None = None,
    blur_win_xy: tuple[float, float] = (0.0, 0.0),
    mon_size: tuple[int, int] = (1920, 1080),
    custom_cfg: dict[str, Any] | None = None,
    mini: bool = False,
    animate_neon: bool = True,
) -> None:
    """Render the pill background, textures, animated blobs, and border."""
    r_c, g_c, b_c = accent_rgb
    s0, s1, s2 = (list(stops) + [list(accent_rgb)] * 3)[:3]
    t_now = time.monotonic()
    p_op = clamp(opacity, 0.30, 1.0)
    c_bg, _c_fg, c_border = (
        custom_pill_colors(custom_cfg)
        if style == "custom"
        else ((0.0, 0.0, 0.0), (0.95, 0.96, 1.0), (1.0, 1.0, 1.0))
    )

    # Soft elevation shadow / ambient neon aura outside the pill (full-size only)
    if not mini and alpha > 0.03:
        if style == "neon":
            aura_k = 1.0 + min(0.65, energy * 1.1) + 0.35 * press_p + 0.25 * pop_impulse
            steps = 9
            max_lw = 22.0
            for i in range(steps):
                t_a = i / (steps - 1)
                lw_a = max_lw * (1.0 - t_a * 0.84)
                op_a = (0.010 + 0.028 * (t_a * t_a)) * aura_k * alpha
                rounded_rect(cr, x, y, w, h, radius)
                aura_g = cairo.LinearGradient(x, y, x + w, y + h)
                aura_g.add_color_stop_rgba(0.0, s0[0], s0[1], s0[2], op_a)
                aura_g.add_color_stop_rgba(0.5, s1[0], s1[1], s1[2], op_a * 1.1)
                aura_g.add_color_stop_rgba(1.0, s2[0], s2[1], s2[2], op_a)
                cr.set_source(aura_g)
                cr.set_line_width(lw_a)
                cr.stroke()
        else:
            steps = 7
            for i in range(steps):
                t_s = i / (steps - 1)
                pad_s = (1.0 - t_s) * 9.0 + 0.5
                dy_s = (1.0 - t_s) * 3.5 + 1.0
                a_s = (0.008 + 0.026 * (t_s * t_s)) * alpha
                rounded_rect(cr, x - pad_s, y - pad_s * 0.35 + dy_s, w + pad_s * 2.0, h + pad_s * 1.35, radius + pad_s * 0.55)
                cr.set_source_rgba(0.0, 0.0, 0.0, a_s)
                cr.fill()

    rounded_rect(cr, x, y, w, h, radius)

    c_bg_lum = (0.299 * c_bg[0] + 0.587 * c_bg[1] + 0.114 * c_bg[2]) if style == "custom" else 0.0
    need_dark_settings_bg = settings_anim >= 0.20 and (
        style in ("paper", "kraft", "frost", "outline", "minimal")
        or (style == "custom" and c_bg_lum > 0.45)
    )

    if need_dark_settings_bg:
        cr.set_source_rgba(0.06 + r_c * 0.06, 0.07 + g_c * 0.06, 0.10 + b_c * 0.08, min(0.95, max(0.86, p_op)) * alpha)
        cr.fill_preserve()
    elif style == "custom":
        cr.set_source_rgba(c_bg[0], c_bg[1], c_bg[2], min(0.99, p_op) * alpha)
        cr.fill_preserve()
    elif style == "paper":
        cr.set_source_rgba(0.95, 0.92, 0.87, min(0.98, max(0.72, p_op)) * alpha)
        cr.fill_preserve()
    elif style == "kraft":
        cr.set_source_rgba(0.80, 0.71, 0.57, min(0.98, max(0.72, p_op)) * alpha)
        cr.fill_preserve()
    elif style == "frost":
        cr.set_source_rgba(0.90, 0.95, 0.99, min(0.92, max(0.55, p_op)) * alpha)
        cr.fill_preserve()
    elif style == "crt":
        cr.set_source_rgba(0.02, 0.07, 0.04, min(0.96, p_op + 0.06 * exp) * alpha)
        cr.fill_preserve()
    elif style == "neon":
        cr.set_source_rgba(
            0.05 + r_c * 0.10,
            0.05 + g_c * 0.10,
            0.09 + b_c * 0.14,
            min(0.95, p_op * 0.92 + 0.08 * exp) * alpha,
        )
        cr.fill_preserve()
    elif style == "aurora":
        aur = cairo.LinearGradient(x, y, x + w, y + h)
        aur.add_color_stop_rgba(0.0, s0[0] * 0.58, s0[1] * 0.58, s0[2] * 0.62, min(0.94, p_op * 0.90 + 0.08 * exp) * alpha)
        aur.add_color_stop_rgba(0.5, s1[0] * 0.52, s1[1] * 0.52, s1[2] * 0.58, min(0.94, p_op * 0.88 + 0.08 * exp) * alpha)
        aur.add_color_stop_rgba(1.0, s2[0] * 0.58, s2[1] * 0.58, s2[2] * 0.62, min(0.94, p_op * 0.90 + 0.08 * exp) * alpha)
        cr.set_source(aur)
        cr.fill_preserve()
    elif style == "outline":
        cr.set_source_rgba(0.04, 0.05, 0.08, min(0.45, p_op * 0.28 + 0.14 * exp) * alpha)
        cr.fill_preserve()
    elif style == "oled":
        cr.set_source_rgba(0.0, 0.0, 0.0, min(0.99, p_op + 0.06 * exp) * alpha)
        cr.fill_preserve()
    elif style == "minimal":
        cr.set_source_rgba(0.05, 0.06, 0.09, min(0.84, p_op * 0.62 + 0.14 * exp) * alpha)
        cr.fill_preserve()
    elif blur_surf is not None:
        cr.save()
        cr.clip_preserve()
        bw = max(1, blur_surf.get_width())
        bh = max(1, blur_surf.get_height())
        mw = max(1, int(mon_size[0]))
        mh = max(1, int(mon_size[1]))
        wx, wy = blur_win_xy
        cr.save()
        cr.translate(-wx, -wy)
        cr.scale(mw / bw, mh / bh)
        cr.set_source_surface(blur_surf, 0.0, 0.0)
        src = cr.get_source()
        src.set_extend(cairo.EXTEND_PAD)
        src.set_filter(cairo.FILTER_BILINEAR)
        cr.paint_with_alpha(alpha)
        cr.restore()
        tint_a = (p_op * 0.72 + 0.22 * exp) * alpha
        cr.set_source_rgba(0.04, 0.04, 0.07, min(0.96, tint_a))
        cr.paint()
        cr.restore()
    else:
        cr.set_source_rgba(0.08 + r_c * 0.08, 0.08 + g_c * 0.08, 0.11 + b_c * 0.09, min(0.96, p_op + 0.12 * exp) * alpha)
        cr.fill_preserve()

    # Ambient glowing color blobs
    blob_mult = (
        2.0 if style == "neon"
        else 1.3 if style == "aurora"
        else 0.10 if style == "minimal"
        else 0.0 if style in ("oled", "outline", "paper", "kraft", "frost", "crt", "custom")
        else 1.0
    )
    if blob_mult > 0.01:
        cr.save()
        cr.clip_preserve()
        base_b = 0.22 if mini else (0.14 + 0.24 * exp + min(0.14, energy * 0.20))
        blob_a = base_b * blob_mult * alpha
        spd_k = 1.5 if mini else 1.0
        for idx_b, (col, fx, fy, spd, rad_k) in enumerate((
            (s0, 0.25, 0.30, 0.45 * spd_k, 0.65),
            (s1, 0.78, 0.65, 0.35 * spd_k, 0.70),
            (s2, 0.50, 0.85, 0.55 * spd_k, 0.55),
        )):
            bx = x + w * (fx + 0.14 * math.sin(t_now * spd + idx_b * 2.1))
            by = y + h * (fy + 0.12 * math.cos(t_now * (spd * 0.8) + idx_b * 1.7))
            brad = max(w, h) * rad_k
            grad = cairo.RadialGradient(bx, by, 1.0 if mini else 4.0, bx, by, brad)
            grad.add_color_stop_rgba(0.0, col[0], col[1], col[2], min(0.88 if mini else 0.62, blob_a))
            grad.add_color_stop_rgba(0.6, col[0], col[1], col[2], min(0.55 if mini else 0.36, blob_a * 0.35))
            grad.add_color_stop_rgba(1.0, col[0], col[1], col[2], 0.0)
            cr.set_source(grad)
            cr.paint()
        cr.restore()

    # Style textures
    if style in ("paper", "kraft") and settings_anim < 0.25:
        cr.save()
        cr.clip_preserve()
        grain_a = (0.045 if style == "paper" else 0.075) * alpha
        cr.set_source_rgba(0.28, 0.20, 0.12, grain_a)
        cr.set_line_width(1.0)
        gy = y + 3.0
        step_y = 5.0 if style == "paper" else 4.0
        while gy < y + h:
            cr.move_to(x, gy)
            cr.line_to(x + w, gy)
            gy += step_y
        cr.stroke()
        cr.restore()
    elif style == "crt":
        cr.save()
        cr.clip_preserve()
        cr.set_source_rgba(0.18, 0.96, 0.44, (0.08 if mini else 0.065) * alpha)
        cr.set_line_width(1.0)
        gy = y + 2.0
        while gy < y + h:
            cr.move_to(x, gy)
            cr.line_to(x + w, gy)
            gy += 3.0
        cr.stroke()
        cr.restore()
    elif style == "frost" and settings_anim < 0.25:
        cr.save()
        cr.clip_preserve()
        sheen = cairo.LinearGradient(x, y, x + w, y + h)
        sheen.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.36 * alpha)
        sheen.add_color_stop_rgba(0.5, 0.85, 0.94, 1.0, 0.06 * alpha)
        sheen.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.22 * alpha)
        cr.set_source(sheen)
        cr.paint()
        cr.restore()
    elif style == "aurora":
        cr.save()
        cr.clip_preserve()
        # Subtle diagonal northern-lights shimmer across the aurora pill
        shift = 0.5 + 0.5 * math.sin(t_now * 0.75)
        shim = cairo.LinearGradient(x, y, x + w, y + h)
        shim.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.10 * alpha)
        shim.add_color_stop_rgba(0.25 + 0.35 * shift, min(1.0, s1[0] + 0.25), min(1.0, s1[1] + 0.25), min(1.0, s1[2] + 0.25), 0.22 * alpha)
        shim.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.04 * alpha)
        cr.set_source(shim)
        cr.paint()
        cr.restore()
    elif style == "glass":
        cr.save()
        cr.clip_preserve()
        if not mini:
            amb_rad = max(w, h) * 0.68
            amb_l = cairo.RadialGradient(x + w * 0.22, y + h * 0.25, 4.0, x + w * 0.22, y + h * 0.25, amb_rad)
            amb_l.add_color_stop_rgba(0.0, s0[0], s0[1], s0[2], 0.18 * alpha)
            amb_l.add_color_stop_rgba(1.0, s0[0], s0[1], s0[2], 0.0)
            cr.set_source(amb_l)
            cr.paint()
            amb_r = cairo.RadialGradient(x + w * 0.80, y + h * 0.78, 4.0, x + w * 0.80, y + h * 0.78, amb_rad * 0.95)
            amb_r.add_color_stop_rgba(0.0, s2[0], s2[1], s2[2], 0.15 * alpha)
            amb_r.add_color_stop_rgba(1.0, s2[0], s2[1], s2[2], 0.0)
            cr.set_source(amb_r)
            cr.paint()
        sheen = cairo.LinearGradient(x, y, x, y + h * 0.55)
        sheen.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.16 * alpha)
        sheen.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
        cr.set_source(sheen)
        cr.paint()
        cr.restore()

    # Crisp inner top rim bevel for depth on dark/translucent styles
    if not mini and style in ("glass", "aurora", "neon", "oled", "custom") and settings_anim < 0.25:
        cr.save()
        rounded_rect(cr, x + 1.0, y + 1.0, max(2.0, w - 2.0), max(2.0, h - 2.0), max(1.0, radius - 1.0))
        cr.clip()
        rim = cairo.LinearGradient(x, y + 1.0, x, y + min(18.0, h * 0.35))
        rim.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, (0.20 if style == "glass" else 0.13) * alpha)
        rim.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
        cr.set_source(rim)
        cr.set_line_width(1.2)
        rounded_rect(cr, x + 1.0, y + 1.0, max(2.0, w - 2.0), max(2.0, h - 2.0), max(1.0, radius - 1.0))
        cr.stroke()
        cr.restore()
        rounded_rect(cr, x, y, w, h, radius)

    if settings_anim > 0.02:
        cr.save()
        cr.clip_preserve()
        cr.set_source_rgba(0.04, 0.05, 0.08, 0.72 * settings_anim * alpha)
        cr.paint()
        cr.restore()

    # Border rendering (custom overrides vs style-specific)
    b_w_ovr = float(APP_SETTINGS.get("pill_border_width", 0.0) or 0.0) if not mini else 0.0
    b_alpha_ovr = clamp(float(APP_SETTINGS.get("pill_border_alpha", 1.0)), 0.0, 1.0) if not mini else 1.0
    b_mode_ovr = str(APP_SETTINGS.get("pill_border_mode", "auto")) if not mini else "auto"

    if b_w_ovr > 0.01 or b_mode_ovr == "custom" or b_alpha_ovr < 0.999:
        b_lw = b_w_ovr if b_w_ovr > 0.01 else (1.6 + 0.6 * press_p)
        if b_mode_ovr == "custom":
            bh = clamp(float(APP_SETTINGS.get("pill_border_hue", 0.58)), 0.0, 1.0)
            br, bg_c, bb = colorsys.hls_to_rgb(bh, 0.70, 0.78)
            cr.set_source_rgba(br, bg_c, bb, 0.92 * b_alpha_ovr * alpha)
        else:
            edge = cairo.LinearGradient(x, y, x + w, y + h)
            edge.add_color_stop_rgba(0.0, min(1.0, s0[0] + 0.18), min(1.0, s0[1] + 0.18), min(1.0, s0[2] + 0.18), 0.92 * b_alpha_ovr * alpha)
            edge.add_color_stop_rgba(1.0, min(1.0, s2[0] + 0.18), min(1.0, s2[1] + 0.18), min(1.0, s2[2] + 0.18), 0.92 * b_alpha_ovr * alpha)
            cr.set_source(edge)
        cr.set_line_width(b_lw)
        cr.stroke()
    elif style == "neon":
        if animate_neon:
            ang = t_now * 1.15
            dx = math.cos(ang) * w * 0.55
            dy = math.sin(ang) * h * 0.65
            ncx, ncy = x + w * 0.5, y + h * 0.5
            gx0, gy0, gx1, gy1 = ncx - dx, ncy - dy, ncx + dx, ncy + dy
            shimmer = 0.5 + 0.5 * math.sin(t_now * 2.1)
        else:
            gx0, gy0, gx1, gy1 = x, y, x + w, y + h
            shimmer = 0.5
        c0 = (min(1.0, s0[0] + 0.24), min(1.0, s0[1] + 0.24), min(1.0, s0[2] + 0.24))
        c1 = (min(1.0, s1[0] + 0.22), min(1.0, s1[1] + 0.22), min(1.0, s1[2] + 0.22))
        c2 = (min(1.0, s2[0] + 0.24), min(1.0, s2[1] + 0.24), min(1.0, s2[2] + 0.24))
        cr.save()
        cr.clip_preserve()
        for lw_in, k_in in ((12.0, 0.08), (8.0, 0.14), (5.0, 0.22), (3.0, 0.30)):
            edge_in = cairo.LinearGradient(gx0, gy0, gx1, gy1)
            edge_in.add_color_stop_rgba(0.0, c0[0], c0[1], c0[2], (0.85 + 0.15 * shimmer) * k_in * alpha)
            edge_in.add_color_stop_rgba(0.35, c1[0], c1[1], c1[2], k_in * alpha)
            edge_in.add_color_stop_rgba(0.7, c2[0], c2[1], c2[2], k_in * alpha)
            edge_in.add_color_stop_rgba(1.0, c0[0], c0[1], c0[2], (0.85 + 0.15 * (1.0 - shimmer)) * k_in * alpha)
            cr.set_source(edge_in)
            cr.set_line_width(lw_in)
            cr.stroke_preserve()
        cr.restore()
        edge = cairo.LinearGradient(gx0, gy0, gx1, gy1)
        edge.add_color_stop_rgba(0.0, c0[0], c0[1], c0[2], 0.96 * alpha)
        edge.add_color_stop_rgba(0.35, c1[0], c1[1], c1[2], 0.99 * alpha)
        edge.add_color_stop_rgba(0.7, c2[0], c2[1], c2[2], 0.98 * alpha)
        edge.add_color_stop_rgba(1.0, c0[0], c0[1], c0[2], 0.95 * alpha)
        cr.set_source(edge)
        cr.set_line_width((1.6 if mini else 1.9) + 0.8 * press_p)
        cr.stroke()
    elif style == "outline":
        edge = cairo.LinearGradient(x, y, x + w, y + h)
        edge.add_color_stop_rgba(0.0, min(1.0, s0[0] + 0.18), min(1.0, s0[1] + 0.18), min(1.0, s0[2] + 0.18), 0.92 * alpha)
        edge.add_color_stop_rgba(1.0, min(1.0, s2[0] + 0.18), min(1.0, s2[1] + 0.18), min(1.0, s2[2] + 0.18), 0.92 * alpha)
        cr.set_source(edge)
        cr.set_line_width((1.4 if mini else 1.6) + 0.6 * press_p)
        cr.stroke()
    elif style == "aurora":
        edge = cairo.LinearGradient(x, y, x + w, y + h)
        edge.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.36 * alpha)
        edge.add_color_stop_rgba(0.5, min(1.0, s1[0] + 0.25), min(1.0, s1[1] + 0.25), min(1.0, s1[2] + 0.25), 0.44 * alpha)
        edge.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.26 * alpha)
        cr.set_source(edge)
        cr.set_line_width((1.1 if mini else 1.2) + 0.6 * press_p)
        cr.stroke()
    elif style == "paper" and settings_anim < 0.25:
        cr.set_source_rgba(0.24, 0.19, 0.14, 0.34 * alpha)
        cr.set_line_width(1.2 + 0.5 * press_p)
        cr.stroke()
    elif style == "kraft" and settings_anim < 0.25:
        cr.set_source_rgba(0.35, 0.24, 0.13, 0.52 * alpha)
        cr.set_line_width(1.3 + 0.5 * press_p)
        cr.set_dash([4.0, 3.0] if mini else [5.0, 4.0])
        cr.stroke()
        cr.set_dash([])
    elif style == "frost" and settings_anim < 0.25:
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.72 * alpha)
        cr.set_line_width(1.3 + 0.5 * press_p)
        cr.stroke()
    elif style == "crt":
        cr.set_source_rgba(0.24, 0.96, 0.50, (0.58 + 0.28 * press_p) * alpha)
        cr.set_line_width(1.4 + 0.6 * press_p)
        cr.stroke()
    elif style == "custom" and settings_anim < 0.25:
        cr.set_source_rgba(c_border[0], c_border[1], c_border[2], (0.62 + 0.24 * press_p) * alpha)
        cr.set_line_width(1.3 + 0.5 * press_p)
        cr.stroke()
    elif style == "minimal":
        cr.set_source_rgba(1.0, 1.0, 1.0, (0.14 + 0.25 * press_p) * alpha)
        cr.set_line_width(0.9 + 0.5 * press_p)
        cr.stroke()
    elif style == "oled":
        cr.set_source_rgba(r_c * 0.35 + 0.65, g_c * 0.35 + 0.65, b_c * 0.35 + 0.65, (0.28 + 0.35 * press_p) * alpha)
        cr.set_line_width(1.0 + 0.6 * press_p)
        cr.stroke()
    else:
        edge_mult = 1.0 + 1.4 * press_p + 1.2 * pop_impulse
        edge = cairo.LinearGradient(x, y, x + w, y + h)
        edge.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, min(0.85, 0.24 * edge_mult) * alpha)
        edge.add_color_stop_rgba(0.5, r_c, g_c, b_c, min(0.95, 0.24 * edge_mult) * alpha)
        edge.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, min(0.75, 0.14 * edge_mult) * alpha)
        cr.set_source(edge)
        cr.set_line_width(1.0 + 0.8 * press_p)
        cr.stroke()


def draw_pango_text(
    cr,
    text: str,
    x: float,
    cy: float,
    font_desc: Pango.FontDescription,
    font_opts: cairo.FontOptions,
    alpha: float,
    color: tuple[float, float, float] = (0.96, 0.97, 1.0),
    align: str = "center",
    max_w: float | None = None,
) -> None:
    layout = PangoCairo.create_layout(cr)
    PangoCairo.context_set_font_options(layout.get_context(), font_opts)
    layout.set_font_description(font_desc)
    if max_w is not None and max_w > 0:
        layout.set_width(int(max_w * Pango.SCALE))
        layout.set_ellipsize(Pango.EllipsizeMode.END)
        if align == "center":
            layout.set_alignment(Pango.Alignment.CENTER)
        elif align == "right":
            layout.set_alignment(Pango.Alignment.RIGHT)
        else:
            layout.set_alignment(Pango.Alignment.LEFT)
    layout.set_text(text, -1)
    _ink, lr = layout.get_pixel_extents()
    cr.set_source_rgba(color[0], color[1], color[2], alpha)
    if max_w is not None and max_w > 0:
        tx = x if align == "left" else (x - max_w if align == "right" else x - max_w * 0.5)
    else:
        tx = x if align == "left" else (x - lr.width if align == "right" else x - lr.width * 0.5)
    cr.move_to(tx, cy - lr.height * 0.5)
    PangoCairo.show_layout(cr, layout)


def draw_glass_panel(
    cr,
    x: float,
    y: float,
    w: float,
    h: float,
    radius: float,
    accent: tuple[float, float, float] | list[float],
    alpha: float,
    *,
    blur_surf=None,
    mon_size: tuple[int, int] = (1920, 1080),
) -> None:
    """Draw a frosted obsidian glass floating panel with soft multi-step shadow."""
    if alpha <= 0.005:
        return
    ar, ag, ab = accent
    for i in range(6):
        pad = 2.0 + i * 2.2
        k = (1.0 - i / 6.0) ** 2
        rounded_rect(cr, x - pad * 0.7, y - pad * 0.35 + 2.0, w + pad * 1.4, h + pad * 1.4, radius + pad * 0.65)
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.095 * k * alpha)
        cr.fill()

    rounded_rect(cr, x, y, w, h, radius)
    if blur_surf is not None:
        cr.save()
        cr.clip_preserve()
        bw = max(1, blur_surf.get_width())
        bh = max(1, blur_surf.get_height())
        mw = max(1, int(mon_size[0]))
        mh = max(1, int(mon_size[1]))
        cr.save()
        cr.scale(mw / bw, mh / bh)
        cr.set_source_surface(blur_surf, 0.0, 0.0)
        src = cr.get_source()
        src.set_extend(cairo.EXTEND_PAD)
        src.set_filter(cairo.FILTER_BILINEAR)
        cr.paint_with_alpha(alpha)
        cr.restore()
        cr.set_source_rgba(0.045, 0.052, 0.085, 0.79 * alpha)
        cr.paint()
        cr.restore()
    else:
        cr.set_source_rgba(0.05, 0.06, 0.10, 0.92 * alpha)
        cr.fill_preserve()

    cr.save()
    cr.clip_preserve()
    amb = cairo.RadialGradient(x + w * 0.16, y + h * 0.12, 4.0, x + w * 0.16, y + h * 0.12, max(w, h) * 0.78)
    amb.add_color_stop_rgba(0.0, ar, ag, ab, 0.11 * alpha)
    amb.add_color_stop_rgba(1.0, ar, ag, ab, 0.0)
    cr.set_source(amb)
    cr.paint()
    sheen = cairo.LinearGradient(x, y, x, y + min(54.0, h * 0.45))
    sheen.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.075 * alpha)
    sheen.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
    cr.set_source(sheen)
    cr.paint()
    cr.restore()

    rounded_rect(cr, x, y, w, h, radius)
    cr.set_source_rgba(1.0, 1.0, 1.0, 0.16 * alpha)
    cr.set_line_width(1.0)
    cr.stroke()


def draw_ui_icon(
    cr,
    kind: str,
    cx: float,
    cy: float,
    alpha: float,
    color: tuple[float, float, float] | list[float] = (0.96, 0.97, 1.0),
    size: float = 12.0,
) -> None:
    """Draw crisp monochrome vector icons matching the pill iconography."""
    if alpha <= 0.01:
        return
    r, g, b = color
    cr.save()
    cr.translate(cx, cy)
    sc = size / 12.0
    cr.scale(sc, sc)
    cr.set_source_rgba(r, g, b, alpha)
    cr.set_line_width(1.4)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)

    if kind in ("undo", "redo"):
        sgn = -1.0 if kind == "undo" else 1.0
        if kind == "undo":
            cr.arc(0.5, 0.8, 4.4, math.pi * 1.15, math.pi * 2.35)
        else:
            cr.arc(-0.5, 0.8, 4.4, math.pi * 0.65, math.pi * 1.85)
        cr.stroke()
        tip_x = sgn * 3.8
        tip_y = -2.2
        cr.move_to(tip_x, tip_y - 2.4)
        cr.line_to(tip_x, tip_y + 0.5)
        cr.line_to(tip_x - sgn * 2.8, tip_y + 0.5)
        cr.stroke()
    elif kind == "update":
        for a0, a1 in ((0.35, math.pi - 0.15), (math.pi + 0.35, 2.0 * math.pi - 0.15)):
            cr.new_sub_path()
            cr.arc(0.0, 0.0, 4.5, a0, a1)
            cr.stroke()
            tx, ty = math.cos(a1) * 4.5, math.sin(a1) * 4.5
            cr.move_to(math.cos(a1) * 2.4, math.sin(a1) * 2.4)
            cr.line_to(tx, ty)
            cr.line_to(math.cos(a1 - 0.42) * 6.0, math.sin(a1 - 0.42) * 6.0)
            cr.stroke()
    elif kind == "rename":
        cr.move_to(-4.2, 4.2)
        cr.line_to(-3.2, 1.4)
        cr.line_to(2.4, -4.2)
        cr.line_to(4.2, -2.4)
        cr.line_to(-1.4, 3.2)
        cr.close_path()
        cr.stroke()
    elif kind == "export":
        cr.move_to(0.2, -3.5)
        cr.line_to(-3.6, -3.5)
        cr.line_to(-3.6, 3.6)
        cr.line_to(3.5, 3.6)
        cr.line_to(3.5, -0.2)
        cr.stroke()
        cr.move_to(-0.6, 0.6)
        cr.line_to(4.2, -4.2)
        cr.stroke()
        cr.move_to(1.2, -4.2)
        cr.line_to(4.2, -4.2)
        cr.line_to(4.2, -1.2)
        cr.stroke()
    elif kind == "close":
        cr.move_to(-3.4, -3.4)
        cr.line_to(3.4, 3.4)
        cr.move_to(3.4, -3.4)
        cr.line_to(-3.4, 3.4)
        cr.stroke()
    cr.restore()


def draw_ui_chip(
    cr,
    x: float,
    y: float,
    w: float,
    h: float,
    label: str,
    active: bool,
    hov_a: float,
    act_a: float,
    accent: tuple[float, float, float] | list[float],
    alpha: float,
    font_desc: Pango.FontDescription,
    font_opts: cairo.FontOptions,
    is_accent: bool = False,
    enabled: bool = True,
    icon_kind: str | None = None,
) -> None:
    ar, ag, ab = accent
    eff_a = alpha * (1.0 if enabled else 0.36)
    h_eff = hov_a if enabled else 0.0
    rounded_rect(cr, x, y, w, h, 8.0)
    if is_accent:
        cr.set_source_rgba(ar, ag, ab, (0.28 + 0.14 * h_eff) * eff_a)
    else:
        cr.set_source_rgba(
            1.0 + (ar - 1.0) * act_a,
            1.0 + (ag - 1.0) * act_a,
            1.0 + (ab - 1.0) * act_a,
            ((0.065 + 0.08 * h_eff) + (0.16 + 0.05 * h_eff) * act_a) * eff_a,
        )
    cr.fill_preserve()
    stroke_a = (0.36 * act_a + 0.18 * h_eff + (0.42 if is_accent else 0.0)) * eff_a
    if stroke_a > 0.02:
        cr.set_source_rgba(
            ar if (act_a > 0.3 or is_accent) else 1.0,
            ag if (act_a > 0.3 or is_accent) else 1.0,
            ab if (act_a > 0.3 or is_accent) else 1.0,
            stroke_a,
        )
        cr.set_line_width(1.0)
        cr.stroke()
    else:
        cr.new_path()

    fg_a = (0.74 + 0.24 * max(act_a, h_eff, 1.0 if is_accent else 0.0)) * eff_a
    if icon_kind:
        draw_ui_icon(cr, icon_kind, x + w * 0.5, y + h * 0.5, fg_a)
    else:
        draw_pango_text(
            cr,
            label,
            x + w * 0.5,
            y + h * 0.5,
            font_desc,
            font_opts,
            fg_a,
            max_w=max(10.0, w - 8.0),
        )


def draw_ui_slider(
    cr,
    x0: float,
    y: float,
    inner_w: float,
    bar_w: float,
    val_w: float,
    key: str,
    label: str,
    val: float,
    frac: float,
    fmt: Callable[[float], str],
    hov_a: float,
    accent: tuple[float, float, float] | list[float],
    alpha: float,
    font_desc: Pango.FontDescription,
    font_opts: cairo.FontOptions,
) -> tuple[float, float]:
    """Draw a horizontal slider row and return (bar_x, bar_w)."""
    ar, ag, ab = accent
    bar_x = x0 + inner_w - bar_w - val_w
    by = y + 9.0

    draw_pango_text(cr, label, x0, y + 11.0, font_desc, font_opts, (0.80 + 0.14 * hov_a) * alpha, align="left", max_w=max(60.0, bar_x - x0 - 8.0))
    draw_pango_text(cr, fmt(val), x0 + inner_w, y + 11.0, font_desc, font_opts, (0.80 + 0.16 * hov_a) * alpha, color=(ar, ag, ab), align="right", max_w=val_w)

    if key in ("pill_custom_hue", "pill_border_hue", "eq_custom_hue"):
        rain = cairo.LinearGradient(bar_x, 0, bar_x + bar_w, 0)
        for s in (0.0, 0.17, 0.33, 0.50, 0.67, 0.83, 1.0):
            rr, gg, bb = colorsys.hls_to_rgb(s, 0.55, 0.82)
            rain.add_color_stop_rgba(s, rr, gg, bb, 0.92 * alpha)
        rounded_rect(cr, bar_x, by - 1.0, bar_w, 6.0, 3.0)
        cr.set_source(rain)
        cr.fill()
    else:
        rounded_rect(cr, bar_x, by, bar_w, 4.0, 2.0)
        cr.set_source_rgba(1.0, 1.0, 1.0, (0.13 + 0.08 * hov_a) * alpha)
        cr.fill()
        if frac > 0.005:
            rounded_rect(cr, bar_x, by, max(4.0, bar_w * frac), 4.0, 2.0)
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
    cr.fill_preserve()
    cr.set_source_rgba(0.04, 0.05, 0.08, 0.35 * alpha)
    cr.set_line_width(0.8)
    cr.stroke()
    return bar_x, bar_w


def ensure_seg_state(
    seg_state: dict[str, dict[str, float | None]],
    key: str,
    target_idx: float,
) -> dict[str, float | None]:
    st = seg_state.get(key)
    if st is None:
        st = {"pos": float(target_idx), "vel": 0.0, "press": 0.0, "target": float(target_idx), "drag_pos": None}
        seg_state[key] = st
    else:
        st["target"] = float(target_idx)
    return st


def get_seg_anim(
    seg_state: dict[str, dict[str, float | None]],
    key: str,
    target_idx: float,
) -> tuple[float, float, float]:
    st = ensure_seg_state(seg_state, key, target_idx)
    return float(st["pos"] or 0.0), float(st["vel"] or 0.0), float(st["press"] or 0.0)


def step_seg_springs(
    seg_state: dict[str, dict[str, float | None]],
    active_drag_kind: str | None,
    dt: float,
) -> bool:
    changed = False
    for seg_k, st in seg_state.items():
        is_drag = (active_drag_kind == seg_k) and (st["drag_pos"] is not None)
        tgt_p = float(st["drag_pos"] if is_drag else (st["target"] or 0.0))
        cur_p = float(st["pos"] or 0.0)
        vel_p = float(st["vel"] or 0.0)
        stiff, damp = (440.0, 30.0) if is_drag else (280.0, 18.0)
        if abs(tgt_p - cur_p) > 0.001 or abs(vel_p) > 0.005:
            vel_p += (-stiff * (cur_p - tgt_p) - damp * vel_p) * dt
            cur_p += vel_p * dt
            st["pos"] = cur_p
            st["vel"] = vel_p
            changed = True
        else:
            st["pos"] = tgt_p
            st["vel"] = 0.0
        tgt_pr = 1.0 if active_drag_kind == seg_k else 0.0
        cur_pr = float(st["press"] or 0.0)
        if abs(tgt_pr - cur_pr) > 0.004:
            st["press"] = cur_pr + (tgt_pr - cur_pr) * (0.30 if tgt_pr > cur_pr else 0.22)
            changed = True
        else:
            st["press"] = tgt_pr
    return changed


def compute_seg_drag(
    hitboxes: list,
    seg_state: dict[str, dict[str, float | None]],
    kind: str,
    x: float,
):
    items = [(rect, payload) for k, rect, payload in hitboxes if k == kind]
    if not items:
        return None
    if len(items) >= 2:
        x0 = items[0][0][0] + items[0][0][2] * 0.5
        x1 = items[-1][0][0] + items[-1][0][2] * 0.5
        raw_f = ((x - x0) / max(1.0, x1 - x0)) * (len(items) - 1)
        max_i = float(len(items) - 1)
        if raw_f < 0.0:
            drag_pos = -0.08 * math.tanh(-raw_f / 0.35)
        elif raw_f > max_i:
            drag_pos = max_i + 0.08 * math.tanh((raw_f - max_i) / 0.35)
        else:
            drag_pos = raw_f
        st = ensure_seg_state(seg_state, kind, max(0.0, min(max_i, round(raw_f))))
        st["drag_pos"] = drag_pos
    for rect, payload in items:
        rx, _ry, rw, _rh = rect
        if rx <= x <= rx + rw:
            return payload
    if x < items[0][0][0]:
        return items[0][1]
    if x > items[-1][0][0] + items[-1][0][2]:
        return items[-1][1]
    return min(items, key=lambda it: abs((it[0][0] + it[0][2] * 0.5) - x))[1]


def draw_liquid_segmented_control(
    cr,
    x0: float,
    y: float,
    inner_w: float,
    items,
    active_val,
    pos: float,
    vel: float,
    press_t: float,
    accent: tuple[float, float, float] | list[float],
    gap: float,
    alpha: float,
    draw_label: Callable[[float, float, float, float, str, float], None],
    hover_check: Callable[[str], bool] | None = None,
    hitbox_out: list | None = None,
    hit_kind: str = "",
    height: float = 24.0,
    radius: float = 10.0,
) -> None:
    """Draw an iOS Liquid Glass segmented control with track, stretch, lift, and labels."""
    r_c, g_c, b_c = accent
    n = max(1, len(items))
    cw = (inner_w - gap * (n - 1)) / n

    # Unified recessed capsule rail
    cr.set_source_rgba(0.02, 0.03, 0.06, 0.34 * alpha)
    rounded_rect(cr, x0 - 2.0, y - 2.0, inner_w + 4.0, height + 4.0, radius + 2.0)
    cr.fill()
    cr.set_source_rgba(1.0, 1.0, 1.0, 0.07 * alpha)
    cr.set_line_width(1.0)
    rounded_rect(cr, x0 - 2.0, y - 2.0, inner_w + 4.0, height + 4.0, radius + 2.0)
    cr.stroke()

    # Floating Liquid Glass capsule with hold inflation + velocity stretch
    v_norm = max(-1.0, min(1.0, vel / 18.0))
    stretch_w = abs(v_norm) * 9.0 + press_t * 5.0
    lift_h = press_t * 3.4 - abs(v_norm) * 1.4
    ind_x = x0 + pos * (cw + gap)
    ix = ind_x - stretch_w * 0.5 - v_norm * 3.0
    iw = max(14.0, cw + stretch_w)
    lim_l = x0 - 1.5
    lim_r = x0 + inner_w + 1.5
    if ix < lim_l:
        over = lim_l - ix
        ix = lim_l
        iw = max(14.0, iw - over * 0.65)
    elif ix + iw > lim_r:
        over = (ix + iw) - lim_r
        iw = max(14.0, iw - over * 0.65)
        ix = lim_r - iw
    iy = y - lift_h * 0.5
    ih = max(14.0, height + lift_h)
    ir = min(ih * 0.5, radius + 2.5 * press_t)

    if press_t > 0.02 or abs(vel) > 0.2:
        sh_a = min(1.0, press_t + abs(v_norm) * 0.45)
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.22 * sh_a * alpha)
        rounded_rect(cr, ix - 1.0, iy + 1.5, iw + 2.0, ih + 1.5, ir + 1.0)
        cr.fill()

    glass = cairo.LinearGradient(ix, iy, ix, iy + ih)
    glass.add_color_stop_rgba(0.0, min(1.0, r_c * 0.55 + 0.45), min(1.0, g_c * 0.55 + 0.45), min(1.0, b_c * 0.55 + 0.45), (0.30 + 0.16 * press_t) * alpha)
    glass.add_color_stop_rgba(0.5, r_c, g_c, b_c, (0.22 + 0.14 * press_t) * alpha)
    glass.add_color_stop_rgba(1.0, r_c * 0.85, g_c * 0.85, b_c * 0.85, (0.18 + 0.10 * press_t) * alpha)
    cr.set_source(glass)
    rounded_rect(cr, ix, iy, iw, ih, ir)
    cr.fill()

    rim = cairo.LinearGradient(ix, iy, ix, iy + ih)
    rim.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, (0.44 + 0.36 * press_t) * alpha)
    rim.add_color_stop_rgba(0.6, 1.0, 1.0, 1.0, (0.14 + 0.14 * press_t) * alpha)
    rim.add_color_stop_rgba(1.0, r_c * 0.5 + 0.5, g_c * 0.5 + 0.5, b_c * 0.5 + 0.5, (0.26 + 0.20 * press_t) * alpha)
    cr.set_source(rim)
    cr.set_line_width(1.05 + 0.45 * press_t)
    rounded_rect(cr, ix, iy, iw, ih, ir)
    cr.stroke()

    for ti, (tkey, tlabel) in enumerate(items):
        tx = x0 + ti * (cw + gap)
        active_t = max(0.0, 1.0 - abs(pos - ti))
        is_hov = hover_check(str(tkey)) if hover_check is not None else False
        if is_hov and active_t < 0.5 and press_t < 0.1:
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.06 * alpha)
            rounded_rect(cr, tx, y, cw, height, radius)
            cr.fill()
        draw_label(tx + cw * 0.5, y + height * 0.5, cw - 4.0, (0.56 + 0.42 * active_t) * alpha, tlabel, 1.0 + 0.03 * active_t * press_t)
        if hitbox_out is not None:
            hitbox_out.append((hit_kind, (tx, y - 2.0, cw, height + 4.0), tkey))
