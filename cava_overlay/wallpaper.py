from __future__ import annotations

from collections import Counter
import colorsys
import json
import os
import random
import shutil
import subprocess
import urllib.request

import cairo
from gi.repository import Gdk, GdkPixbuf

from .config import DEFAULT_STOPS, WALLPAPER_DIR, WALLPAPER_INDEX, log


def _pixbuf_to_cover_surface(pixbuf, size: int = 72) -> cairo.ImageSurface | None:
    try:
        pw, ph = pixbuf.get_width(), pixbuf.get_height()
        if pw <= 0 or ph <= 0:
            return None
        side = min(pw, ph)
        ox = (pw - side) // 2
        oy = (ph - side) // 2
        cropped = pixbuf.new_subpixbuf(ox, oy, side, side) if (pw != ph) else pixbuf
        thumb = cropped.scale_simple(size, size, GdkPixbuf.InterpType.BILINEAR)
        if thumb is None:
            return None
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
        cr = cairo.Context(surf)
        Gdk.cairo_set_source_pixbuf(cr, thumb, 0, 0)
        cr.paint()
        return surf
    except Exception:
        return None


def extract_palette(url: str, return_luma: bool = False, return_cover: bool = False):
    req = urllib.request.Request(url, headers={"User-Agent": "cava-overlay/2.0"})
    with urllib.request.urlopen(req, timeout=6) as resp:
        data = resp.read()

    loader = GdkPixbuf.PixbufLoader()
    loader.write(data)
    loader.close()
    pixbuf = loader.get_pixbuf()
    if pixbuf is None:
        if return_cover and return_luma:
            return DEFAULT_STOPS, 0.35, None
        return (DEFAULT_STOPS, 0.35) if return_luma else DEFAULT_STOPS

    cover_surf = _pixbuf_to_cover_surface(pixbuf, 72) if return_cover else None

    scaled = pixbuf.scale_simple(24, 24, GdkPixbuf.InterpType.BILINEAR)
    n_channels = scaled.get_n_channels()
    rowstride = scaled.get_rowstride()
    pixels = scaled.get_pixels()
    w, h = scaled.get_width(), scaled.get_height()

    buckets: Counter[tuple[int, int, int]] = Counter()
    lum_sum = 0.0
    total_px = max(1, w * h)
    for y in range(h):
        row_start = y * rowstride
        for x in range(w):
            idx = row_start + x * n_channels
            r, g, b = pixels[idx], pixels[idx + 1], pixels[idx + 2]
            lum_sum += (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
            mx, mn = max(r, g, b), min(r, g, b)
            sat = (mx - mn) / 255.0
            if mx < 28 or mn > 235:
                continue
            qr, qg, qb = (r // 24) * 24 + 12, (g // 24) * 24 + 12, (b // 24) * 24 + 12
            buckets[(qr, qg, qb)] += 1 + int(sat * 6)

    avg_lum = lum_sum / total_px
    if not buckets:
        if return_cover and return_luma:
            return DEFAULT_STOPS, avg_lum, cover_surf
        return (DEFAULT_STOPS, avg_lum) if return_luma else DEFAULT_STOPS

    chosen: list[tuple[float, float, float]] = []
    for (r, g, b), _ in buckets.most_common(40):
        cand = (r / 255.0, g / 255.0, b / 255.0)
        if all(abs(cand[0] - c[0]) + abs(cand[1] - c[1]) + abs(cand[2] - c[2]) > 0.25 for c in chosen):
            chosen.append(cand)
            if len(chosen) == 3:
                break

    if len(chosen) == 1:
        c = chosen[0]
        chosen = [c, (c[0] * 0.9, min(1.0, c[1] + 0.1), c[2]), (min(1.0, c[0] + 0.1), c[1] * 0.9, c[2])]
    elif len(chosen) == 2:
        c0, c1 = chosen
        chosen = [c0, ((c0[0] + c1[0]) * 0.5, (c0[1] + c1[1]) * 0.5, (c0[2] + c1[2]) * 0.5), c1]

    if return_cover and return_luma:
        return chosen, avg_lum, cover_surf
    return (chosen, avg_lum) if return_luma else chosen


def pick_matching_wallpaper(raw_colors, recent_paths, cover_lum: float | None = None) -> str | None:
    try:
        with open(WALLPAPER_INDEX, "r", encoding="utf-8") as f:
            index = json.load(f)
    except OSError:
        return None
    except Exception as exc:
        log.debug("Failed to read wallpaper index: %s", exc)
        return None

    target_main = raw_colors[0]
    target_sec = raw_colors[1] if len(raw_colors) > 1 else target_main
    t_lum = (
        cover_lum
        if cover_lum is not None
        else (0.299 * target_main[0] + 0.587 * target_main[1] + 0.114 * target_main[2])
    )
    cover_hsv = [colorsys.rgb_to_hsv(*c) for c in raw_colors]
    cover_chr = [(h, s) for h, s, _v in cover_hsv if s > 0.12]
    dom_weights = (0.42, 0.26, 0.16, 0.10, 0.06)
    recent_set = set(recent_paths)
    scored_fresh: list[tuple[float, str]] = []
    scored_all: list[tuple[float, str]] = []

    for fname, wp_colors in index.items():
        if not wp_colors:
            continue
        fpath = os.path.join(WALLPAPER_DIR, fname)
        if not os.path.exists(fpath):
            continue

        d1 = min(
            ((target_main[0] - c[0]) ** 2 + (target_main[1] - c[1]) ** 2 + (target_main[2] - c[2]) ** 2)
            * (1.0 + i * 0.25)
            for i, c in enumerate(wp_colors)
        )
        d2 = min(
            ((target_sec[0] - c[0]) ** 2 + (target_sec[1] - c[1]) ** 2 + (target_sec[2] - c[2]) ** 2)
            * (1.0 + i * 0.20)
            for i, c in enumerate(wp_colors)
        )

        clash = 0.0
        for i, c in enumerate(wp_colors[:3]):
            wt = dom_weights[i]
            wh, ws, _wv = colorsys.rgb_to_hsv(*c)
            if ws > 0.18:
                rgb_d = min((c[0] - rc[0]) ** 2 + (c[1] - rc[1]) ** 2 + (c[2] - rc[2]) ** 2 for rc in raw_colors)
                hd = min(min(abs(wh - ch), 1.0 - abs(wh - ch)) for ch, _cs in cover_chr) if cover_chr else 0.0
                clash += wt * (rgb_d * 0.6 + (hd ** 2) * 3.5)

        w_sum = 0.0
        wp_lum = 0.0
        for i, c in enumerate(wp_colors):
            wt = dom_weights[i] if i < len(dom_weights) else 0.04
            wp_lum += wt * (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2])
            w_sum += wt
        wp_lum /= max(1e-6, w_sum)
        dlum = (t_lum - wp_lum) ** 2
        bright_pen = max(0.0, wp_lum - 0.68) * 3.5

        score = d1 * 1.2 + d2 * 0.6 + clash * 2.5 + dlum * 1.6 + bright_pen
        scored_all.append((score, fpath))
        if fpath not in recent_set:
            scored_fresh.append((score, fpath))

    pool = scored_fresh if scored_fresh else scored_all
    if not pool:
        return None
    pool.sort(key=lambda item: item[0])
    best_s = pool[0][0]
    top = [p for s, p in pool[:3] if s <= best_s + 0.04]
    return random.choice(top if top else [pool[0][1]])


def _scale_crop_pixbuf(pb: GdkPixbuf.Pixbuf, target_w: int, target_h: int) -> GdkPixbuf.Pixbuf:
    sw, sh = pb.get_width(), pb.get_height()
    scale = max(target_w / max(1, sw), target_h / max(1, sh))
    nw, nh = max(1, int(round(sw * scale))), max(1, int(round(sh * scale)))
    scaled = pb.scale_simple(nw, nh, GdkPixbuf.InterpType.BILINEAR)
    x_off = max(0, (nw - target_w) // 2)
    y_off = max(0, (nh - target_h) // 2)
    return scaled.new_subpixbuf(x_off, y_off, min(target_w, nw), min(target_h, nh))


def _pixbuf_to_surface(pb: GdkPixbuf.Pixbuf, w: int, h: int) -> cairo.ImageSurface:
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    cr = cairo.Context(surf)
    Gdk.cairo_set_source_pixbuf(cr, pb, 0, 0)
    cr.paint()
    return surf


def load_cover_surface(path: str, target_w: int, target_h: int) -> cairo.ImageSurface:
    pb = GdkPixbuf.Pixbuf.new_from_file(path)
    cropped = _scale_crop_pixbuf(pb, target_w, target_h)
    return _pixbuf_to_surface(cropped, target_w, target_h)


def make_blurred_surface_from_pixbuf(cropped: GdkPixbuf.Pixbuf, target_w: int, target_h: int) -> cairo.ImageSurface:
    """Create a tiny 1/20 downsampled surface covering the full screen for fast Cairo blur."""
    bw = max(1, target_w // 20)
    bh = max(1, target_h // 20)
    tiny = cropped.scale_simple(bw, bh, GdkPixbuf.InterpType.BILINEAR)
    return _pixbuf_to_surface(tiny, bw, bh)


def make_blurred_top_surface(path: str, target_w: int, target_h: int, strip_h: int = 280) -> cairo.ImageSurface:
    pb = GdkPixbuf.Pixbuf.new_from_file(path)
    cropped = _scale_crop_pixbuf(pb, target_w, target_h)
    top_pb = cropped.new_subpixbuf(0, 0, min(target_w, cropped.get_width()), min(strip_h, cropped.get_height()))
    tiny = top_pb.scale_simple(max(1, target_w // 20), max(1, strip_h // 20), GdkPixbuf.InterpType.BILINEAR)
    blurred = tiny.scale_simple(target_w, strip_h, GdkPixbuf.InterpType.BILINEAR)
    return _pixbuf_to_surface(blurred, target_w, strip_h)


def load_wallpaper_surfaces(path: str, target_w: int, target_h: int) -> tuple[cairo.ImageSurface, cairo.ImageSurface]:
    """Decode wallpaper once and return (full_cover_surface, tiny_full_blur_surface)."""
    pb = GdkPixbuf.Pixbuf.new_from_file(path)
    cropped = _scale_crop_pixbuf(pb, target_w, target_h)
    cover = _pixbuf_to_surface(cropped, target_w, target_h)
    blur = make_blurred_surface_from_pixbuf(cropped, target_w, target_h)
    return cover, blur


def apply_wallpaper(path: str) -> None:
    if shutil.which("plasma-apply-wallpaperimage"):
        cmd = ["plasma-apply-wallpaperimage", path]
    elif shutil.which("swww"):
        cmd = ["swww", "img", path]
    elif shutil.which("gsettings"):
        uri = f"file://{path}"
        for key in ("picture-uri", "picture-uri-dark"):
            subprocess.run(
                ["gsettings", "set", "org.gnome.desktop.background", key, uri],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        return
    else:
        return
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
