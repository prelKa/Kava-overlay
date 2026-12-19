from __future__ import annotations

import math

import cairo
from gi.repository import Gtk, GtkLayerShell

from .config import APP_SETTINGS, EQ_HEIGHT, GAP_RATIO


_GRAD_CACHE: dict[tuple, tuple[cairo.SurfacePattern, cairo.SurfacePattern]] = {}


def _bake_horizontal_pattern(width: int, s0, s1, s2, alpha: float) -> cairo.SurfacePattern:
    w = max(1, int(width))
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, 1)
    gcr = cairo.Context(surf)
    grad = cairo.LinearGradient(0, 0, w, 0)
    for t_stop, col in ((0.0, s0), (0.5, s1), (1.0, s2)):
        grad.add_color_stop_rgba(t_stop, col[0], col[1], col[2], alpha)
    gcr.set_source(grad)
    gcr.paint()
    pat = cairo.SurfacePattern(surf)
    pat.set_extend(cairo.EXTEND_REPEAT)
    pat.set_filter(cairo.FILTER_NEAREST)
    return pat


def _get_wave_gradients(width: int, color_fn, vis: float) -> tuple[cairo.SurfacePattern, cairo.SurfacePattern]:
    s0 = tuple(round(c, 2) for c in color_fn(0.0))
    s1 = tuple(round(c, 2) for c in color_fn(0.5))
    s2 = tuple(round(c, 2) for c in color_fn(1.0))
    qv = round(vis, 2)
    key = (width, s0, s1, s2, qv)
    cached = _GRAD_CACHE.get(key)
    if cached is not None:
        return cached
    pat_fill = _bake_horizontal_pattern(width, s0, s1, s2, 0.66 * qv)
    pat_stroke = _bake_horizontal_pattern(width, s0, s1, s2, 0.94 * qv)
    if len(_GRAD_CACHE) > 24:
        _GRAD_CACHE.clear()
    _GRAD_CACHE[key] = (pat_fill, pat_stroke)
    return pat_fill, pat_stroke


def draw_equalizer_bars(cr, width: int, height: int, smooth, color_fn, from_top: bool = False, vis: float = 1.0) -> None:
    if vis <= 0.01 or not smooth:
        return
    peak = max(smooth)
    if peak <= 0.003:
        return
    req_bars = max(16, min(len(smooth), int(APP_SETTINGS.get("eq_bars", len(smooth)))))
    eq_h = max(60.0, float(APP_SETTINGS.get("eq_height", EQ_HEIGHT))) * vis
    gap_ratio = max(0.08, min(0.75, float(APP_SETTINGS.get("eq_gap", GAP_RATIO))))
    style = APP_SETTINGS.get("eq_style", "bars")

    if from_top and width < 1800:
        n_bars = max(24, min(req_bars, round(req_bars * width / 2150.0)))
    else:
        n_bars = req_bars
    n_src = len(smooth) - 1
    denom = max(1, n_bars - 1)
    vals = [smooth[int(i * n_src / denom)] for i in range(n_bars)]
    step = width / n_bars
    bar_w = max(2.0, step * (1.0 - gap_ratio))
    radius = bar_w * 0.45

    if style == "wave":
        s_vals = vals
        last_i = len(s_vals) - 1
        for _ in range(3):
            s_vals = [
                (s_vals[i - 1 if i > 0 else 0] * 0.25 + s_vals[i] * 0.5 + s_vals[i + 1 if i < last_i else last_i] * 0.25)
                for i in range(last_i + 1)
            ]
        span_h = eq_h - 8.0
        y_pts = [(v * span_h) if from_top else (height - max(2.0, v * span_h)) for v in s_vals]
        pts = [(0.0, y_pts[0])] + [(i * step + step * 0.5, y_pts[i]) for i in range(len(y_pts))] + [(float(width), y_pts[-1])]
        base_y = 0.0 if from_top else float(height)
        grad, grad_stroke = _get_wave_gradients(width, color_fn, vis)

        n_pts = len(pts)
        segs = []
        for i in range(n_pts - 1):
            p0 = pts[i - 1 if i > 0 else 0]
            p1 = pts[i]
            p2 = pts[i + 1]
            p3 = pts[i + 2 if i + 2 < n_pts else n_pts - 1]
            segs.append((
                p1[0] + (p2[0] - p0[0]) / 6.0,
                p1[1] + (p2[1] - p0[1]) / 6.0,
                p2[0] - (p3[0] - p1[0]) / 6.0,
                p2[1] - (p3[1] - p1[1]) / 6.0,
                p2[0],
                p2[1],
            ))

        cr.save()
        cr.new_sub_path()
        cr.move_to(0.0, base_y)
        cr.line_to(pts[0][0], pts[0][1])
        for seg in segs:
            cr.curve_to(*seg)
        cr.line_to(float(width), base_y)
        cr.close_path()
        cr.set_source(grad)
        cr.fill()

        cr.new_sub_path()
        cr.move_to(pts[0][0], pts[0][1])
        for seg in segs:
            cr.curve_to(*seg)
        cr.set_source(grad_stroke)
        cr.set_line_width(2.0)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.stroke()
        cr.restore()
        return

    two_pi = 2.0 * math.pi
    half_pi = 0.5 * math.pi
    pi_15 = 1.5 * math.pi
    for i, val in enumerate(vals):
        if val <= 0.003:
            continue
        bar_h = max(3.0, val * (eq_h - 8.0))
        x = i * step + (step - bar_w) * 0.5
        r_col, g_col, b_col = color_fn(i / denom)
        alpha = min(0.92, 0.50 + 0.42 * val) * vis
        cr.set_source_rgba(r_col, g_col, b_col, alpha)

        if style == "dots":
            dot_r = max(2.2, min(bar_w * 0.55, 7.0))
            dy = (bar_h - dot_r) if from_top else (height - bar_h + dot_r)
            cr.arc(x + bar_w * 0.5, dy, dot_r, 0, two_pi)
            cr.fill()
            continue

        if style == "capsules":
            cap_h = max(bar_w, bar_h * 0.65)
            cy = (bar_h - cap_h) if from_top else (height - bar_h)
            r = min(bar_w * 0.5, cap_h * 0.5)
            cr.new_sub_path()
            cr.arc(x + r, cy + r, r, math.pi, pi_15)
            cr.arc(x + bar_w - r, cy + r, r, pi_15, two_pi)
            cr.arc(x + bar_w - r, cy + cap_h - r, r, 0.0, half_pi)
            cr.arc(x + r, cy + cap_h - r, r, half_pi, math.pi)
            cr.close_path()
            cr.fill()
            continue

        r = min(radius, bar_w * 0.5, bar_h * 0.5)
        cr.new_sub_path()
        if from_top:
            cr.move_to(x, 0)
            cr.line_to(x + bar_w, 0)
            cr.arc(x + bar_w - r, bar_h - r, r, 0.0, half_pi)
            cr.arc(x + r, bar_h - r, r, half_pi, math.pi)
            cr.close_path()
        else:
            y = height - bar_h
            cr.arc(x + r, y + r, r, math.pi, pi_15)
            cr.arc(x + bar_w - r, y + r, r, pi_15, two_pi)
            cr.line_to(x + bar_w, height)
            cr.line_to(x, height)
            cr.close_path()
        cr.fill()


class TopEqualizerOverlay(Gtk.Window):

    def __init__(self, parent, monitor, primary_geom=None, from_top: bool | None = None, is_primary: bool = False) -> None:
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.parent = parent
        self.is_primary = is_primary
        if from_top is None:
            sec_g = monitor.get_geometry()
            self.from_top = bool(primary_geom is not None and sec_g.y >= primary_geom.y + primary_geom.height - 20)
        else:
            self.from_top = from_top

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
        GtkLayerShell.set_monitor(self, monitor)
        GtkLayerShell.set_layer(self, GtkLayerShell.Layer.BOTTOM)
        if is_primary:
            ns = "cava-overlay-main"
        else:
            ns = "cava-overlay-top" if self.from_top else "cava-overlay-sec"
        GtkLayerShell.set_namespace(self, ns)
        GtkLayerShell.set_exclusive_zone(self, -1)
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.NONE)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP if self.from_top else GtkLayerShell.Edge.BOTTOM, True)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.LEFT, True)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.RIGHT, True)
        self.set_size_request(-1, max(80, int(APP_SETTINGS.get("eq_height", EQ_HEIGHT))))

        self.connect("draw", self.on_draw)
        self.connect("realize", self.apply_click_through)
        self.connect("map-event", self.apply_click_through)
        self.connect("size-allocate", self.apply_click_through)

    def apply_click_through(self, *_args) -> bool:
        empty = cairo.Region()
        self.input_shape_combine_region(empty)
        gdk_win = self.get_window()
        if gdk_win is not None:
            gdk_win.input_shape_combine_region(empty, 0, 0)
        return False

    def on_draw(self, widget, cr) -> bool:
        cr.save()
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.restore()

        width = widget.get_allocated_width()
        height = widget.get_allocated_height()
        if width <= 0 or height <= 0:
            return False
        vis = self.parent.eq_vis_main if self.is_primary else self.parent.eq_vis_sec
        if vis > 0.01:
            draw_equalizer_bars(
                cr,
                width,
                height,
                self.parent.smooth,
                self.parent.color_at,
                from_top=self.from_top,
                vis=vis,
            )
        return False
