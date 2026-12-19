from __future__ import annotations

import math
import time

import cairo

from .config import APP_SETTINGS, TRANSITION_MS, ease_in_out_cubic, ease_out_expo


def _draw_parallax_h(cr, width, height, old_surf, new_surf, mode, p, raw_t) -> None:
    d = 1.0 if mode == "parallax_left" else -1.0
    cr.save()
    cr.translate(width * 0.5 - d * p * width * 0.14, height * 0.5)
    cr.scale(1.0 - 0.03 * p, 1.0 - 0.03 * p)
    cr.translate(-width * 0.5, -height * 0.5)
    cr.set_source_surface(old_surf, 0, 0)
    cr.get_source().set_extend(cairo.EXTEND_PAD)
    cr.paint()
    cr.set_source_rgba(0, 0, 0, 0.32 * p)
    cr.paint()
    cr.restore()

    edge_x = (width * (1.0 - p)) if d > 0 else (width * p)
    cr.save()
    cr.rectangle(edge_x if d > 0 else 0, 0, (width - edge_x) if d > 0 else edge_x, height)
    cr.clip()
    cr.translate(width * 0.5 + d * (1.0 - p) * width * 0.16, height * 0.5)
    cr.scale(1.035 - 0.035 * p, 1.035 - 0.035 * p)
    cr.translate(-width * 0.5, -height * 0.5)
    cr.set_source_surface(new_surf, 0, 0)
    cr.get_source().set_extend(cairo.EXTEND_PAD)
    cr.paint()
    cr.restore()

    sh_a = math.sin(raw_t * math.pi) * 0.35
    if sh_a > 0.01:
        sh = cairo.LinearGradient(edge_x - d * 36.0, 0, edge_x, 0)
        sh.add_color_stop_rgba(0.0, 0.0, 0.0, 0.0, 0.0)
        sh.add_color_stop_rgba(1.0, 0.0, 0.0, 0.0, sh_a)
        cr.set_source(sh)
        cr.paint()


def _draw_parallax_v(cr, width, height, old_surf, new_surf, vdir, p, raw_t) -> None:
    cr.save()
    cr.translate(width * 0.5, height * 0.5 - vdir * p * height * 0.12)
    cr.scale(1.0 - 0.03 * p, 1.0 - 0.03 * p)
    cr.translate(-width * 0.5, -height * 0.5)
    cr.set_source_surface(old_surf, 0, 0)
    cr.get_source().set_extend(cairo.EXTEND_PAD)
    cr.paint()
    cr.set_source_rgba(0, 0, 0, 0.32 * p)
    cr.paint()
    cr.restore()

    edge_y = (height * (1.0 - p)) if vdir > 0 else (height * p)
    cr.save()
    cr.rectangle(0, edge_y if vdir > 0 else 0, width, (height - edge_y) if vdir > 0 else edge_y)
    cr.clip()
    cr.translate(width * 0.5, height * 0.5 + vdir * (1.0 - p) * height * 0.14)
    cr.scale(1.035 - 0.035 * p, 1.035 - 0.035 * p)
    cr.translate(-width * 0.5, -height * 0.5)
    cr.set_source_surface(new_surf, 0, 0)
    cr.get_source().set_extend(cairo.EXTEND_PAD)
    cr.paint()
    cr.restore()

    sh_a = math.sin(raw_t * math.pi) * 0.35
    if sh_a > 0.01:
        sh = cairo.LinearGradient(0, edge_y - vdir * 32.0, 0, edge_y)
        sh.add_color_stop_rgba(0.0, 0.0, 0.0, 0.0, 0.0)
        sh.add_color_stop_rgba(1.0, 0.0, 0.0, 0.0, sh_a)
        cr.set_source(sh)
        cr.paint()


def _draw_p3(cr, width, height, old_surf, new_surf, accent_rgb, hdir, p, raw_t) -> None:
    cr.save()
    cr.set_source_surface(old_surf, 0, 0)
    cr.paint()
    cr.restore()

    skew = height * 0.30 * hdir
    start_x = 0 if hdir > 0 else width
    cut_x = (
        (-abs(skew) + (width + abs(skew) * 2.4) * p)
        if hdir > 0
        else (width + abs(skew) - (width + abs(skew) * 2.4) * p)
    )
    shard_x = cut_x + (70.0 * hdir * math.sin(raw_t * math.pi))
    poly = [(start_x, 0), (cut_x, 0), (cut_x - skew, height), (start_x, height)]
    shard = [(cut_x, 0), (shard_x, 0), (shard_x - skew, height), (cut_x - skew, height)]

    cr.save()
    cr.new_sub_path()
    cr.move_to(*poly[0])
    for pt in poly[1:]:
        cr.line_to(*pt)
    cr.close_path()
    cr.clip()
    sc = 1.035 - 0.035 * p
    cr.translate(width * 0.5 + hdir * (1.0 - p) * 32.0, height * 0.5)
    cr.scale(sc, sc)
    cr.translate(-width * 0.5, -height * 0.5)
    cr.set_source_surface(new_surf, 0, 0)
    cr.get_source().set_extend(cairo.EXTEND_PAD)
    cr.paint()
    cr.restore()

    edge_a = math.sin(raw_t * math.pi)
    if edge_a > 0.01:
        rc, gc, bc = accent_rgb
        cr.save()
        cr.new_sub_path()
        cr.move_to(*shard[0])
        for pt in shard[1:]:
            cr.line_to(*pt)
        cr.close_path()
        cr.set_source_rgba(min(1.0, rc * 0.4 + 0.25), min(1.0, gc * 0.4 + 0.55), 1.0, 0.22 * edge_a)
        cr.fill()
        cr.set_source_rgba(0.75, 0.96, 1.0, 0.80 * edge_a)
        cr.set_line_width(3.5)
        cr.move_to(cut_x, 0)
        cr.line_to(cut_x - skew, height)
        cr.stroke()
        cr.restore()


def _draw_p5(cr, width, height, old_surf, new_surf, ang, p, raw_t) -> None:
    cr.save()
    cr.set_source_surface(old_surf, 0, 0)
    cr.paint()
    cr.restore()

    diag = math.hypot(width, height)
    band = diag * 0.58 * p
    cx_m, cy_m = width * 0.5, height * 0.5
    cr.save()
    cr.translate(cx_m, cy_m)
    cr.rotate(ang)
    cr.rectangle(-diag, -band, diag * 2.0, band * 2.0)
    cr.rotate(-ang)
    sc = 1.045 - 0.045 * p
    cr.scale(sc, sc)
    cr.translate(-cx_m, -cy_m)
    cr.clip()
    cr.set_source_surface(new_surf, 0, 0)
    cr.get_source().set_extend(cairo.EXTEND_PAD)
    cr.paint()
    cr.restore()

    edge_a = math.sin(raw_t * math.pi)
    if edge_a > 0.01:
        cr.save()
        cr.translate(cx_m, cy_m)
        cr.rotate(ang)
        for y_line in (-band, band):
            for rgba, lw, yk in (
                ((0.04, 0.04, 0.06, 0.85), 12.0, 1.0),
                ((1.0, 0.14, 0.22, 0.92), 5.0, 1.0),
                ((1.0, 1.0, 1.0, 0.65), 1.6, 0.96),
            ):
                cr.set_source_rgba(rgba[0], rgba[1], rgba[2], rgba[3] * edge_a)
                cr.set_line_width(lw)
                cr.move_to(-diag, y_line * yk)
                cr.line_to(diag, y_line * yk)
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
    raw_t = min(1.0, (time.monotonic() - trans_start) * 1000.0 / trans_ms)
    p, fade = ease_out_expo(raw_t), ease_in_out_cubic(raw_t)

    if old_surf is None or trans_mode == "fade":
        cr.save()
        if old_surf is not None:
            cr.set_source_surface(old_surf, 0, 0)
            cr.paint_with_alpha(1.0 - fade)
        sc = (1.015 - 0.015 * p) if old_surf is not None else (1.05 - 0.05 * p)
        cr.translate(width * 0.5, height * 0.5)
        cr.scale(sc, sc)
        cr.translate(-width * 0.5, -height * 0.5)
        cr.set_source_surface(new_surf, 0, 0)
        cr.paint_with_alpha(fade)
        cr.restore()
        return

    if trans_mode in ("parallax_left", "parallax_right"):
        _draw_parallax_h(cr, width, height, old_surf, new_surf, trans_mode, p, raw_t)
    elif trans_mode == "parallax_up":
        _draw_parallax_v(cr, width, height, old_surf, new_surf, trans_dir, p, raw_t)
    elif trans_mode == "p3_wipe":
        _draw_p3(cr, width, height, old_surf, new_surf, accent_rgb, trans_dir, p, raw_t)
    elif trans_mode == "p5_cut":
        _draw_p5(cr, width, height, old_surf, new_surf, trans_angle, p, raw_t)
    else:
        cr.save()
        cr.translate(width * 0.5, height * 0.5)
        cr.scale(1.0 - 0.06 * p, 1.0 - 0.06 * p)
        cr.translate(-width * 0.5, -height * 0.5)
        cr.set_source_surface(old_surf, 0, 0)
        cr.get_source().set_extend(cairo.EXTEND_PAD)
        cr.paint()
        cr.set_source_rgba(0, 0, 0, 0.25 * math.sin(raw_t * math.pi))
        cr.paint()
        cr.restore()
        cr.save()
        cr.translate(width * 0.5, height * 0.5)
        cr.scale(1.08 - 0.08 * p, 1.08 - 0.08 * p)
        cr.translate(-width * 0.5, -height * 0.5)
        cr.set_source_surface(new_surf, 0, 0)
        cr.paint_with_alpha(fade)
        cr.restore()
