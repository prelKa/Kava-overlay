from __future__ import annotations

import colorsys
import math

import cairo
from gi.repository import Gtk, GtkLayerShell

from .config import APP_SETTINGS, EQ_HEIGHT, GAP_RATIO, clamp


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


def draw_equalizer_bars(
    cr,
    width: int,
    height: int,
    smooth,
    color_fn,
    from_top: bool = False,
    vis: float = 1.0,
    edge: str | None = None,
    eq_height_override: float | None = None,
    style_override: str | None = None,
) -> None:
    if vis <= 0.01 or not smooth:
        return
    peak = max(smooth)
    if peak <= 0.003:
        return

    resolved_edge = edge if edge in ("bottom", "top", "left", "right") else ("top" if from_top else "bottom")
    if resolved_edge in ("left", "right"):
        cr.save()
        if resolved_edge == "left":
            cr.translate(0.0, float(height))
            cr.rotate(-math.pi * 0.5)
            eff_from_top = True
        else:
            cr.translate(float(width), 0.0)
            cr.rotate(math.pi * 0.5)
            eff_from_top = True
        draw_equalizer_bars(
            cr,
            height,
            width,
            smooth,
            color_fn,
            from_top=eff_from_top,
            vis=vis,
            edge="top",
            eq_height_override=eq_height_override,
            style_override=style_override,
        )
        cr.restore()
        return

    from_top = resolved_edge == "top"
    req_bars = max(16, min(len(smooth), int(APP_SETTINGS.get("eq_bars", len(smooth)))))
    raw_h = eq_height_override if eq_height_override is not None else float(APP_SETTINGS.get("eq_height", EQ_HEIGHT))
    eq_h = max(60.0, raw_h) * vis
    eq_alpha = clamp(float(APP_SETTINGS.get("eq_alpha", 1.0)), 0.20, 1.0)
    vis = vis * eq_alpha
    if APP_SETTINGS.get("eq_color_mode", "cover") == "custom":
        eh = clamp(float(APP_SETTINGS.get("eq_custom_hue", 0.58)), 0.0, 1.0)
        c_lo = colorsys.hls_to_rgb(eh, 0.62, 0.72)
        c_hi = colorsys.hls_to_rgb((eh + 0.08) % 1.0, 0.74, 0.80)

        def _custom_color(t: float) -> tuple[float, float, float]:
            return (
                c_lo[0] + (c_hi[0] - c_lo[0]) * t,
                c_lo[1] + (c_hi[1] - c_lo[1]) * t,
                c_lo[2] + (c_hi[2] - c_lo[2]) * t,
            )

        color_fn = _custom_color
    gap_ratio = max(0.08, min(0.75, float(APP_SETTINGS.get("eq_gap", GAP_RATIO))))
    style = style_override if style_override else APP_SETTINGS.get("eq_style", "bars")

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

    if style in ("wave", "line", "ribbon"):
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

        def _build_segs(points):
            np = len(points)
            out = []
            for i in range(np - 1):
                p0 = points[i - 1 if i > 0 else 0]
                p1 = points[i]
                p2 = points[i + 1]
                p3 = points[i + 2 if i + 2 < np else np - 1]
                out.append((
                    p1[0] + (p2[0] - p0[0]) / 6.0,
                    p1[1] + (p2[1] - p0[1]) / 6.0,
                    p2[0] - (p3[0] - p1[0]) / 6.0,
                    p2[1] - (p3[1] - p1[1]) / 6.0,
                    p2[0],
                    p2[1],
                ))
            return out

        segs = _build_segs(pts)
        cr.save()
        if style == "ribbon":
            off = 18.0 if from_top else -18.0
            pts2 = [(px, max(0.0, min(float(height), py + off * (0.4 + 0.6 * math.sin(idx * 0.22))))) for idx, (px, py) in enumerate(pts)]
            segs2 = _build_segs(pts2)
            cr.new_sub_path()
            cr.move_to(0.0, base_y)
            cr.line_to(pts2[0][0], pts2[0][1])
            for seg in segs2:
                cr.curve_to(*seg)
            cr.line_to(float(width), base_y)
            cr.close_path()
            cr.set_source(grad)
            cr.fill_preserve()
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.16 * vis)
            cr.fill()

        if style in ("wave", "ribbon"):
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
        if style == "line":
            cr.set_source(grad)
            cr.set_line_width(7.0)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.set_line_join(cairo.LINE_JOIN_ROUND)
            cr.stroke_preserve()
            cr.set_source(grad_stroke)
            cr.set_line_width(2.4)
            cr.stroke()
        else:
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

        if style == "mirror":
            main_h = max(3.0, bar_h * 0.68)
            echo_h = max(2.0, bar_h * 0.30)
            base_mid = (eq_h * 0.32) if from_top else (height - eq_h * 0.32)
            r = min(radius, bar_w * 0.5, echo_h * 0.5)
            # Main lobe
            cy = base_mid if from_top else (base_mid - main_h)
            cr.new_sub_path()
            cr.arc(x + r, cy + r, r, math.pi, pi_15)
            cr.arc(x + bar_w - r, cy + r, r, pi_15, two_pi)
            cr.arc(x + bar_w - r, cy + main_h - r, r, 0.0, half_pi)
            cr.arc(x + r, cy + main_h - r, r, half_pi, math.pi)
            cr.close_path()
            cr.fill()
            # Reflection lobe
            cr.set_source_rgba(r_col, g_col, b_col, alpha * 0.36)
            ey = (base_mid - echo_h - 3.0) if from_top else (base_mid + 3.0)
            cr.new_sub_path()
            cr.arc(x + r, ey + r, r, math.pi, pi_15)
            cr.arc(x + bar_w - r, ey + r, r, pi_15, two_pi)
            cr.arc(x + bar_w - r, ey + echo_h - r, r, 0.0, half_pi)
            cr.arc(x + r, ey + echo_h - r, r, half_pi, math.pi)
            cr.close_path()
            cr.fill()
            continue

        if style == "dots":
            dot_r = max(2.2, min(bar_w * 0.55, 7.0))
            dy = (bar_h - dot_r) if from_top else (height - bar_h + dot_r)
            cr.arc(x + bar_w * 0.5, dy, dot_r, 0, two_pi)
            cr.fill()
            continue

        if style == "led":
            seg_h = max(3.0, min(8.0, eq_h / 24.0))
            seg_gap = max(2.0, seg_h * 0.45)
            pitch = seg_h + seg_gap
            n_seg = max(1, int(bar_h / pitch))
            for si in range(n_seg):
                sy = (si * pitch) if from_top else (height - (si + 1) * pitch + seg_gap)
                cr.set_source_rgba(r_col, g_col, b_col, min(0.95, alpha * (0.68 + 0.32 * (si / max(1, n_seg)))))
                cr.rectangle(x, sy, bar_w, seg_h)
                cr.fill()
            continue

        if style == "peaks":
            stem_w = max(1.6, min(3.0, bar_w * 0.28))
            sx = x + (bar_w - stem_w) * 0.5
            cr.set_source_rgba(r_col, g_col, b_col, alpha * 0.48)
            if from_top:
                cr.rectangle(sx, 0.0, stem_w, max(2.0, bar_h - 4.0))
                cr.fill()
                cr.set_source_rgba(min(1.0, r_col + 0.25), min(1.0, g_col + 0.25), min(1.0, b_col + 0.25), min(1.0, alpha * 1.1))
                cr.rectangle(x, max(0.0, bar_h - 3.5), bar_w, 3.5)
            else:
                y = height - bar_h
                cr.rectangle(sx, y + 4.0, stem_w, max(2.0, bar_h - 4.0))
                cr.fill()
                cr.set_source_rgba(min(1.0, r_col + 0.25), min(1.0, g_col + 0.25), min(1.0, b_col + 0.25), min(1.0, alpha * 1.1))
                cr.rectangle(x, y, bar_w, 3.5)
            cr.fill()
            continue

        if style == "blocks":
            if from_top:
                cr.rectangle(x, 0.0, bar_w, bar_h)
            else:
                cr.rectangle(x, height - bar_h, bar_w, bar_h)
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
        self._monitor = monitor
        geom = monitor.get_geometry()
        self._mon_w = geom.width
        self._mon_h = geom.height
        if from_top is None:
            self.from_top = bool(primary_geom is not None and geom.y >= primary_geom.y + primary_geom.height - 20)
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
        self.apply_layout()

        self.connect("draw", self.on_draw)
        self.connect("realize", self.apply_click_through)
        self.connect("map-event", self.apply_click_through)
        self.connect("size-allocate", self.apply_click_through)

    def apply_layout(self) -> None:
        prefix = "" if self.is_primary else "sec_"
        default_edge = "bottom" if self.is_primary else ("top" if self.from_top else "bottom")
        edge = str(APP_SETTINGS.get(f"{prefix}eq_edge", default_edge))
        if edge not in ("bottom", "top", "left", "right"):
            edge = default_edge
        self.edge = edge
        self.from_top = edge == "top"

        eq_h = max(60, min(520, int(APP_SETTINGS.get(f"{prefix}eq_height", APP_SETTINGS.get("eq_height", EQ_HEIGHT)))))
        self._eq_height = eq_h
        w_pct = max(0.20, min(1.0, float(APP_SETTINGS.get(f"{prefix}eq_width_pct", 1.0))))
        pos_f = max(0.0, min(1.0, float(APP_SETTINGS.get(f"{prefix}eq_x", 0.5))))

        layout_key = (edge, eq_h, w_pct, pos_f, int(APP_SETTINGS.get(self._eq_key("eq_margin") if hasattr(self, "_eq_key") else f"{prefix}eq_margin", 0)))
        if getattr(self, "_last_layout_key", None) == layout_key:
            self.queue_draw()
            return
        self._last_layout_key = layout_key

        if edge in ("left", "right"):
            eq_len = max(160, int(round(self._mon_h * w_pct)))
            edge_margin = max(0, min(max(0, self._mon_w - eq_h), int(APP_SETTINGS.get(f"{prefix}eq_margin", 0))))
            center_y = pos_f * self._mon_h
            top_m = int(round(max(0.0, min(self._mon_h - eq_len, center_y - eq_len * 0.5))))
            bottom_m = max(0, self._mon_h - eq_len - top_m)

            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, True)
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.BOTTOM, True)
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.LEFT, edge == "left")
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.RIGHT, edge == "right")
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, top_m)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.BOTTOM, bottom_m)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, edge_margin if edge == "left" else 0)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.RIGHT, edge_margin if edge == "right" else 0)
            self.set_size_request(eq_h, -1)
            self.resize(eq_h, eq_len)
        else:
            eq_w = max(160, int(round(self._mon_w * w_pct)))
            edge_margin = max(0, min(max(0, self._mon_h - eq_h), int(APP_SETTINGS.get(f"{prefix}eq_margin", 0))))
            center_x = pos_f * self._mon_w
            left_m = int(round(max(0.0, min(self._mon_w - eq_w, center_x - eq_w * 0.5))))
            right_m = max(0, self._mon_w - eq_w - left_m)

            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, edge == "top")
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.BOTTOM, edge == "bottom")
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.LEFT, True)
            GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.RIGHT, True)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, edge_margin if edge == "top" else 0)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.BOTTOM, edge_margin if edge == "bottom" else 0)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, left_m)
            GtkLayerShell.set_margin(self, GtkLayerShell.Edge.RIGHT, right_m)
            self.set_size_request(-1, eq_h)
            self.resize(eq_w, eq_h)
        self.queue_draw()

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
            sec_style = None if self.is_primary else (str(APP_SETTINGS.get("sec_eq_style", "")).strip() or None)
            draw_equalizer_bars(
                cr,
                width,
                height,
                self.parent.smooth,
                self.parent.color_at,
                from_top=self.from_top,
                vis=vis,
                edge=getattr(self, "edge", "bottom"),
                eq_height_override=float(getattr(self, "_eq_height", APP_SETTINGS.get("eq_height", EQ_HEIGHT))),
                style_override=sec_style,
            )
        return False
