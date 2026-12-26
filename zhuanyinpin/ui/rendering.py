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


# ----------------------------------------------------------------------------
# 图标造型定义：矢量（draw_icon）与位图（_icon_alpha_mask）两条渲染路径共用同一套几何，
# 保证同一图标在菜单、按钮、徽章里形状完全一致。
# ----------------------------------------------------------------------------
_ICON_RING_R = 5.4            # help / info 外圈半径
_ICON_DOT_R = 0.8             # help / info 圆点半径
_HELP_HOOK = [
    (5.85, 6.05), (6.15, 5.1), (6.95, 4.5), (8.0, 4.35), (9.05, 4.6),
    (9.8, 5.4), (9.9, 6.45), (9.35, 7.25), (8.55, 7.8), (8.12, 8.45), (8.0, 9.55),
]
_HELP_DOT = (8.0, 11.3, _ICON_DOT_R, _ICON_DOT_R)     # cx, cy, rx, ry
_INFO_STEM = ((8.0, 7.55), (8.0, 11.6))
_INFO_DOT = (8.0, 5.1, _ICON_DOT_R, _ICON_DOT_R)
_FILE_LINES = (((5.9, 8.5), (10.1, 8.5)), ((5.9, 10.9), (10.1, 10.9)))
_HEART_POINTS = [
    (8.0, 13.1), (4.4, 10.0), (2.6, 7.5), (2.5, 5.5), (3.5, 4.1),
    (5.1, 3.7), (6.7, 4.3), (8.0, 5.7), (9.3, 4.3), (10.9, 3.7),
    (12.5, 4.1), (13.5, 5.5), (13.4, 7.5), (11.6, 10.0),
]
_MESSAGE_BUBBLE = (2.4, 3.8, 13.6, 11.2, 2.2)   # x0, y0, x1, y1, 圆角半径
_MESSAGE_TAIL = [(4.0, 10.6), (4.2, 13.7), (7.1, 10.6)]
_MESSAGE_DOTS = (5.8, 8.0, 10.2)
_MESSAGE_DOT_R = 0.85


def _catmull_rom(points: list[tuple[float, float]], steps: int = 10,
                 closed: bool = False) -> list[tuple[float, float]]:
    """把控制点按 Catmull-Rom 样条加密成折线，两条渲染路径都用它得到同一条平滑曲线。"""
    n = len(points)
    if n < 3 or steps < 1:
        return list(points)
    out: list[tuple[float, float]] = []
    segs = n if closed else n - 1
    for i in range(segs):
        if closed:
            p0, p1, p2, p3 = points[(i - 1) % n], points[i], points[(i + 1) % n], points[(i + 2) % n]
        else:
            p0 = points[i - 1] if i > 0 else points[i]
            p1 = points[i]
            p2 = points[i + 1]
            p3 = points[i + 2] if i + 2 < n else points[i + 1]
        for s in range(steps):
            t = s / steps
            t2 = t * t
            t3 = t2 * t
            out.append((
                0.5 * (2 * p1[0] + (p2[0] - p0[0]) * t
                       + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2
                       + (3 * p1[0] - p0[0] - 3 * p2[0] + p3[0]) * t3),
                0.5 * (2 * p1[1] + (p2[1] - p0[1]) * t
                       + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2
                       + (3 * p1[1] - p0[1] - 3 * p2[1] + p3[1]) * t3),
            ))
    if not closed:
        out.append(points[-1])
    return out


def _flat_to_points(flat: list[float]) -> list[tuple[float, float]]:
    """把 [x1, y1, x2, y2, ...] 形式的坐标序列转成点列表。"""
    return [(flat[i], flat[i + 1]) for i in range(0, len(flat) - 1, 2)]


def _prepare_polygon(points: list[tuple[float, float]]) -> list[tuple[float, float, float, float, float, float, float, float]]:
    """预计算闭合多边形每条边的向量与长度，供逐像素距离计算复用。"""
    segs: list[tuple[float, float, float, float, float, float, float, float]] = []
    n = len(points)
    for i in range(n):
        ax, ay = points[i]
        bx, by = points[(i + 1) % n]
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        segs.append((ax, ay, bx, by, dx, dy, l2, (1.0 / l2) if l2 > 1e-12 else 0.0))
    return segs


def _polygon_signed_distance(nx: float, ny: float,
                             segs: list[tuple[float, float, float, float, float, float, float, float]]) -> float:
    """点到闭合多边形边界的有符号距离（内部为负），用于填充图形的抗锯齿覆盖率。"""
    inside = False
    best = 1e9
    for ax, ay, bx, by, dx, dy, l2, inv_l2 in segs:
        if (ay > ny) != (by > ny) and nx < (bx - ax) * (ny - ay) / (by - ay) + ax:
            inside = not inside
        t = ((nx - ax) * dx + (ny - ay) * dy) * inv_l2
        t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
        d = math.hypot(nx - (ax + t * dx), ny - (ay + t * dy))
        if d < best:
            best = d
    return -best if inside else best


def draw_icon(canvas: tk.Canvas, kind: str, x: float, y: float, size: float, color: str, width: float,
              bg: str = "") -> None:
    """在 16x16 网格上绘制轻量线性图标；bg 仅用于需要“镂空”的图标（如 message 的三个点）。"""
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

    def poly(points: list[tuple[float, float]]) -> None:
        flat: list[float] = []
        for a, b in points:
            flat.extend(P(a, b))
        canvas.create_polygon(flat, fill=color, outline=color, width=width, joinstyle=tk.ROUND)

    def ring() -> None:
        canvas.create_oval(
            *P(8.0 - _ICON_RING_R, 8.0 - _ICON_RING_R), *P(8.0 + _ICON_RING_R, 8.0 + _ICON_RING_R),
            outline=color, width=width,
        )

    def dot(cx: float, cy: float, r: float, fill: str = "") -> None:
        canvas.create_oval(*P(cx - r, cy - r), *P(cx + r, cy + r), fill=fill or color, outline=fill or color)

    def oval(cx: float, cy: float, rx: float, ry: float) -> None:
        canvas.create_oval(*P(cx - rx, cy - ry), *P(cx + rx, cy + ry), fill=color, outline=color)

    if kind == "plus":
        line([(8, 3.2), (8, 12.8)])
        line([(3.2, 8), (12.8, 8)])
    elif kind == "check":
        line([(3.0, 8.15), (6.4, 11.5), (13.0, 4.3)])
    elif kind == "folder":
        line([(1.9, 12.4), (1.9, 3.7), (6.4, 3.7), (8.0, 5.6), (14.1, 5.6), (14.1, 12.4)], closed=True)
    elif kind == "file":
        # 折角文档 + 两条正文线：与“使用说明 / 许可说明”语义一致，小尺寸下也读得出是文档
        line([(3.6, 13.4), (3.6, 2.8), (9.4, 2.8), (12.4, 5.8), (12.4, 13.4)], closed=True)
        line([(9.4, 2.8), (9.4, 5.8), (12.4, 5.8)])
        for a, b in _FILE_LINES:
            line([a, b])
    elif kind == "play":
        poly([(5.2, 3.4), (12.6, 8.0), (5.2, 12.6)])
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
        # 双音符：符头为椭圆，与位图蒙版路径保持一致
        oval(4.5, 11.5, 2.1, 1.7)
        oval(9.9, 10.3, 2.1, 1.7)
        line([(5.7, 11.2), (5.7, 4.2), (11.1, 3.2), (11.1, 10.0)])
    elif kind == "video":
        line([(2.2, 12.8), (2.2, 3.2), (13.8, 3.2), (13.8, 12.8)], closed=True)
        poly([(6.6, 5.6), (10.8, 8.0), (6.6, 10.4)])
    elif kind == "panel":
        line([(3.0, 2.8), (13.0, 2.8), (13.0, 13.2), (3.0, 13.2)], closed=True)
        line([(7.2, 2.8), (7.2, 13.2)])
    elif kind == "text":
        line([(3.2, 13.0), (8.0, 3.0), (12.8, 13.0)])
        line([(5.2, 9.4), (10.8, 9.4)])
    elif kind == "code":
        # 源码/仓库：左右尖括号 + 中间斜杠，小尺寸下依然读得出是「代码」
        line([(6.2, 4.8), (2.9, 8.0), (6.2, 11.2)])
        line([(9.8, 4.8), (13.1, 8.0), (9.8, 11.2)])
        line([(9.1, 3.4), (6.9, 12.6)])
    elif kind == "help":
        # 圆圈 + 平滑问号钩 + 圆点：钩子用 Catmull-Rom 加密折线，与位图路径完全同形
        ring()
        line(_catmull_rom(_HELP_HOOK, steps=10))
        dot(_HELP_DOT[0], _HELP_DOT[1], _HELP_DOT[2])
    elif kind == "info":
        # 圆圈 + 竖线 + 圆点：与问号图标保持同样的圆圈与圆点尺寸
        ring()
        line([_INFO_STEM[0], _INFO_STEM[1]])
        dot(_INFO_DOT[0], _INFO_DOT[1], _INFO_DOT[2])
    elif kind == "heart":
        poly(_catmull_rom(_HEART_POINTS, steps=8, closed=True))
    elif kind == "message":
        if bg:
            x0, y0, x1, y1, r = _MESSAGE_BUBBLE
            poly(_flat_to_points(rounded_rect_points(x0, y0, x1, y1, r)))
            poly(_MESSAGE_TAIL)
            for cx in _MESSAGE_DOTS:
                dot(cx, 7.4, _MESSAGE_DOT_R, fill=bg)
        else:
            line([(2.5, 4.2), (13.5, 4.2), (13.5, 11.0), (7.0, 11.0), (4.2, 13.2), (4.2, 11.0), (2.5, 11.0)], closed=True)
            for cx in _MESSAGE_DOTS:
                dot(cx, 8.0, 0.55)


# ---------------------------------------------------------------- 抗锯齿胶囊按钮渲染
_PILL_PHOTO_CACHE: dict[tuple, tk.PhotoImage] = {}
_CORNER_PHOTO_CACHE: dict[tuple, tk.PhotoImage] = {}
_ICON_MASK_CACHE: dict[tuple, list[list[float]]] = {}
_ICON_PHOTO_CACHE: dict[tuple, tk.PhotoImage] = {}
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


def _raster_supersampled(hit_fn, size: int, u: float, ss: int = 4) -> list[list[float]]:
    """用 ss×ss 超采样把命中判断函数栅格化为 0~1 覆盖率二维数组（仅用于不适合距离场的造型）。"""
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


def _icon_alpha_mask(kind: str, size: int, stroke: float) -> list[list[float]]:
    """把线性图标按解析距离场栅格化为抗锯齿覆盖率蒙版，造型与 draw_icon 完全一致。

    描边（线段/圆环）用连续距离求覆盖率，斜线与圆弧不会出现像素阶梯；填充图形（椭圆、
    多边形）用有符号距离近似，比 4x4 超采样更平滑，也省掉逐像素 16 次命中判断。
    """
    key = (kind, int(size), round(float(stroke), 2))
    cached = _ICON_MASK_CACHE.get(key)
    if cached is not None:
        return cached
    size = max(1, int(size))
    u = size / 16.0
    half = (stroke / 2.0) / u
    hypot = math.hypot

    if kind == "gear":
        # 线性空心齿轮：六瓣圆润外轮廓 + 中心圆环（齿形按极坐标判断，保留超采样）
        def gear_hit(nx: float, ny: float) -> bool:
            dx, dy = nx - 8.0, ny - 8.0
            r = hypot(dx, dy)
            if r < 1.18:
                return False
            if r <= 2.32:
                return True
            if r > 6.2:
                return False
            ang = math.atan2(dy, dx)
            outer = 5.35 + 0.78 * math.cos(6.0 * (ang - math.pi / 6.0))
            return (outer - 1.45) <= r <= outer

        mask = _raster_supersampled(gear_hit, size, u, ss=6)
        _ICON_MASK_CACHE[key] = mask
        return mask

    strokes: list[tuple[float, float, float, float, float, float]] = []
    rings: list[tuple[float, float, float]] = []
    ellipses: list[tuple[float, float, float, float]] = []
    polys: list[list[tuple[float, float, float, float, float, float, float, float]]] = []
    knockouts: list[tuple[float, float, float, float]] = []

    def add_path(points: list[tuple[float, float]], closed: bool = False) -> None:
        pts = list(points)
        if closed:
            pts.append(pts[0])
        for a, b in zip(pts, pts[1:]):
            dx, dy = b[0] - a[0], b[1] - a[1]
            l2 = dx * dx + dy * dy
            strokes.append((a[0], a[1], dx, dy, l2, (1.0 / l2) if l2 > 1e-9 else 0.0))

    def add_poly(points: list[tuple[float, float]]) -> None:
        polys.append(_prepare_polygon(points))

    if kind == "plus":
        add_path([(8, 3.2), (8, 12.8)])
        add_path([(3.2, 8), (12.8, 8)])
    elif kind == "check":
        add_path([(3.0, 8.15), (6.4, 11.5), (13.0, 4.3)])
    elif kind == "folder":
        add_path([(1.9, 12.4), (1.9, 3.7), (6.4, 3.7), (8.0, 5.6), (14.1, 5.6), (14.1, 12.4)], closed=True)
    elif kind == "file":
        # 折角文档 + 两条正文线，与 draw_icon 的 file 完全一致
        add_path([(3.6, 13.4), (3.6, 2.8), (9.4, 2.8), (12.4, 5.8), (12.4, 13.4)], closed=True)
        add_path([(9.4, 2.8), (9.4, 5.8), (12.4, 5.8)])
        for a, b in _FILE_LINES:
            add_path([a, b])
    elif kind == "play":
        add_poly([(5.2, 3.4), (12.6, 8.0), (5.2, 12.6)])
    elif kind == "open":
        add_path([(8.8, 2.8), (13.2, 2.8), (13.2, 7.2)])
        add_path([(13.0, 3.0), (7.4, 8.6)])
        add_path([(11.0, 9.4), (11.0, 13.0), (3.0, 13.0), (3.0, 5.0), (6.6, 5.0)])
    elif kind == "x":
        add_path([(4.2, 4.2), (11.8, 11.8)])
        add_path([(11.8, 4.2), (4.2, 11.8)])
    elif kind == "note":
        ellipses.append((4.5, 11.5, 2.1, 1.7))
        ellipses.append((9.9, 10.3, 2.1, 1.7))
        add_path([(5.7, 11.2), (5.7, 4.2), (11.1, 3.2), (11.1, 10.0)])
    elif kind == "help":
        rings.append((8.0, 8.0, _ICON_RING_R))
        add_path(_catmull_rom(_HELP_HOOK, steps=10))
        ellipses.append(_HELP_DOT)
    elif kind == "info":
        rings.append((8.0, 8.0, _ICON_RING_R))
        add_path([_INFO_STEM[0], _INFO_STEM[1]])
        ellipses.append(_INFO_DOT)
    elif kind == "heart":
        add_poly(_catmull_rom(_HEART_POINTS, steps=8, closed=True))
    elif kind == "message":
        x0, y0, x1, y1, r = _MESSAGE_BUBBLE
        add_poly(_flat_to_points(rounded_rect_points(x0, y0, x1, y1, r)))
        add_poly(_MESSAGE_TAIL)
        for cx in _MESSAGE_DOTS:
            knockouts.append((cx, 7.4, _MESSAGE_DOT_R, _MESSAGE_DOT_R))
    elif kind == "video":
        add_path([(2.2, 12.8), (2.2, 3.2), (13.8, 3.2), (13.8, 12.8)], closed=True)
        add_poly([(6.6, 5.6), (10.8, 8.0), (6.6, 10.4)])
    elif kind == "panel":
        add_path([(3.0, 2.8), (13.0, 2.8), (13.0, 13.2), (3.0, 13.2)], closed=True)
        add_path([(7.2, 2.8), (7.2, 13.2)])
    elif kind == "text":
        add_path([(3.2, 13.0), (8.0, 3.0), (12.8, 13.0)])
        add_path([(5.2, 9.4), (10.8, 9.4)])
    elif kind == "code":
        # 与 draw_icon 的 code 完全一致：左右尖括号 + 中间斜杠
        add_path([(6.2, 4.8), (2.9, 8.0), (6.2, 11.2)])
        add_path([(9.8, 4.8), (13.1, 8.0), (9.8, 11.2)])
        add_path([(9.1, 3.4), (6.9, 12.6)])

    def stroke_cov(nx: float, ny: float) -> float:
        dmin = 1e9
        for x1, y1, dx, dy, l2, inv_l2 in strokes:
            t = ((nx - x1) * dx + (ny - y1) * dy) * inv_l2
            t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
            d = hypot(nx - (x1 + t * dx), ny - (y1 + t * dy))
            if d < dmin:
                dmin = d
        for cx, cy, r in rings:
            d = abs(hypot(nx - cx, ny - cy) - r)
            if d < dmin:
                dmin = d
        return 0.5 + (half - dmin) * u if dmin < 1e8 else 0.0

    def ellipse_cov(nx: float, ny: float, cx: float, cy: float, rx: float, ry: float) -> float:
        """填充椭圆的一阶有符号距离近似（内部为负），用于连续覆盖率。"""
        gx = (nx - cx) / (rx * rx)
        gy = (ny - cy) / (ry * ry)
        grad = hypot(gx, gy)
        if grad <= 1e-9:
            return 1.0
        k = hypot((nx - cx) / rx, (ny - cy) / ry)
        return 0.5 - ((k - 1.0) * k / grad) * u

    has_stroke = bool(strokes or rings)
    inv_u = 1.0 / u
    mask: list[list[float]] = []
    for py in range(size):
        ny = (py + 0.5) * inv_u
        row: list[float] = []
        for px in range(size):
            nx = (px + 0.5) * inv_u
            cov = stroke_cov(nx, ny) if has_stroke else 0.0
            for cx, cy, rx, ry in ellipses:
                c = ellipse_cov(nx, ny, cx, cy, rx, ry)
                if c > cov:
                    cov = c
            for segs in polys:
                c = 0.5 - _polygon_signed_distance(nx, ny, segs) * u
                if c > cov:
                    cov = c
            for cx, cy, rx, ry in knockouts:
                c = 1.0 - ellipse_cov(nx, ny, cx, cy, rx, ry)
                if c < cov:
                    cov = c
            row.append(0.0 if cov <= 0.0 else (1.0 if cov >= 1.0 else cov))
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


def _icon_photo(canvas: tk.Canvas, kind: str, size: int, color: str, bg: str,
                stroke: float = 1.5) -> tk.PhotoImage:
    """生成并缓存「纯色背景 + 抗锯齿图标」位图，造型与胶囊按钮 / 设置内图标完全一致。

    菜单等直接画在 Canvas 上的图标过去用矢量线条绘制，而 Tk 线条不做抗锯齿，斜线与圆弧会出现
    像素阶梯；这里改走与 PillButton 相同的解析距离场蒙版，边缘平滑、形状不变。
    """
    size = max(1, int(size))
    key = (id(canvas.tk), kind, size, color, bg, round(float(stroke), 2))
    cached = _ICON_PHOTO_CACHE.get(key)
    if cached is not None:
        return cached
    mask = _icon_alpha_mask(kind, size, stroke)
    pixels = bytearray(bytes(_color_rgb(canvas, bg)) * (size * size))
    _blend_icon_mask(pixels, size, size, 0, 0, mask, _color_rgb(canvas, color))
    png = _encode_png_rgb(size, size, pixels)
    photo = tk.PhotoImage(master=canvas, data=base64.b64encode(png).decode("ascii"))
    if len(_ICON_PHOTO_CACHE) > 512:
        _ICON_PHOTO_CACHE.clear()
    _ICON_PHOTO_CACHE[key] = photo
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
