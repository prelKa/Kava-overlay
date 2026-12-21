from __future__ import annotations

import math
import time

import cairo

from .config import APP_SETTINGS, TRANSITION_MS, ease_in_out_cubic


def _ease_out_quart(t: float) -> float:
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    u = 1.0 - t
    return 1.0 - u * u * u * u


def _ease_in_out_quart(t: float) -> float:
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    if t < 0.5:
        return 8.0 * t * t * t * t
    u = -2.0 * t + 2.0
    return 1.0 - (u * u * u * u) * 0.5


def _paint_surface(cr, surf, alpha: float = 1.0) -> None:
    cr.set_source_surface(surf, 0, 0)
    src = cr.get_source()
    src.set_extend(cairo.EXTEND_PAD)
    src.set_filter(cairo.FILTER_FAST)
    if alpha >= 0.999:
        cr.paint()
    elif alpha > 0.001:
        cr.paint_with_alpha(alpha)


def _draw_parallax_h(cr, width, height, old_surf, new_surf, mode, p, raw_t) -> None:
    d = 1.0 if mode == "parallax_left" else -1.0
    cr.save()
    cr.translate(width * 0.5 - d * p * width * 0.14, height * 0.5)
    cr.scale(1.0 - 0.035 * p, 1.0 - 0.035 * p)
    cr.translate(-width * 0.5, -height * 0.5)
    _paint_surface(cr, old_surf)
    cr.set_source_rgba(0.0, 0.0, 0.0, 0.34 * p)
    cr.paint()
    cr.restore()

    edge_x = (width * (1.0 - p)) if d > 0 else (width * p)
    cr.save()
    cr.rectangle(edge_x if d > 0 else 0, 0, (width - edge_x) if d > 0 else edge_x, height)
    cr.clip()
    cr.translate(width * 0.5 + d * (1.0 - p) * width * 0.15, height * 0.5)
    cr.scale(1.035 - 0.035 * p, 1.035 - 0.035 * p)
    cr.translate(-width * 0.5, -height * 0.5)
    _paint_surface(cr, new_surf)
    cr.restore()

    sh_a = math.sin(raw_t * math.pi)
    if sh_a > 0.01:
        sh_w = 56.0
        x0, x1 = (edge_x - d * sh_w, edge_x)
        cr.save()
        cr.rectangle(min(x0, x1), 0, sh_w, height)
        cr.clip()
        sh = cairo.LinearGradient(x0, 0, x1, 0)
        sh.add_color_stop_rgba(0.0, 0.0, 0.0, 0.0, 0.0)
        sh.add_color_stop_rgba(1.0, 0.0, 0.0, 0.0, 0.44 * sh_a)
        cr.set_source(sh)
        cr.paint()
        cr.restore()

        cr.save()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.28 * sh_a)
        cr.set_line_width(1.5)
        cr.move_to(edge_x + d * 0.5, 0)
        cr.line_to(edge_x + d * 0.5, height)
        cr.stroke()
        cr.restore()


def _draw_parallax_v(cr, width, height, old_surf, new_surf, vdir, p, raw_t) -> None:
    cr.save()
    cr.translate(width * 0.5, height * 0.5 - vdir * p * height * 0.12)
    cr.scale(1.0 - 0.035 * p, 1.0 - 0.035 * p)
    cr.translate(-width * 0.5, -height * 0.5)
    _paint_surface(cr, old_surf)
    cr.set_source_rgba(0.0, 0.0, 0.0, 0.34 * p)
    cr.paint()
    cr.restore()

    edge_y = (height * (1.0 - p)) if vdir > 0 else (height * p)
    cr.save()
    cr.rectangle(0, edge_y if vdir > 0 else 0, width, (height - edge_y) if vdir > 0 else edge_y)
    cr.clip()
    cr.translate(width * 0.5, height * 0.5 + vdir * (1.0 - p) * height * 0.13)
    cr.scale(1.035 - 0.035 * p, 1.035 - 0.035 * p)
    cr.translate(-width * 0.5, -height * 0.5)
    _paint_surface(cr, new_surf)
    cr.restore()

    sh_a = math.sin(raw_t * math.pi)
    if sh_a > 0.01:
        sh_h = 48.0
        y0, y1 = (edge_y - vdir * sh_h, edge_y)
        cr.save()
        cr.rectangle(0, min(y0, y1), width, sh_h)
        cr.clip()
        sh = cairo.LinearGradient(0, y0, 0, y1)
        sh.add_color_stop_rgba(0.0, 0.0, 0.0, 0.0, 0.0)
        sh.add_color_stop_rgba(1.0, 0.0, 0.0, 0.0, 0.44 * sh_a)
        cr.set_source(sh)
        cr.paint()
        cr.restore()

        cr.save()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.28 * sh_a)
        cr.set_line_width(1.5)
        cr.move_to(0, edge_y + vdir * 0.5)
        cr.line_to(width, edge_y + vdir * 0.5)
        cr.stroke()
        cr.restore()


def _draw_p3(cr, width, height, old_surf, new_surf, accent_rgb, hdir, p, raw_t) -> None:
    rc, gc, bc = accent_rgb
    skew = height * 0.30 * hdir
    start_x = 0.0 if hdir > 0 else float(width)
    end_x = float(width) if hdir > 0 else 0.0
    span = width + abs(skew) * 2.2
    cut_x = (-abs(skew) + span * p) if hdir > 0 else (width + abs(skew) - span * p)
    poly = [(start_x, 0.0), (cut_x, 0.0), (cut_x - skew, float(height)), (start_x, float(height))]

    # Clip old wallpaper to the uncovered side so hidden pixels aren't scaled/painted
    cr.save()
    cr.move_to(cut_x, 0.0)
    cr.line_to(end_x, 0.0)
    cr.line_to(end_x, float(height))
    cr.line_to(cut_x - skew, float(height))
    cr.close_path()
    cr.clip()
    cr.translate(width * 0.5 - hdir * p * 30.0, height * 0.5)
    cr.scale(1.0 - 0.025 * p, 1.0 - 0.025 * p)
    cr.translate(-width * 0.5, -height * 0.5)
    _paint_surface(cr, old_surf)
    cr.set_source_rgba(0.02, 0.05, 0.12, 0.30 * p)
    cr.paint()
    cr.restore()

    cr.save()
    cr.move_to(*poly[0])
    for pt in poly[1:]:
        cr.line_to(*pt)
    cr.close_path()
    cr.clip()
    sc = 1.04 - 0.04 * p
    cr.translate(width * 0.5 + hdir * (1.0 - p) * 28.0, height * 0.5)
    cr.scale(sc, sc)
    cr.translate(-width * 0.5, -height * 0.5)
    _paint_surface(cr, new_surf)
    cr.restore()

    edge_a = math.sin(raw_t * math.pi)
    if edge_a > 0.01:
        ice_r = min(1.0, rc * 0.35 + 0.30)
        ice_g = min(1.0, gc * 0.35 + 0.58)
        ice_b = min(1.0, bc * 0.25 + 0.75)

        shard_w = 88.0 * hdir * edge_a
        shard_back = 24.0 * hdir * edge_a
        # Normal perpendicular to the diagonal blade (dx=-skew, dy=height) -> (height, skew)
        n_len = math.hypot(float(height), skew) or 1.0
        nx = (float(height) / n_len) * hdir
        ny = (skew / n_len) * hdir
        # Cast glow ahead of the diagonal edge on old wallpaper
        cr.save()
        sh_g = cairo.LinearGradient(cut_x, 0.0, cut_x + nx * abs(shard_w), ny * abs(shard_w))
        sh_g.add_color_stop_rgba(0.0, ice_r, ice_g, ice_b, 0.34 * edge_a)
        sh_g.add_color_stop_rgba(0.42, ice_r, ice_g, ice_b, 0.14 * edge_a)
        sh_g.add_color_stop_rgba(1.0, 0.0, 0.0, 0.0, 0.0)
        cr.move_to(cut_x, 0.0)
        cr.line_to(cut_x + shard_w, 0.0)
        cr.line_to(cut_x + shard_w - skew, float(height))
        cr.line_to(cut_x - skew, float(height))
        cr.close_path()
        cr.set_source(sh_g)
        cr.fill()
        cr.restore()

        # Subtle trailing inner glass sheen on new wallpaper
        cr.save()
        in_g = cairo.LinearGradient(cut_x - nx * abs(shard_back), -ny * abs(shard_back), cut_x, 0.0)
        in_g.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.0)
        in_g.add_color_stop_rgba(1.0, 0.85, 0.97, 1.0, 0.22 * edge_a)
        cr.move_to(cut_x - shard_back, 0.0)
        cr.line_to(cut_x, 0.0)
        cr.line_to(cut_x - skew, float(height))
        cr.line_to(cut_x - shard_back - skew, float(height))
        cr.close_path()
        cr.set_source(in_g)
        cr.fill()
        cr.restore()

        # Multi-pass glowing diagonal blade
        cr.save()
        for rgba, lw in (
            ((ice_r, ice_g, ice_b, 0.28 * edge_a), 14.0),
            ((0.72, 0.95, 1.0, 0.72 * edge_a), 4.0),
            ((1.0, 1.0, 1.0, 0.92 * edge_a), 1.4),
        ):
            cr.set_source_rgba(*rgba)
            cr.set_line_width(lw)
            cr.move_to(cut_x, 0.0)
            cr.line_to(cut_x - skew, float(height))
            cr.stroke()
        cr.restore()


def _draw_p5(cr, width, height, old_surf, new_surf, accent_rgb, ang, p, raw_t) -> None:
    diag = math.hypot(width, height)
    band = diag * 0.56 * p
    cx_m, cy_m = width * 0.5, height * 0.5

    # Reveal new wallpaper first inside the clean unscaled diagonal band
    cr.save()
    cr.translate(cx_m, cy_m)
    cr.rotate(ang)
    cr.rectangle(-diag, -band, diag * 2.0, band * 2.0)
    cr.clip()
    cr.rotate(-ang)
    sc = 1.05 - 0.05 * p
    cr.scale(sc, sc)
    cr.translate(-cx_m, -cy_m)
    _paint_surface(cr, new_surf)
    cr.restore()

    # Old wallpaper physically splits into two halves sliding away from the cut
    sep = band
    if sep < 0.5:
        _paint_surface(cr, old_surf)
    else:
        for side in (-1.0, 1.0):
            cr.save()
            cr.translate(cx_m, cy_m)
            cr.rotate(ang)
            if side < 0:
                cr.rectangle(-diag, -diag - sep, diag * 2.0, diag)
            else:
                cr.rectangle(-diag, sep, diag * 2.0, diag)
            cr.clip()
            cr.translate(0.0, side * sep * 0.55)
            cr.rotate(-ang)
            cr.translate(-cx_m, -cy_m)
            _paint_surface(cr, old_surf)
            cr.set_source_rgba(0.0, 0.0, 0.0, 0.24 * p)
            cr.paint()
            cr.restore()

    edge_a = math.sin(raw_t * math.pi)
    if edge_a > 0.01:
        rc, gc, bc = accent_rgb
        sat = max(rc, gc, bc) - min(rc, gc, bc)
        if sat < 0.14 or max(rc, gc, bc) < 0.35:
            ar, ag, ab = 1.0, 0.16, 0.24
        else:
            ar = min(1.0, rc * 1.18 + 0.08)
            ag = min(1.0, gc * 1.08 + 0.02)
            ab = min(1.0, bc * 1.12 + 0.04)

        cr.save()
        cr.translate(cx_m, cy_m)
        cr.rotate(ang)
        for y_line in (-band, band):
            sgn = -1.0 if y_line < 0 else 1.0
            for rgba, lw, y_off in (
                ((ar, ag, ab, 0.24 * edge_a), 20.0, 0.0),
                ((0.04, 0.04, 0.06, 0.88 * edge_a), 10.5, 0.0),
                ((ar, ag, ab, 0.94 * edge_a), 4.6, 0.0),
                ((1.0, 1.0, 1.0, 0.82 * edge_a), 1.4, -sgn * 2.2),
            ):
                cr.set_source_rgba(*rgba)
                cr.set_line_width(lw)
                cr.move_to(-diag, y_line + y_off)
                cr.line_to(diag, y_line + y_off)
                cr.stroke()
        cr.restore()


def draw_wallpaper_transition(
    cr,
    width: int,
    height: int,
    old_surf,
    new_surf,
    trans_start: float,
    trans_mode: str,
    trans_dir: float,
    trans_angle: float,
    accent_rgb,
) -> None:
    trans_ms = max(120.0, float(APP_SETTINGS.get("wp_trans_ms", TRANSITION_MS)))
    raw_t = max(0.0, min(1.0, (time.monotonic() - trans_start) * 1000.0 / trans_ms))
    p = _ease_out_quart(raw_t)
    fade = ease_in_out_cubic(raw_t)
    cut_p = _ease_in_out_quart(raw_t)

    if old_surf is None or trans_mode == "fade":
        cr.save()
        if old_surf is not None:
            old_sc = 1.0 - 0.015 * p
            cr.translate(width * 0.5, height * 0.5)
            cr.scale(old_sc, old_sc)
            cr.translate(-width * 0.5, -height * 0.5)
            _paint_surface(cr, old_surf, 1.0 - fade)
        cr.restore()

        cr.save()
        sc = (1.018 - 0.018 * p) if old_surf is not None else 1.0
        cr.translate(width * 0.5, height * 0.5)
        cr.scale(sc, sc)
        cr.translate(-width * 0.5, -height * 0.5)
        _paint_surface(cr, new_surf, fade)
        cr.restore()
        return

    if trans_mode in ("parallax_left", "parallax_right"):
        _draw_parallax_h(cr, width, height, old_surf, new_surf, trans_mode, cut_p, raw_t)
    elif trans_mode == "parallax_up":
        _draw_parallax_v(cr, width, height, old_surf, new_surf, trans_dir, cut_p, raw_t)
    elif trans_mode == "p3_wipe":
        _draw_p3(cr, width, height, old_surf, new_surf, accent_rgb, trans_dir, cut_p, raw_t)
    elif trans_mode == "p5_cut":
        _draw_p5(cr, width, height, old_surf, new_surf, accent_rgb, trans_angle, cut_p, raw_t)
    else:
        cr.save()
        cr.translate(width * 0.5, height * 0.5)
        cr.scale(1.0 - 0.065 * p, 1.0 - 0.065 * p)
        cr.translate(-width * 0.5, -height * 0.5)
        _paint_surface(cr, old_surf)
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.28 * math.sin(raw_t * math.pi))
        cr.paint()
        cr.restore()

        cr.save()
        cr.translate(width * 0.5, height * 0.5)
        cr.scale(1.07 - 0.07 * p, 1.07 - 0.07 * p)
        cr.translate(-width * 0.5, -height * 0.5)
        _paint_surface(cr, new_surf, fade)
        cr.restore()
