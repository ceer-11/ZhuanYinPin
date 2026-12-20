"""矢量绘制与抗锯齿位图渲染工具。

不依赖 Pillow：用解析距离场逐像素生成圆角/图标透明度，再用标准库编码 PNG，
最终交给 Tk PhotoImage 显示。
"""
from __future__ import annotations

import base64
import ctypes
import math
import os
import struct
import tempfile
import tkinter as tk
import zlib


# ----------------------------------------------------------------------------
# 矢量绘制与抗锯齿位图渲染工具
# ----------------------------------------------------------------------------

def rounded_rect_points(x1: float, y1: float, x2: float, y2: float, r: float, steps: int = 24) -> list[float]:
    """按圆弧采样生成圆角矩形顶点，避免 Tk 平滑样条造成的变形。"""
    r = max(0.0, min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    if r <= 0.5:
        return [x1, y1, x2, y1, x2, y2, x1, y2]
    pts: list[float] = []
    corners = (
        (x2 - r, y1 + r, -90.0),
        (x2 - r, y2 - r, 0.0),
        (x1 + r, y2 - r, 90.0),
        (x1 + r, y1 + r, 180.0),
    )
    for cx, cy, start_angle in corners:
        for i in range(steps + 1):
            ang = math.radians(start_angle + 90.0 * i / steps)
            pts.extend((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    return pts


def draw_round_rect(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float, r: float,
                    fill: str = "", outline: str = "", width: float = 1.0, tags: tuple = ()) -> int:
    """在 Canvas 上绘制圆角矩形，并在有描边时自动内缩避免边缘被裁剪。"""
    if outline and width > 0:
        # Tk 的圆角多边形描边会向路径外侧多占 1~2 像素，贴着画布边界会被裁剪。
        # 统一把描边路径向内收，保证按钮/卡片的底边与圆角完整清晰。
        pad = 1.5 + width / 2.0
        ix1, iy1, ix2, iy2 = x1 + pad, y1 + pad, x2 - pad, y2 - pad
        if ix2 - ix1 >= 2 and iy2 - iy1 >= 2:
            inner_r = max(0.0, min(r - pad, (ix2 - ix1) / 2.0, (iy2 - iy1) / 2.0))
            pts = rounded_rect_points(ix1, iy1, ix2, iy2, inner_r)
            return canvas.create_polygon(
                pts, fill=fill or "", outline=outline, width=width,
                joinstyle=tk.ROUND, tags=tags,
            )
    pts = rounded_rect_points(x1, y1, x2, y2, r)
    return canvas.create_polygon(
        pts, fill=fill or "", outline=outline or "", width=width if outline else 0,
        joinstyle=tk.ROUND, tags=tags,
    )


def draw_icon(canvas: tk.Canvas, kind: str, x: float, y: float, size: float, color: str, width: float) -> None:
    """在 16x16 网格上绘制轻量线性图标。"""
    u = size / 16.0

    def P(px_: float, py_: float) -> tuple[float, float]:
        return x + px_ * u, y + py_ * u

    def line(points: list[tuple[float, float]], closed: bool = False) -> None:
        coords: list[float] = []
        for a, b in points:
            coords.extend(P(a, b))
        if closed:
            coords.extend(P(*points[0]))
        canvas.create_line(
            coords, fill=color, width=width, capstyle=tk.ROUND, joinstyle=tk.ROUND,
        )

    if kind == "plus":
        line([(8, 3.2), (8, 12.8)])
        line([(3.2, 8), (12.8, 8)])
    elif kind == "check":
        line([(3.0, 8.15), (6.4, 11.5), (13.0, 4.3)])
    elif kind == "folder":
        line([(1.9, 12.4), (1.9, 3.7), (6.4, 3.7), (8.0, 5.6), (14.1, 5.6), (14.1, 12.4)], closed=True)
    elif kind == "file":
        line([(3.6, 13.4), (3.6, 2.8), (9.4, 2.8), (12.4, 5.8), (12.4, 13.4)], closed=True)
        line([(9.4, 2.8), (9.4, 5.8), (12.4, 5.8)])
    elif kind == "play":
        pts = [P(5.2, 3.4), P(12.6, 8.0), P(5.2, 12.6)]
        flat = [c for p in pts for c in p]
        canvas.create_polygon(flat, fill=color, outline=color, width=width, joinstyle=tk.ROUND)
    elif kind == "open":
        line([(8.8, 2.8), (13.2, 2.8), (13.2, 7.2)])
        line([(13.0, 3.0), (7.4, 8.6)])
        line([(11.0, 9.4), (11.0, 13.0), (3.0, 13.0), (3.0, 5.0), (6.6, 5.0)])
    elif kind == "x":
        line([(4.2, 4.2), (11.8, 11.8)])
        line([(11.8, 4.2), (4.2, 11.8)])
    elif kind == "gear":
        # 参考线性齿轮：六瓣圆润外轮廓（空心描边）+ 中心圆环
        cx, cy = 8.0, 8.0
        outer_pts: list[tuple[float, float]] = []
        for i in range(96):
            ang = math.tau * i / 96.0
            rr = 5.35 + 0.78 * math.cos(6.0 * (ang - math.pi / 6.0))
            outer_pts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
        line(outer_pts, closed=True)
        canvas.create_oval(*P(cx - 1.75, cy - 1.75), *P(cx + 1.75, cy + 1.75), outline=color, width=width)
    elif kind == "note":
        # 双音符
        canvas.create_oval(*P(2.4, 9.8), *P(6.6, 13.2), fill=color, outline=color)
        canvas.create_oval(*P(7.8, 8.6), *P(12.0, 12.0), fill=color, outline=color)
        line([(5.7, 11.2), (5.7, 4.2), (11.1, 3.2), (11.1, 10.0)])
        line([(5.7, 4.2), (11.1, 3.2)])
    elif kind == "video":
        line([(2.2, 12.8), (2.2, 3.2), (13.8, 3.2), (13.8, 12.8)], closed=True)
        pts = [P(6.6, 5.6), P(10.8, 8.0), P(6.6, 10.4)]
        canvas.create_polygon([c for p in pts for c in p], fill=color, outline=color, width=width)
    elif kind == "panel":
        line([(3.0, 2.8), (13.0, 2.8), (13.0, 13.2), (3.0, 13.2)], closed=True)
        line([(7.2, 2.8), (7.2, 13.2)])
    elif kind == "text":
        line([(3.2, 13.0), (8.0, 3.0), (12.8, 13.0)])
        line([(5.2, 9.4), (10.8, 9.4)])
    elif kind == "help":
        canvas.create_oval(*P(2.8, 2.8), *P(13.2, 13.2), outline=color, width=width)
        line([
            (6.2, 6.2), (6.7, 5.1), (8.0, 4.5), (9.4, 5.0),
            (9.8, 6.3), (8.8, 7.5), (8.0, 8.3), (8.0, 9.4),
        ])
        canvas.create_oval(*P(7.35, 10.7), *P(8.65, 12.0), fill=color, outline=color)
    elif kind == "info":
        canvas.create_oval(*P(2.8, 2.8), *P(13.2, 13.2), outline=color, width=width)
        line([(8.0, 7.4), (8.0, 11.4)])
        canvas.create_oval(*P(7.35, 5.1), *P(8.65, 6.4), fill=color, outline=color)
    elif kind == "heart":
        pts = [
            (8.0, 13.1), (4.4, 10.0), (2.6, 7.5), (2.5, 5.5), (3.5, 4.1),
            (5.1, 3.7), (6.7, 4.3), (8.0, 5.7), (9.3, 4.3), (10.9, 3.7),
            (12.5, 4.1), (13.5, 5.5), (13.4, 7.5), (11.6, 10.0),
        ]
        coords = [c for p in pts for c in P(*p)]
        canvas.create_line(
            *(coords + coords[:2]), fill=color, width=width,
            capstyle=tk.ROUND, joinstyle=tk.ROUND, smooth=True, splinesteps=14,
        )
    elif kind == "message":
        line([(2.5, 4.2), (13.5, 4.2), (13.5, 11.0), (7.0, 11.0), (4.2, 13.2), (4.2, 11.0), (2.5, 11.0)], closed=True)
        for cx in (5.8, 8.0, 10.2):
            canvas.create_oval(*P(cx - 0.55, 7.45), *P(cx + 0.55, 8.55), fill=color, outline=color)


# ---------------------------------------------------------------- 抗锯齿胶囊按钮渲染
_PILL_PHOTO_CACHE: dict[tuple, tk.PhotoImage] = {}
_CORNER_PHOTO_CACHE: dict[tuple, tk.PhotoImage] = {}
_ICON_MASK_CACHE: dict[tuple, list[list[float]]] = {}
_COLOR_RGB_CACHE: dict[str, tuple[int, int, int]] = {}


def _color_rgb(canvas: tk.Canvas, color: str) -> tuple[int, int, int]:
    """把 Tk 颜色（#RRGGBB 或颜色名）转成 (r, g, b) 三元组并缓存。"""
    c = (color or "").strip()
    if len(c) == 7 and c.startswith("#"):
        try:
            return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)
        except ValueError:
            pass
    cached = _COLOR_RGB_CACHE.get(c)
    if cached is not None:
        return cached
    try:
        r, g, b = canvas.winfo_rgb(c)
        rgb = (r >> 8, g >> 8, b >> 8)
    except tk.TclError:
        rgb = (244, 245, 248)
    _COLOR_RGB_CACHE[c] = rgb
    return rgb


def _icon_alpha_mask(kind: str, size: int, stroke: float) -> list[list[float]]:
    """把线性图标按 4x4 超采样栅格化为抗锯齿覆盖率蒙版。"""
    key = (kind, int(size), round(float(stroke), 2))
    cached = _ICON_MASK_CACHE.get(key)
    if cached is not None:
        return cached
    size = max(1, int(size))
    u = size / 16.0
    half = (stroke / 2.0) / u
    def _raster_custom(hit_fn, ss: int = 4) -> list[list[float]]:
        """用 ss×ss 超采样把命中判断函数栅格化为 0~1 覆盖率二维数组。"""
        inv_count = 1.0 / (ss * ss)
        mask: list[list[float]] = []
        for py in range(size):
            row: list[float] = []
            for px in range(size):
                hits = 0
                for sy in range(ss):
                    ny = (py + (sy + 0.5) / ss) / u
                    for sx in range(ss):
                        nx = (px + (sx + 0.5) / ss) / u
                        if hit_fn(nx, ny):
                            hits += 1
                row.append(hits * inv_count)
            mask.append(row)
        return mask

    if kind == "gear":
        # 线性空心齿轮：六瓣圆润外轮廓 + 中心圆环，与设置入口参考图标一致
        def gear_hit(nx: float, ny: float) -> bool:
            dx, dy = nx - 8.0, ny - 8.0
            r = math.hypot(dx, dy)
            if r < 1.18:
                return False
            if r <= 2.32:
                return True
            if r > 6.2:
                return False
            ang = math.atan2(dy, dx)
            outer = 5.35 + 0.78 * math.cos(6.0 * (ang - math.pi / 6.0))
            return (outer - 1.45) <= r <= outer

        mask = _raster_custom(gear_hit)
        _ICON_MASK_CACHE[key] = mask
        return mask
    if kind == "heart":
        def heart_hit(nx: float, ny: float) -> bool:
            x = (nx - 8.0) / 4.65
            y = -(ny - 8.35) / 4.65
            return (x * x + y * y - 1.0) ** 3 - x * x * (y ** 3) <= 0.0

        mask = _raster_custom(heart_hit, ss=8)
        _ICON_MASK_CACHE[key] = mask
        return mask
    if kind == "check":
        # 对勾使用解析式距离场抗锯齿：每条边都能得到连续覆盖率，斜线不会出现像素阶梯。
        segs = ((3.0, 8.15, 6.4, 11.5), (6.4, 11.5, 13.0, 4.3))
        hypot = math.hypot
        inv_px = 1.0 / u
        mask: list[list[float]] = []
        for py in range(size):
            row: list[float] = []
            ny = (py + 0.5) * inv_px
            for px in range(size):
                nx = (px + 0.5) * inv_px
                best = 1e9
                for x1, y1, x2, y2 in segs:
                    dx, dy = x2 - x1, y2 - y1
                    l2 = dx * dx + dy * dy
                    t = ((nx - x1) * dx + (ny - y1) * dy) / l2 if l2 > 1e-9 else 0.0
                    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
                    d = hypot(nx - (x1 + t * dx), ny - (y1 + t * dy))
                    if d < best:
                        best = d
                cov = 0.5 + (half - best) * u
                row.append(0.0 if cov <= 0.0 else (1.0 if cov >= 1.0 else cov))
            mask.append(row)
        _ICON_MASK_CACHE[key] = mask
        return mask
    if kind == "message":
        def message_hit(nx: float, ny: float) -> bool:
            x0, y0, x1, y1, r = 2.4, 3.8, 13.6, 11.2, 2.2
            if x0 <= nx <= x1 and y0 <= ny <= y1:
                cx = min(max(nx, x0 + r), x1 - r)
                cy = min(max(ny, y0 + r), y1 - r)
                in_bubble = (nx - cx) ** 2 + (ny - cy) ** 2 <= r * r
            else:
                in_bubble = False
            # 左下角气泡尾巴
            ax, ay = 4.0, 10.6
            bx, by = 4.2, 13.7
            cx_, cy_ = 7.1, 10.6
            d1 = (nx - bx) * (ay - by) - (ax - bx) * (ny - by)
            d2 = (nx - cx_) * (by - cy_) - (bx - cx_) * (ny - cy_)
            d3 = (nx - ax) * (cy_ - ay) - (cx_ - ax) * (ny - ay)
            in_tail = (d1 >= 0 and d2 >= 0 and d3 >= 0) or (d1 <= 0 and d2 <= 0 and d3 <= 0)
            if not (in_bubble or in_tail):
                return False
            for dx in (5.8, 8.0, 10.2):
                if (nx - dx) ** 2 + (ny - 7.4) ** 2 <= 0.85 ** 2:
                    return False
            return True

        mask = _raster_custom(message_hit, ss=8)
        _ICON_MASK_CACHE[key] = mask
        return mask
    raw_segments: list[tuple[float, float, float, float]] = []
    rings: list[tuple[float, float, float]] = []
    ellipses: list[tuple[float, float, float, float]] = []
    triangle: tuple[tuple[float, float], ...] | None = None

    def add_path(points: list[tuple[float, float]], closed: bool = False) -> None:
        pts = list(points)
        if closed:
            pts.append(pts[0])
        for a, b in zip(pts, pts[1:]):
            raw_segments.append((a[0], a[1], b[0], b[1]))

    if kind == "plus":
        add_path([(8, 3.2), (8, 12.8)])
        add_path([(3.2, 8), (12.8, 8)])
    elif kind == "folder":
        add_path([(1.9, 12.4), (1.9, 3.7), (6.4, 3.7), (8.0, 5.6), (14.1, 5.6), (14.1, 12.4)], closed=True)
    elif kind == "file":
        add_path([(3.6, 13.4), (3.6, 2.8), (9.4, 2.8), (12.4, 5.8), (12.4, 13.4)], closed=True)
        add_path([(9.4, 2.8), (9.4, 5.8), (12.4, 5.8)])
    elif kind == "play":
        triangle = ((5.2, 3.4), (12.6, 8.0), (5.2, 12.6))
    elif kind == "open":
        add_path([(8.8, 2.8), (13.2, 2.8), (13.2, 7.2)])
        add_path([(13.0, 3.0), (7.4, 8.6)])
        add_path([(11.0, 9.4), (11.0, 13.0), (3.0, 13.0), (3.0, 5.0), (6.6, 5.0)])
    elif kind == "x":
        add_path([(4.2, 4.2), (11.8, 11.8)])
        add_path([(11.8, 4.2), (4.2, 11.8)])
    elif kind == "gear":
        for i in range(8):
            ang = math.radians(i * 45.0)
            add_path([(8 + 4.4 * math.cos(ang), 8 + 4.4 * math.sin(ang)),
                      (8 + 6.6 * math.cos(ang), 8 + 6.6 * math.sin(ang))])
        rings.append((8.0, 8.0, 3.4))
    elif kind == "note":
        ellipses.append((4.5, 11.5, 2.1, 1.7))
        ellipses.append((9.9, 10.3, 2.1, 1.7))
        add_path([(5.7, 11.2), (5.7, 4.2), (11.1, 3.2), (11.1, 10.0)])
    elif kind == "info":
        rings.append((8.0, 8.0, 5.2))
        add_path([(8.0, 7.4), (8.0, 11.4)])
        ellipses.append((8.0, 5.75, 0.65, 0.65))
    elif kind == "video":
        add_path([(2.2, 12.8), (2.2, 3.2), (13.8, 3.2), (13.8, 12.8)], closed=True)
        triangle = ((6.6, 5.6), (10.8, 8.0), (6.6, 10.4))
    elif kind == "panel":
        add_path([(3.0, 2.8), (13.0, 2.8), (13.0, 13.2), (3.0, 13.2)], closed=True)
        add_path([(7.2, 2.8), (7.2, 13.2)])
    elif kind == "text":
        add_path([(3.2, 13.0), (8.0, 3.0), (12.8, 13.0)])
        add_path([(5.2, 9.4), (10.8, 9.4)])

    segments: list[tuple[float, float, float, float, float]] = []
    for x1, y1, x2, y2 in raw_segments:
        dx, dy = x2 - x1, y2 - y1
        l2 = dx * dx + dy * dy
        segments.append((x1, y1, dx, dy, l2, (1.0 / l2) if l2 > 1e-9 else 0.0))

    def inside_triangle(nx: float, ny: float) -> bool:
        if triangle is None:
            return False
        (ax, ay), (bx, by), (cx, cy) = triangle
        d1 = (nx - bx) * (ay - by) - (ax - bx) * (ny - by)
        d2 = (nx - cx) * (by - cy) - (bx - cx) * (ny - cy)
        d3 = (nx - ax) * (cy - ay) - (cx - ax) * (ny - ay)
        has_neg = d1 < 0 or d2 < 0 or d3 < 0
        has_pos = d1 > 0 or d2 > 0 or d3 > 0
        return not (has_neg and has_pos)

    def hit(nx: float, ny: float) -> bool:
        for x1, y1, dx, dy, l2, inv_l2 in segments:
            if l2 <= 1e-9:
                dist = math.hypot(nx - x1, ny - y1)
            else:
                t = ((nx - x1) * dx + (ny - y1) * dy) * inv_l2
                if t < 0.0:
                    t = 0.0
                elif t > 1.0:
                    t = 1.0
                dist = math.hypot(nx - (x1 + t * dx), ny - (y1 + t * dy))
            if dist <= half:
                return True
        for cx, cy, r in rings:
            if abs(math.hypot(nx - cx, ny - cy) - r) <= half:
                return True
        for cx, cy, rx, ry in ellipses:
            if ((nx - cx) / rx) ** 2 + ((ny - cy) / ry) ** 2 <= 1.0:
                return True
        return inside_triangle(nx, ny)

    ss = 4
    inv_count = 1.0 / (ss * ss)
    mask: list[list[float]] = []
    for py in range(size):
        row: list[float] = []
        for px in range(size):
            hits = 0
            for sy in range(ss):
                ny = (py + (sy + 0.5) / ss) / u
                for sx in range(ss):
                    nx = (px + (sx + 0.5) / ss) / u
                    if hit(nx, ny):
                        hits += 1
            row.append(hits * inv_count)
        mask.append(row)
    _ICON_MASK_CACHE[key] = mask
    return mask


def _render_pill_pixels(w: int, h: int, radius: float, fill_rgb: tuple[int, int, int],
                        border_rgb: tuple[int, int, int] | None, bg_rgb: tuple[int, int, int],
                        border_width: float) -> bytearray:
    """用解析距离场逐像素渲染带可选描边的抗锯齿胶囊/圆角矩形。"""
    pixels = bytearray(w * h * 3)
    half_w, half_h = w / 2.0, h / 2.0
    rr = max(0.0, min(radius, half_w, half_h))
    kx, ky = half_w - rr, half_h - rr
    fr, fg, fb = fill_rgb
    gr, gg, gb = bg_rgb
    has_border = border_rgb is not None and border_width > 0
    if has_border:
        br, bg_b, bb = border_rgb  # type: ignore[misc]
    hypot = math.hypot
    # 圆角矩形左右镜像对称：中间大段每行颜色恒定，两侧只算圆角列并镜像填充，
    # 大幅降低每个按钮宽度变化时的逐像素计算耗时。
    use_mid = rr >= 1.0
    mid0 = 0
    if use_mid:
        mid0 = int(math.ceil(rr - 0.5))
        if mid0 < 0:
            mid0 = 0
        elif mid0 > w // 2:
            mid0 = w // 2
    def row_pixel(x: int, qy: float) -> tuple[int, int, int]:
        qx = abs(x + 0.5 - half_w) - kx
        if qx > 0.0 or qy > 0.0:
            ax = qx if qx > 0.0 else 0.0
            ay = qy if qy > 0.0 else 0.0
            d = hypot(ax, ay) - rr
        else:
            d = (qx if qx > qy else qy) - rr
        cov = 0.5 - d
        if cov <= 0.0:
            return gr, gg, gb
        if cov > 1.0:
            cov = 1.0
        if has_border:
            cin = 0.5 - (d + border_width)
            if cin < 0.0:
                cin = 0.0
            elif cin > 1.0:
                cin = 1.0
            wb = cov - cin
            wbg = 1.0 - cov
            return (
                int(gr * wbg + br * wb + fr * cin + 0.5),
                int(gg * wbg + bg_b * wb + fg * cin + 0.5),
                int(gb * wbg + bb * wb + fb * cin + 0.5),
            )
        wbg = 1.0 - cov
        return (
            int(gr * wbg + fr * cov + 0.5),
            int(gg * wbg + fg * cov + 0.5),
            int(gb * wbg + fb * cov + 0.5),
        )
    stride = w * 3
    for y in range(h):
        qy = abs(y + 0.5 - half_h) - ky
        base = y * stride
        if use_mid and mid0 > 0:
            # 两侧圆角列（镜像相同）
            for x in range(mid0):
                cr, cg, cb = row_pixel(x, qy)
                i1 = base + x * 3
                pixels[i1] = cr; pixels[i1 + 1] = cg; pixels[i1 + 2] = cb
                i2 = base + (w - 1 - x) * 3
                pixels[i2] = cr; pixels[i2 + 1] = cg; pixels[i2 + 2] = cb
            # 中间直边区域整行同色，直接整段复制
            cr, cg, cb = row_pixel(mid0, qy)
            span = (w - 2 * mid0) * 3
            if span > 0:
                pixels[base + mid0 * 3: base + mid0 * 3 + span] = bytes((cr, cg, cb)) * (w - 2 * mid0)
        else:
            for x in range(w):
                cr, cg, cb = row_pixel(x, qy)
                i1 = base + x * 3
                pixels[i1] = cr; pixels[i1 + 1] = cg; pixels[i1 + 2] = cb
    return pixels


def _blend_icon_mask(pixels: bytearray, w: int, h: int, ox: int, oy: int,
                     mask: list[list[float]], rgb: tuple[int, int, int]) -> None:
    """按覆盖率蒙版把图标颜色混合进 RGB 像素缓冲区。"""
    r, g, b = rgb
    for my, row in enumerate(mask):
        py = oy + my
        if py < 0 or py >= h:
            continue
        for mx, alpha in enumerate(row):
            if alpha <= 0.0:
                continue
            px = ox + mx
            if px < 0 or px >= w:
                continue
            idx = (py * w + px) * 3
            inv = 1.0 - alpha
            pixels[idx] = int(pixels[idx] * inv + r * alpha + 0.5)
            pixels[idx + 1] = int(pixels[idx + 1] * inv + g * alpha + 0.5)
            pixels[idx + 2] = int(pixels[idx + 2] * inv + b * alpha + 0.5)


def _encode_png_rgb(w: int, h: int, pixels: bytearray) -> bytes:
    """把 RGB 像素缓冲区编码为最小 PNG 字节流（无需 Pillow）。"""
    stride = w * 3
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        raw.extend(pixels[y * stride:(y + 1) * stride])

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes(raw), 4)) + chunk(b"IEND", b"")


def _capture_screen_rgb(x: int, y: int, w: int, h: int) -> tuple[int, int, bytes] | None:
    """用 GDI 抓取屏幕矩形，返回 (宽, 高, RGB 字节)。"""
    if os.name != "nt" or w <= 1 or h <= 1:
        return None
    try:
        from ctypes import wintypes

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        user32.GetDC.restype = wintypes.HDC
        user32.GetDC.argtypes = [wintypes.HWND]
        user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        gdi32.CreateCompatibleDC.restype = wintypes.HDC
        gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
        gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
        gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
        gdi32.SelectObject.restype = wintypes.HGDIOBJ
        gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        gdi32.BitBlt.argtypes = [
            wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD,
        ]
        gdi32.GetDIBits.argtypes = [
            wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
            ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT,
        ]
        gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        gdi32.DeleteDC.argtypes = [wintypes.HDC]

        screen_dc = user32.GetDC(None)
        if not screen_dc:
            return None
        mem_dc = gdi32.CreateCompatibleDC(screen_dc)
        bmp = gdi32.CreateCompatibleBitmap(screen_dc, w, h)
        old = gdi32.SelectObject(mem_dc, bmp)
        try:
            if not gdi32.BitBlt(mem_dc, 0, 0, w, h, screen_dc, x, y, 0x00CC0020 | 0x40000000):
                return None
            bi = BITMAPINFOHEADER()
            bi.biSize = ctypes.sizeof(bi)
            bi.biWidth = w
            bi.biHeight = -h
            bi.biPlanes = 1
            bi.biBitCount = 32
            bi.biCompression = 0
            buf = (ctypes.c_ubyte * (w * h * 4))()
            lines = gdi32.GetDIBits(mem_dc, bmp, 0, h, buf, ctypes.byref(bi), 0)
            if lines != h:
                return None
        finally:
            gdi32.SelectObject(mem_dc, old)
            gdi32.DeleteObject(bmp)
            gdi32.DeleteDC(mem_dc)
            user32.ReleaseDC(None, screen_dc)

        raw = bytes(buf)
        rgb = bytearray(w * h * 3)
        rgb[0::3] = raw[2::4]
        rgb[1::3] = raw[1::4]
        rgb[2::3] = raw[0::4]
        return w, h, bytes(rgb)
    except Exception:
        return None


def _slice_rgb(raw_w: int, raw_h: int, rgb: bytes, x: int, y: int, w: int, h: int) -> bytes:
    """从大块 RGB 缓冲区裁剪矩形区域，越界自动夹取。"""
    x = max(0, min(raw_w, int(x)))
    y = max(0, min(raw_h, int(y)))
    w = max(0, min(raw_w - x, int(w)))
    h = max(0, min(raw_h - y, int(h)))
    if w <= 0 or h <= 0:
        return b""
    stride = raw_w * 3
    return b"".join(rgb[(y + row) * stride + x * 3: (y + row) * stride + (x + w) * 3] for row in range(h))


def _photo_from_rgb(master: tk.Misc, w: int, h: int, rgb: bytes) -> tk.PhotoImage | None:
    """把 RGB 数据写成临时 PPM 文件并加载成 Tk PhotoImage。"""
    if w <= 0 or h <= 0 or len(rgb) < w * h * 3:
        return None
    fd, path = tempfile.mkstemp(prefix="ybzh_snap_", suffix=".ppm")
    try:
        os.close(fd)
        with open(path, "wb") as fh:
            fh.write(b"P6\n%d %d\n255\n" % (w, h))
            fh.write(rgb)
        return tk.PhotoImage(master=master, file=path)
    except Exception:
        return None
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _build_atlas_photos(specs: list[tuple[int, int, int, int]], raw_w: int, raw_h: int, rgb: bytes,
                        master: tk.Misc) -> tuple[dict[tuple[int, int, int, int], tk.PhotoImage], list[tk.PhotoImage]]:
    """把多个裁剪区域拼进一张图集，只加载一次文件，再用 Tk 子图复制快速拆出。"""
    uniq: list[tuple[int, int, int, int]] = []
    seen = set()
    for spec in specs:
        if spec is not None and spec not in seen and spec[2] > 0 and spec[3] > 0:
            seen.add(spec)
            uniq.append(spec)
    if not uniq:
        return {}, []
    max_w = max(spec[2] for spec in uniq)
    atlas_w = max(int(max_w), 1280)
    placements = {}
    cx = cy = row_h = 0
    for spec in uniq:
        w, h = spec[2], spec[3]
        if cx > 0 and cx + w > atlas_w:
            cx = 0
            cy += row_h
            row_h = 0
        placements[spec] = (cx, cy)
        cx += w
        row_h = max(row_h, h)
    atlas_h = max(1, cy + row_h)
    atlas = bytearray(atlas_w * atlas_h * 3)
    dst_stride = atlas_w * 3
    src_stride = raw_w * 3
    for spec in uniq:
        sx, sy, w, h = spec[0], spec[1], spec[2], spec[3]
        dx, dy = placements[spec]
        for row in range(h):
            src0 = (sy + row) * src_stride + sx * 3
            dst0 = (dy + row) * dst_stride + dx * 3
            atlas[dst0:dst0 + w * 3] = rgb[src0:src0 + w * 3]
    atlas_photo = _photo_from_rgb(master, atlas_w, atlas_h, bytes(atlas))
    if atlas_photo is None:
        return {}, []
    result: dict[tuple[int, int, int, int], tk.PhotoImage] = {}
    for spec in uniq:
        dx, dy = placements[spec]
        sub = tk.PhotoImage(master=master)
        try:
            master.tk.call(
                sub.name, "copy", atlas_photo.name,
                "-from", dx, dy, dx + spec[2], dy + spec[3],
            )
        except tk.TclError:
            continue
        result[spec] = sub
    return result, [atlas_photo] + list(result.values())


def _grab_widget_snapshot_photo(widget: tk.Misc, master: tk.Misc) -> tk.PhotoImage | None:
    """用 GDI 抓取控件当前屏幕区域为 PhotoImage，用于侧边栏拖动时的高速位图快照。"""
    try:
        widget.update_idletasks()
        x = int(widget.winfo_rootx())
        y = int(widget.winfo_rooty())
        w = int(widget.winfo_width())
        h = int(widget.winfo_height())
        captured = _capture_screen_rgb(x, y, w, h)
        if captured is None:
            return None
        return _photo_from_rgb(master, w, h, captured[2])
    except Exception:
        return None


def _pill_photo(canvas: tk.Canvas, w: int, h: int, *, fill: str, border: str, bg: str, radius: float,
                border_width: float = 1.0, icon: str = "", icon_color: str = "",
                icon_x: float = 0.0, icon_y: float = 0.0, icon_size: int = 0,
                icon_stroke: float = 1.5) -> tk.PhotoImage:
    """生成并缓存带抗锯齿圆角/描边/图标的位图，供 Canvas 控件直接贴图。"""
    fill_color = fill or bg
    border_color = border or ""
    bw = border_width if border_color else 0.0
    ox, oy = int(round(icon_x)), int(round(icon_y))
    key = (id(canvas.tk), w, h, round(radius, 2), fill_color, border_color, bg, round(bw, 2),
           icon, icon_color if icon else "", ox, oy, int(icon_size), round(icon_stroke, 2))
    cached = _PILL_PHOTO_CACHE.get(key)
    if cached is not None:
        return cached
    pixels = _render_pill_pixels(
        w, h, radius, _color_rgb(canvas, fill_color),
        _color_rgb(canvas, border_color) if border_color else None,
        _color_rgb(canvas, bg), bw,
    )
    if icon and icon_size > 0:
        mask = _icon_alpha_mask(icon, int(icon_size), icon_stroke)
        _blend_icon_mask(pixels, w, h, ox, oy, mask, _color_rgb(canvas, icon_color or fill_color))
    png = _encode_png_rgb(w, h, pixels)
    photo = tk.PhotoImage(master=canvas, data=base64.b64encode(png).decode("ascii"))
    if len(_PILL_PHOTO_CACHE) > 512:
        _PILL_PHOTO_CACHE.clear()
    _PILL_PHOTO_CACHE[key] = photo
    return photo


def _corner_photo(canvas: tk.Canvas, size: int, radius: float, *, fill: str, bg: str, corner: str) -> tk.PhotoImage:
    """生成只有外侧一个角为圆角、其余两边平直的抗锯齿贴片，用于主面板圆角。"""
    s = int(size)
    r = max(0.0, min(float(radius), float(s)))
    key = (id(canvas.tk), s, round(r, 2), fill, bg, corner)
    cached = _CORNER_PHOTO_CACHE.get(key)
    if cached is not None:
        return cached
    fr, fg, fb = _color_rgb(canvas, fill)
    gr, gg, gb = _color_rgb(canvas, bg)
    pixels = bytearray(s * s * 3)
    idx = 0
    for y in range(s):
        yy = y if corner in ("nw", "ne") else s - 1 - y
        for x in range(s):
            xx = x if corner in ("nw", "sw") else s - 1 - x
            if r <= 0.0 or xx >= r or yy >= r:
                cov = 1.0
            else:
                dist = math.hypot(r - (xx + 0.5), r - (yy + 0.5))
                cov = max(0.0, min(1.0, r - dist + 0.5))
            wbg = 1.0 - cov
            pixels[idx] = int(gr * wbg + fr * cov + 0.5)
            pixels[idx + 1] = int(gg * wbg + fg * cov + 0.5)
            pixels[idx + 2] = int(gb * wbg + fb * cov + 0.5)
            idx += 3
    png = _encode_png_rgb(s, s, pixels)
    photo = tk.PhotoImage(master=canvas, data=base64.b64encode(png).decode("ascii"))
    if len(_CORNER_PHOTO_CACHE) > 64:
        _CORNER_PHOTO_CACHE.clear()
    _CORNER_PHOTO_CACHE[key] = photo
    return photo
