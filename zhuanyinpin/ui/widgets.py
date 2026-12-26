"""自定义圆角控件库。

包含 RoundedCard、PillButton、SidebarButton、RoundedMenu、PillSelect、
RoundedEntry、RoundedProgress、PillScrollbar、ModernCheck 等基础控件。
控件统一从 theme 模块同步配色，并使用 rendering 模块生成抗锯齿位图。
"""
from __future__ import annotations

import os
import tkinter as tk
from tkinter import font as tkfont

from ..theme import *
from ..theme import _mix_colors, expose_theme_colors, register_theme_refresh

expose_theme_colors(globals())

from .rendering import (
    _icon_alpha_mask,
    _icon_photo,
    _pill_photo,
    draw_icon,
    draw_round_rect,
    rounded_rect_points,
)


# ============================================================================
# 基础 UI 控件
# ============================================================================

class RoundedCard(tk.Canvas):
    """圆角卡片：Canvas 负责圆角背景与描边，内部 Frame 承载真实控件。"""

    def __init__(self, parent: tk.Widget, *, inset: int, radius: int, fill: str = CARD,
                 outline: str = BORDER, auto_height: bool = True, min_height: int = 0):
        """创建卡片画布与内部 body 容器，并监听尺寸变化重绘圆角背景。"""
        try:
            outer_bg = parent.cget("bg")
        except tk.TclError:
            outer_bg = BG
        super().__init__(parent, bg=outer_bg, highlightthickness=0, bd=0, height=max(1, min_height))
        self._inset = inset
        self._radius = radius
        self._fill = fill
        self._outline = outline
        self._outer_bg = outer_bg
        self._auto_height = auto_height
        self._min_height = min_height
        self._shape_photo: tk.PhotoImage | None = None
        self.body = tk.Frame(self, bg=fill)
        self._win = self.create_window(inset, inset, anchor="nw", window=self.body)
        self._shape_id: int | None = None
        self._last_configure_size: tuple[int, int] | None = None
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, event: tk.Event) -> None:
        """尺寸变化时调整内部容器并重新生成抗锯齿圆角贴图。"""
        w, h = int(event.width), int(event.height)
        if w <= 2 or h <= 2:
            return
        size = (w, h)
        if size == self._last_configure_size:
            return
        self._last_configure_size = size
        self.itemconfigure(self._win, width=max(1, w - 2 * self._inset), height=max(1, h - 2 * self._inset))
        if self._shape_id is not None:
            try:
                self.delete(self._shape_id)
            except tk.TclError:
                pass
        try:
            photo = _pill_photo(
                self, w, h, fill=self._fill, border=self._outline, bg=self._outer_bg,
                radius=self._radius, border_width=1.0,
            )
            self._shape_photo = photo
            self._shape_id = self.create_image(0, 0, anchor="nw", image=photo)
        except Exception:
            self._shape_id = draw_round_rect(
                self, 0.5, 0.5, w - 0.5, h - 0.5, self._radius,
                fill=self._fill, outline=self._outline, width=1,
            )
        self.tag_lower(self._shape_id)

    def sync_height(self) -> None:
        """内容填充完成后调用，让固定高度的卡片贴合内容。"""
        if not self._auto_height:
            return
        self.update_idletasks()
        need = self.body.winfo_reqheight() + 2 * self._inset
        target = max(self._min_height, need)
        if int(float(self.cget("height"))) != int(target):
            self.configure(height=target)


class PillButton(tk.Canvas):
    """胶囊按钮，兼容 ttk.Button 的 configure(state=...) 调用方式。"""

    _PALETTES: dict[str, dict[str, str]] = {}

    @classmethod
    def refresh_palettes(cls) -> None:
        """按当前主题刷新四种按钮样式（primary/soft/outline/ghost）的配色缓存。"""
        cls._PALETTES = {
            "primary": {
                "fill": PRIMARY, "hover": PRIMARY_HOVER, "pressed": PRIMARY_DARK,
                "fg": ON_PRIMARY, "icon": ON_PRIMARY, "border": PRIMARY,
                "disabled_fill": DISABLED_BG, "disabled_fg": DISABLED_FG,
                "disabled_border": DISABLED_BORDER,
            },
            "soft": {
                "fill": PRIMARY_SOFT, "hover": PRIMARY_SOFT_HOVER, "pressed": SOFT_PRESSED,
                "fg": SOFT_FG, "icon": SOFT_FG, "border": SOFT_BORDER,
                "disabled_fill": DISABLED_BG, "disabled_fg": DISABLED_FG,
                "disabled_border": DISABLED_BORDER,
            },
            "outline": {
                "fill": FIELD_BG, "hover": HOVER_BG, "pressed": PRESSED_BG,
                "fg": TEXT_SOFT, "icon": MUTED_ICON, "border": BORDER_STRONG,
                "disabled_fill": FIELD_DISABLED_BG, "disabled_fg": SUBTLE,
                "disabled_border": BORDER_SUBTLE,
            },
            "ghost": {
                "fill": "", "hover": HOVER_BG, "pressed": PRESSED_BG,
                "fg": TEXT_SOFT, "icon": MUTED_ICON, "border": "",
                "disabled_fill": "", "disabled_fg": SUBTLE, "disabled_border": "",
            },
        }

    def __init__(self, parent: tk.Widget, *, text: str, command=None, variant: str = "soft",
                 icon: str | None = None, icon_size: float | None = None, px, font_factory, font_size: float = 12,
                 font_weight: str = "bold", height: float = 38, pad_x: float | None = None,
                 state: str = "normal", min_width: float = 0):
        """创建胶囊按钮并绑定悬停、按下、焦点与键盘事件。"""
        self._px = px
        try:
            outer_bg = parent.cget("bg")
        except tk.TclError:
            outer_bg = CARD
        self._parent_bg = outer_bg
        self._text = text
        self._command = command
        self._variant = variant if variant in self._PALETTES else "soft"
        self._palette = self._PALETTES[self._variant]
        self._state = state
        self._icon = icon
        self._font_tuple = font_factory(font_size, font_weight)
        self._font_obj = tkfont.Font(font=self._font_tuple)
        self._h = px(height)
        if pad_x is None:
            pad_x = {"primary": 22, "soft": 15, "outline": 14, "ghost": 10}.get(self._variant, 14)
        self._pad_x = px(pad_x)
        self._icon_size = px(icon_size if icon_size is not None else 15)
        self._gap = px(6) if (icon and text) else 0
        self._min_width = px(min_width) if min_width else 0
        self._hover = False
        self._pressed = False
        self._focused = False
        self._last_configure_size: tuple[int, int] | None = None
        w = self._calc_width()
        super().__init__(
            parent, width=w, height=self._h, bg=outer_bg, highlightthickness=0, bd=0,
            cursor="hand2" if state != "disabled" else "arrow", takefocus=1,
        )
        self.bind("<Configure>", self._on_size_configure)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.bind("<FocusOut>", lambda _e: self._set_focus(False))
        self.bind("<Return>", lambda _e: self._invoke())
        self.bind("<space>", lambda _e: self._invoke())
        self._redraw()

    def _on_size_configure(self, event) -> None:
        size = (int(event.width), int(event.height))
        if size == self._last_configure_size:
            return
        self._last_configure_size = size
        self._redraw()

    def _calc_width(self) -> int:
        tw = self._font_obj.measure(self._text) if self._text else 0
        w = self._pad_x * 2 + tw
        if self._icon:
            w += self._icon_size + self._gap
        return max(self._min_width, w)

    def configure(self, cnf=None, **kw):
        """兼容 ttk 风格的 state/text 等属性修改并触发重绘。"""
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
            cnf = None
        elif isinstance(cnf, str):
            kw = {cnf: True, **kw}
            cnf = None
        changed = False
        if "state" in kw:
            self._state = str(kw.pop("state"))
            self._pressed = False
            try:
                super().configure(cursor="hand2" if self._state != "disabled" else "arrow")
            except tk.TclError:
                pass
            changed = True
        if "text" in kw:
            self._text = str(kw.pop("text"))
            changed = True
        if cnf is not None:
            super().configure(cnf)
        if kw:
            super().configure(**kw)
        if changed:
            self.configure(width=self._calc_width())
            self._redraw()

    config = configure

    def cget(self, key):
        """读取按钮文本、状态等属性。"""
        if key == "state":
            return self._state
        if key == "text":
            return self._text
        return super().cget(key)

    def set_variant(self, variant: str) -> None:
        """切换按钮样式变体并重新计算尺寸与配色。"""
        if variant in self._PALETTES and variant != self._variant:
            self._variant = variant
            self._palette = self._PALETTES[variant]
            self._redraw()

    def _enabled(self) -> bool:
        return self._state != "disabled"

    def _on_enter(self, _e=None) -> None:
        self._hover = True
        self._redraw()

    def _on_leave(self, _e=None) -> None:
        self._hover = False
        self._pressed = False
        self._redraw()

    def _on_press(self, _e=None) -> None:
        if not self._enabled():
            return
        self._pressed = True
        self._redraw()

    def _on_release(self, event: tk.Event) -> None:
        if not self._enabled():
            return
        was_pressed = self._pressed
        self._pressed = False
        self._redraw()
        if was_pressed and 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height():
            self._invoke()

    def _invoke(self) -> None:
        if self._enabled() and self._command is not None:
            self._command()

    def _set_focus(self, focused: bool) -> None:
        self._focused = focused
        self._redraw()

    def _redraw(self) -> None:
        """重新生成抗锯齿轮廓位图并绘制文字与图标。"""
        try:
            self.delete("all")
            w = self.winfo_width()
            h = self.winfo_height()
        except tk.TclError:
            return
        if w <= 1 or h <= 1:
            w, h = int(float(super().cget("width"))), self._h
        p = self._palette
        if self._enabled():
            if self._pressed:
                fill = p["pressed"] or self._parent_bg
            elif self._hover:
                fill = p["hover"] or self._parent_bg
            else:
                fill = p["fill"] or self._parent_bg
            fg = p["fg"]
            icon_color = p["icon"]
            border = p["border"]
        else:
            fill = p["disabled_fill"] or self._parent_bg
            fg = p["disabled_fg"]
            icon_color = p["disabled_fg"]
            border = p["disabled_border"]
        border_width = 1.0 if border else 0.0
        if self._focused and self._enabled():
            border = FOCUS_RING
            border_width = 2.0

        tw = self._font_obj.measure(self._text) if self._text else 0
        group_w = tw + (self._icon_size + self._gap if self._icon else 0)
        x = (w - group_w) / 2.0
        cy = h / 2.0
        icon_y = cy - self._icon_size / 2.0
        icon_stroke = max(1.5, self._px(1.5))
        if self._icon and self._text:
            # 图标字形在方框内有留白，文字墨迹又略超出测量宽度；按实际墨迹做视觉居中，
            # 让胶囊按钮左右两侧的空白区域一致。
            try:
                mask = _icon_alpha_mask(self._icon, int(self._icon_size), icon_stroke)
                occupied = [col for col in range(len(mask[0]))
                            if any(row[col] > 0.08 for row in mask)]
                if occupied:
                    x -= (occupied[0] + 0.8) / 2.0
            except Exception:
                pass
        try:
            photo = _pill_photo(
                self, w, h, fill=fill, border=border, bg=self._parent_bg,
                radius=h / 2.0, border_width=border_width,
                icon=self._icon or "", icon_color=icon_color,
                icon_x=x, icon_y=icon_y,
                icon_size=self._icon_size if self._icon else 0, icon_stroke=icon_stroke,
            )
            self.create_image(0, 0, anchor="nw", image=photo)
        except Exception:
            # 极端情况下退回普通矢量绘制，保证按钮仍可显示和点击
            if fill != self._parent_bg or border:
                draw_round_rect(self, 0.5, 0.5, w - 0.5, h - 0.5, h / 2.0,
                                fill=fill, outline=border, width=max(1.0, border_width))
            if self._icon:
                draw_icon(self, self._icon, x, icon_y, self._icon_size, icon_color, icon_stroke)
        if self._icon:
            x += self._icon_size + self._gap
        if self._text:
            # 使用同一个 Font 对象测量与绘制，避免点数取整导致文字实际宽度与测量不一致
            self.create_text(x, cy, text=self._text, fill=fg, font=self._font_obj, anchor="w")


PillButton.refresh_palettes()


class SidebarButton(tk.Canvas):
    """侧边栏导航按钮：抗锯齿圆角背景、左对齐图标与文字，支持激活/悬停/禁用。"""

    def __init__(self, parent: tk.Widget, *, text: str, icon: str, command=None, px, font_factory,
                 height: float = 40, radius: float = 10, style: str = "nav", shortcut: str = ""):
        """创建侧边栏导航按钮并绑定鼠标与焦点事件。"""
        self._px = px
        try:
            self._bg = parent.cget("bg")
        except tk.TclError:
            self._bg = SIDEBAR_BG
        self._text = text
        self._icon = icon
        self._command = command
        self._style = style if style in ("nav", "action") else "nav"
        self._shortcut = shortcut
        if self._style == "action":
            self._font_normal = font_factory(13.4, "normal")
            self._font_active = self._font_normal
            self._shortcut_font = font_factory(10.2, "normal")
            self._icon_size = px(16)
            self._icon_gap = px(9)
        else:
            self._font_normal = font_factory(13.2, "normal")
            self._font_active = font_factory(13.2, "bold")
            self._shortcut_font = font_factory(10.2, "normal")
            self._icon_size = px(16)
            self._icon_gap = px(10)
        self._font_normal_obj = tkfont.Font(font=self._font_normal)
        self._font_active_obj = tkfont.Font(font=self._font_active)
        self._shortcut_font_obj = tkfont.Font(font=self._shortcut_font)
        self._h = px(height)
        self._radius = px(radius)
        self._state = "normal"
        self._active = False
        self._hover = False
        self._pressed = False
        self._focused = False
        self._fast_resize = False
        self._fast_bg_item = None
        self._fast_shortcut_item = None
        self._last_configure_size: tuple[int, int] | None = None
        super().__init__(
            parent, width=px(184), height=self._h, bg=self._bg,
            highlightthickness=0, bd=0, cursor="hand2", takefocus=1,
        )
        self.bind("<Configure>", self._on_configure)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.bind("<FocusOut>", lambda _e: self._set_focus(False))
        self.bind("<Return>", lambda _e: self._invoke())
        self.bind("<space>", lambda _e: self._invoke())

    def configure(self, cnf=None, **kw):
        """兼容 ttk 风格的状态/文本修改并触发重绘。"""
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
            cnf = None
        elif isinstance(cnf, str):
            kw = {cnf: True, **kw}
            cnf = None
        changed = False
        if "state" in kw:
            self._state = str(kw.pop("state"))
            self._pressed = False
            try:
                super().configure(cursor="hand2" if self._state != "disabled" else "arrow")
            except tk.TclError:
                pass
            changed = True
        if "text" in kw:
            self._text = str(kw.pop("text"))
            changed = True
        if cnf is not None:
            super().configure(cnf)
        if kw:
            super().configure(**kw)
        if changed:
            self._redraw()

    config = configure

    def cget(self, key):
        """读取侧边栏按钮属性。"""
        if key == "state":
            return self._state
        if key == "text":
            return self._text
        return super().cget(key)

    def set_active(self, active: bool) -> None:
        """设置当前导航按钮的选中态并重绘。"""
        active = bool(active)
        if active != self._active:
            self._active = active
            self._redraw()

    def _enabled(self) -> bool:
        return self._state != "disabled"

    def _on_enter(self, _e=None) -> None:
        self._hover = True
        self._redraw()

    def _on_leave(self, _e=None) -> None:
        self._hover = False
        self._pressed = False
        self._redraw()

    def _on_press(self, _e=None) -> None:
        if not self._enabled():
            return
        self._pressed = True
        self._redraw()

    def _on_release(self, event: tk.Event) -> None:
        if not self._enabled():
            return
        was_pressed = self._pressed
        self._pressed = False
        self._redraw()
        if was_pressed and 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height():
            self._invoke()

    def _invoke(self) -> None:
        if self._enabled() and self._command is not None:
            self._command()

    def _set_focus(self, focused: bool) -> None:
        self._focused = focused
        self._redraw()

    def begin_fast_resize(self) -> None:
        """侧边栏拖动期间用轻量矢量背景代替逐像素抗锯齿贴图，避免每帧重绘卡顿。"""
        if self._fast_resize:
            return
        self._fast_resize = True
        self._redraw()

    def end_fast_resize(self) -> None:
        """结束拖动期间的快速背景绘制，恢复完整抗锯齿渲染。"""
        if not self._fast_resize:
            return
        self._fast_resize = False
        self._fast_bg_item = None
        self._fast_shortcut_item = None
        self._redraw()

    def _on_configure(self, _e=None) -> None:
        if _e is not None and hasattr(_e, "width"):
            size = (int(_e.width), int(_e.height))
            if size == self._last_configure_size:
                return
            self._last_configure_size = size
        if self._fast_resize:
            self._update_fast_geometry()
            return
        self._redraw()

    def _fast_bg_points(self, w: int, h: int, border: bool) -> list[float]:
        x1, y1, x2, y2 = 0.5, 0.5, max(1.5, w - 0.5), max(1.5, h - 0.5)
        r = self._radius
        if border:
            pad = 1.5 + 0.5
            x1 += pad; y1 += pad; x2 -= pad; y2 -= pad
            r = max(0.0, min(r - pad, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
        return rounded_rect_points(x1, y1, max(x1 + 1.0, x2), max(y1 + 1.0, y2), max(0.0, r))

    def _draw_fast_bg(self, w: int, h: int) -> None:
        border = getattr(self, "_fast_border", "")
        fill = getattr(self, "_fast_fill", "")
        # 透明无描边的导航项无需背景图元，宽度变化时零重绘
        if fill == self._bg and not border:
            if self._fast_bg_item is not None:
                try:
                    self.delete(self._fast_bg_item)
                except tk.TclError:
                    pass
                self._fast_bg_item = None
            return
        points = self._fast_bg_points(w, h, bool(border))
        if self._fast_bg_item is not None:
            try:
                self.coords(self._fast_bg_item, *points)
                self.itemconfigure(self._fast_bg_item, fill=fill, outline=border or "")
                self.tag_lower(self._fast_bg_item)
                return
            except tk.TclError:
                self._fast_bg_item = None
        if self._fast_bg_item is not None:
            try:
                self.delete(self._fast_bg_item)
            except tk.TclError:
                pass
        self._fast_bg_item = self.create_polygon(
            points, fill=fill, outline=border or "", width=1.0 if border else 0,
            joinstyle=tk.ROUND,
        )
        self.tag_lower(self._fast_bg_item)

    def _update_fast_geometry(self) -> None:
        try:
            w = self.winfo_width()
            h = self.winfo_height()
            if w <= 1 or h <= 1:
                return
            self._draw_fast_bg(w, h)
            if self._fast_shortcut_item is not None:
                self.coords(self._fast_shortcut_item, w - self._px(14), h / 2.0)
        except tk.TclError:
            pass

    def _redraw(self, *, fast: bool | None = None) -> None:
        """重新绘制按钮背景、图标与文字。"""
        try:
            self.delete("all")
            w = self.winfo_width()
            h = self.winfo_height()
        except tk.TclError:
            return
        if w <= 1 or h <= 1:
            w, h = self._px(184), self._h
        use_fast = self._fast_resize if fast is None else fast
        enabled = self._enabled()
        if self._style == "action":
            # 参考 DeepSeek HARNESS 顶部主按钮：浅灰底、细描边、居中图标文字 + 右侧快捷键
            if not enabled:
                fill, border = self._bg, ""
                text_color, icon_color = DISABLED_FG, DISABLED_FG
            elif self._pressed:
                fill, border = ACTION_PRESSED, ACTION_HOVER_BORDER
                text_color, icon_color = TEXT, TEXT
            elif self._hover:
                fill, border = ACTION_HOVER, ACTION_HOVER_BORDER
                text_color, icon_color = TEXT, TEXT
            else:
                fill, border = ACTION_BG, ACTION_BORDER
                text_color, icon_color = TEXT, TEXT
            if self._focused and enabled:
                border = FOCUS_RING
            label_w = self._font_normal_obj.measure(self._text)
            group_w = self._icon_size + self._icon_gap + label_w
            # 侧边栏内容统一靠左显示
            icon_x = self._px(14)
        else:
            # 导航项：仅选中项显示背景色，其余为无边框按钮；图标与文字靠左对齐
            if not enabled:
                fill, border = self._bg, ""
                text_color, icon_color = SUBTLE, SUBTLE
            elif self._active:
                fill, border = HOVER_BG, ""
                text_color, icon_color = TEXT, TEXT
            elif self._pressed:
                fill, border = PRESSED_BG, ""
                text_color, icon_color = TEXT, TEXT
            elif self._hover:
                fill, border = HOVER_BG, ""
                text_color, icon_color = TEXT, TEXT
            else:
                fill, border = self._bg, ""
                text_color, icon_color = TEXT_SOFT, MUTED_ICON
            if self._focused and enabled and not self._active:
                border = FOCUS_RING
            text_font_obj = self._font_active_obj if self._active else self._font_normal_obj
            label_w = text_font_obj.measure(self._text)
            group_w = self._icon_size + self._icon_gap + label_w
            icon_x = self._px(18)
        icon_y = (h - self._icon_size) / 2.0
        icon_stroke = max(1.5, self._px(1.6))
        self._fast_bg_item = None
        self._fast_shortcut_item = None
        if use_fast:
            self._fast_border = border
            self._fast_fill = fill
            self._fast_bg_item = None
            self._draw_fast_bg(w, h)
            draw_icon(self, self._icon, icon_x, icon_y, self._icon_size, icon_color, icon_stroke)
        else:
            try:
                photo = _pill_photo(
                    self, w, h, fill=fill, border=border, bg=self._bg, radius=self._radius,
                    border_width=1.0 if border else 0.0, icon=self._icon, icon_color=icon_color,
                    icon_x=icon_x, icon_y=icon_y, icon_size=self._icon_size,
                    icon_stroke=icon_stroke,
                )
                self.create_image(0, 0, anchor="nw", image=photo)
            except Exception:
                if fill != self._bg or border:
                    draw_round_rect(self, 0.5, 0.5, w - 0.5, h - 0.5, self._radius,
                                    fill=fill, outline=border, width=1)
                draw_icon(self, self._icon, icon_x, icon_y, self._icon_size, icon_color, icon_stroke)
        text_x = icon_x + self._icon_size + self._icon_gap
        self.create_text(
            text_x, h / 2.0, text=self._text, anchor="w",
            fill=text_color, font=self._font_active_obj if self._active else self._font_normal_obj,
        )
        if self._style == "action" and self._shortcut:
            self._fast_shortcut_item = self.create_text(
                w - self._px(14), h / 2.0, text=self._shortcut, anchor="e",
                fill=SUBTLE, font=self._shortcut_font_obj,
            )

    def _measure_text(self, text: str, font_tuple) -> int:
        try:
            return tkfont.Font(font=font_tuple).measure(text)
        except tk.TclError:
            return len(text) * int(self._px(12))


class RoundedMenu(tk.Toplevel):
    """与主界面风格一致的圆角下拉菜单：图标、悬停态、圆角卡片与描边。"""

    def __init__(self, parent: tk.Misc, *, items: list, px, font_factory, on_close=None):
        """创建自定义圆角下拉菜单窗口并初始化菜单项。"""
        super().__init__(parent)
        self._px = px
        self._items = list(items)
        self._on_close = on_close
        self._closed = False
        self._hover_index: int | None = None
        self._pressed_index: int | None = None
        self._anchor: tk.Widget | None = None
        self._placement = "below"
        self._parent_toplevel = parent.winfo_toplevel()
        self._follow_after: str | None = None
        self._focus_after: str | None = None
        self._topmost_after: str | None = None
        self._poll_after: str | None = None
        self._last_anchor_key: tuple[int, int, int, int] | None = None
        self._bound: list[tuple[tk.Misc, str, str]] = []
        self._font = font_factory(12.0, "normal")
        self._font_obj = tkfont.Font(font=self._font)
        self._outer_pad = px(5)
        self._row_h = px(35)
        self._icon_size = px(16)
        self._icon_gap = px(9)
        self._icon_x = self._outer_pad + px(11)
        self._text_x = self._icon_x + self._icon_size + self._icon_gap
        self._sep_h = px(10)
        self.withdraw()
        self.overrideredirect(True)
        self.configure(bg=BG)
        try:
            self.transient(parent.winfo_toplevel())
        except tk.TclError:
            pass
        try:
            if os.name == "nt":
                # 使用与主界面一致的背景色作为透明色，让圆角外部自然透明
                self.wm_attributes("-transparentcolor", BG)
        except tk.TclError:
            pass

        max_text_w = 0
        for item in self._items:
            if item is None:
                continue
            label = str(item[0])
            try:
                max_text_w = max(max_text_w, self._font_obj.measure(label))
            except tk.TclError:
                max_text_w = max(max_text_w, len(label) * px(12))
        width = max(px(126), max_text_w + self._text_x + px(18))
        height = self._outer_pad * 2
        for item in self._items:
            height += self._sep_h if item is None else self._row_h
        self._menu_w = int(round(width))
        self._menu_h = int(round(height))

        self.canvas = tk.Canvas(
            self, width=self._menu_w, height=self._menu_h, bg=BG, highlightthickness=0, bd=0, takefocus=1,
        )
        self.canvas.pack(fill="both", expand=True)
        self._card_photo = _pill_photo(
            self.canvas, self._menu_w, self._menu_h, fill=CARD, border=BORDER, bg=BG,
            radius=px(12), border_width=1.0,
        )
        self._rows: list[dict | None] = []
        self._render()

        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Escape>", lambda _e: self.close())
        self.bind("<Down>", lambda _e: self._move_hover(1))
        self.bind("<Up>", lambda _e: self._move_hover(-1))
        self.bind("<Return>", lambda _e: self._invoke_hover())
        self.bind("<KP_Enter>", lambda _e: self._invoke_hover())

    @property
    def anchor(self) -> tk.Widget | None:
        return self._anchor

    def _position_near(self, anchor: tk.Widget, placement: str) -> tuple[int, int] | None:
        """按锚点控件计算菜单位置：始终贴靠按钮，放不下时换到另一侧而不是脱离按钮。"""
        px = self._px
        try:
            if not anchor.winfo_exists() or not anchor.winfo_viewable():
                return None
            ax = anchor.winfo_rootx()
            ay = anchor.winfo_rooty()
            aw = anchor.winfo_width()
            ah = anchor.winfo_height()
        except tk.TclError:
            return None
        above = placement.startswith("above")
        right_aligned = placement.endswith("right")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        margin = px(6)
        gap = px(6)

        # 垂直方向：优先按指定方向贴靠按钮，放不下时翻到另一侧
        if above:
            y = ay - self._menu_h - gap
            if y < margin:
                y = ay + ah + px(5)
        else:
            y = ay + ah + px(5)
            if y + self._menu_h > sh - margin:
                y = ay - self._menu_h - gap
        # 两侧都放不下时才退回屏幕内
        y = max(margin, min(int(round(y)), sh - self._menu_h - margin))

        # 水平方向：保持与按钮的贴靠关系，放不下时改为与按钮另一侧对齐
        if right_aligned:
            x = ax + aw - self._menu_w
            if x < margin:
                x = ax
        else:
            x = ax
            if x + self._menu_w > sw - margin:
                x = ax + aw - self._menu_w
        x = max(margin, min(int(round(x)), sw - self._menu_w - margin))
        return x, y

    def _anchor_key(self) -> tuple[int, int, int, int] | None:
        """读取锚点控件当前的屏幕位置与尺寸，用于判断是否需要重新贴靠。"""
        anchor = self._anchor
        if anchor is None:
            return None
        try:
            if not anchor.winfo_exists() or not anchor.winfo_viewable():
                return None
            return (
                int(anchor.winfo_rootx()), int(anchor.winfo_rooty()),
                int(anchor.winfo_width()), int(anchor.winfo_height()),
            )
        except tk.TclError:
            return None

    def _start_anchor_poll(self) -> None:
        """启动锚点跟随轮询：按钮位置变化时立即重新贴靠，保证菜单与按钮强绑定。"""
        if self._closed or self._poll_after is not None:
            return
        try:
            self._poll_after = self.after(120, self._poll_anchor)
        except tk.TclError:
            pass

    def _poll_anchor(self) -> None:
        self._poll_after = None
        if self._closed:
            return
        key = self._anchor_key()
        if key is None:
            self.close()
            return
        if key != self._last_anchor_key:
            self._last_anchor_key = key
            self._reposition()
        self._start_anchor_poll()

    def show_near(self, anchor: tk.Widget, placement: str = "below") -> None:
        """在锚点控件附近显示菜单，并安装跟随移动与失焦关闭绑定。"""
        self._anchor = anchor
        self._placement = placement
        pos = self._position_near(anchor, placement)
        if pos is None:
            self.close()
            return
        x, y = pos
        self.geometry(f"{self._menu_w}x{self._menu_h}+{x}+{y}")
        self.deiconify()
        self.lift()
        try:
            self.attributes("-topmost", True)
            self._topmost_after = self.after(120, self._clear_topmost)
        except tk.TclError:
            pass
        self.focus_force()
        self._activate()
        self._install_follow_bindings()
        self._last_anchor_key = self._anchor_key()
        self._start_anchor_poll()

    def _install_follow_bindings(self) -> None:
        parent = self._parent_toplevel
        bindings = (
            (parent, "<Configure>", self._on_parent_configure),
            (parent, "<ButtonPress-1>", self._on_parent_press),
            (parent, "<Unmap>", self._on_parent_unmap),
            (parent, "<FocusOut>", self._on_parent_focus_out),
            (self, "<FocusOut>", self._on_menu_focus_out),
        )
        for widget, sequence, callback in bindings:
            try:
                funcid = widget.bind(sequence, callback, add="+")
                if funcid:
                    self._bound.append((widget, sequence, funcid))
            except tk.TclError:
                pass

    def _unbind_follow_bindings(self) -> None:
        for widget, sequence, funcid in self._bound:
            try:
                widget.unbind(sequence, funcid)
            except (tk.TclError, TypeError):
                pass
        self._bound.clear()

    def _on_parent_configure(self, event: tk.Event) -> None:
        if self._closed or event.widget is not self._parent_toplevel:
            return
        self._reposition()

    def _reposition(self) -> None:
        self._follow_after = None
        if self._closed:
            return
        try:
            if not self._parent_toplevel.winfo_exists() or not self._parent_toplevel.winfo_viewable():
                self.close()
                return
        except tk.TclError:
            self.close()
            return
        anchor = self._anchor
        if anchor is None:
            return
        pos = self._position_near(anchor, self._placement)
        if pos is None:
            self.close()
            return
        x, y = pos
        try:
            self.geometry(f"{self._menu_w}x{self._menu_h}+{x}+{y}")
        except tk.TclError:
            pass

    def _on_parent_press(self, event: tk.Event) -> None:
        if self._closed:
            return
        anchor = self._anchor
        widget: tk.Misc | None = event.widget
        while widget is not None:
            if widget is anchor:
                return
            widget = getattr(widget, "master", None)
        self.close()

    def _on_parent_unmap(self, event: tk.Event) -> None:
        if not self._closed and event.widget is self._parent_toplevel:
            self.close()

    def _schedule_focus_check(self) -> None:
        if self._closed or self._focus_after is not None:
            return
        try:
            self._focus_after = self.after(100, self._check_focus)
        except tk.TclError:
            pass

    def _on_parent_focus_out(self, event: tk.Event) -> None:
        if not self._closed and event.widget is self._parent_toplevel:
            self._schedule_focus_check()

    def _on_menu_focus_out(self, _event: tk.Event) -> None:
        if not self._closed:
            self._schedule_focus_check()

    def _check_focus(self) -> None:
        self._focus_after = None
        if self._closed:
            return
        try:
            focused = self.focus_get()
        except (tk.TclError, KeyError):
            focused = None
        if focused is not None:
            try:
                top = focused.winfo_toplevel()
                if top is self or top is self._parent_toplevel:
                    return
            except tk.TclError:
                pass
        self.close()

    def _clear_topmost(self) -> None:
        self._topmost_after = None
        if self._closed:
            return
        try:
            self.attributes("-topmost", False)
        except tk.TclError:
            pass

    def _activate(self) -> None:
        if self._closed:
            return
        try:
            self.canvas.focus_set()
        except tk.TclError:
            pass

    def _build_rows(self) -> list[dict]:
        rows: list[dict] = []
        y = float(self._outer_pad)
        left = float(self._outer_pad)
        right = float(self._menu_w - self._outer_pad)
        for item in self._items:
            if item is None:
                rows.append({"sep": True, "y0": y, "y1": y + self._sep_h})
                y += self._sep_h
                continue
            label, icon, callback = item[0], item[1], item[2]
            rows.append({
                "sep": False, "label": str(label), "icon": str(icon), "callback": callback,
                "x0": left, "x1": right, "y0": y, "y1": y + self._row_h, "h": self._row_h,
            })
            y += self._row_h
        return rows

    def _render(self) -> None:
        try:
            c = self.canvas
            c.delete("all")
            c.create_image(0, 0, anchor="nw", image=self._card_photo)
        except tk.TclError:
            return
        self._rows = self._build_rows()
        row_w = max(1, self._menu_w - 2 * self._outer_pad)
        hover_photo = _pill_photo(
            c, row_w, self._row_h, fill=HOVER_BG, border="", bg=CARD,
            radius=self._px(8), border_width=0.0,
        )
        for idx, row in enumerate(self._rows):
            if row["sep"]:
                yy = (row["y0"] + row["y1"]) / 2.0
                c.create_line(
                    self._px(12), yy, self._menu_w - self._px(12), yy, fill=HAIRLINE, width=1,
                )
                continue
            hovered = idx == self._hover_index
            if hovered:
                c.create_image(self._outer_pad, row["y0"], anchor="nw", image=hover_photo)
            icon_x = self._icon_x
            icon_y = (row["y0"] + row["y1"] - self._icon_size) / 2.0
            icon_color = TEXT if hovered else MUTED_ICON
            text_color = TEXT if hovered else TEXT_SOFT
            icon_stroke = max(1.5, self._px(1.6))
            # 与胶囊按钮、设置内图标走同一条抗锯齿蒙版路径，避免矢量线条的像素阶梯
            try:
                icon_photo = _icon_photo(
                    c, row["icon"], self._icon_size, icon_color,
                    HOVER_BG if hovered else CARD, icon_stroke,
                )
                c.create_image(int(round(icon_x)), int(round(icon_y)), anchor="nw", image=icon_photo)
            except Exception:
                draw_icon(c, row["icon"], icon_x, icon_y, self._icon_size, icon_color, icon_stroke)
            c.create_text(
                self._text_x, (row["y0"] + row["y1"]) / 2.0,
                text=row["label"], anchor="w", fill=text_color, font=self._font,
            )

    def _hit(self, y: float) -> int | None:
        for idx, row in enumerate(self._rows):
            if row["sep"]:
                continue
            if row["y0"] <= y < row["y1"]:
                return idx
        return None

    def _on_motion(self, event: tk.Event) -> None:
        idx = self._hit(event.y)
        if idx != self._hover_index:
            self._hover_index = idx
            self._render()

    def _on_leave(self, _event: tk.Event) -> None:
        if self._hover_index is not None and self._pressed_index is None:
            self._hover_index = None
            self._render()

    def _on_press(self, event: tk.Event) -> None:
        idx = self._hit(event.y)
        self._pressed_index = idx
        if idx is not None and idx != self._hover_index:
            self._hover_index = idx
            self._render()

    def _on_release(self, event: tk.Event) -> None:
        idx = self._hit(event.y)
        pressed = self._pressed_index
        self._pressed_index = None
        if idx is None:
            self.close()
            return
        if pressed == idx:
            row = self._rows[idx]
            callback = row["callback"]
            self.close()
            if callback is not None:
                callback()

    def _move_hover(self, step: int) -> None:
        selectable = [i for i, row in enumerate(self._rows) if not row["sep"]]
        if not selectable:
            return
        if self._hover_index in selectable:
            pos = selectable.index(self._hover_index)
            pos = (pos + step) % len(selectable)
        else:
            pos = 0 if step > 0 else len(selectable) - 1
        self._hover_index = selectable[pos]
        self._render()

    def _invoke_hover(self) -> None:
        if self._hover_index is None or self._hover_index >= len(self._rows):
            return
        row = self._rows[self._hover_index]
        if row["sep"]:
            return
        callback = row["callback"]
        self.close()
        if callback is not None:
            callback()

    def close(self) -> None:
        """关闭菜单窗口并清理所有跟随与焦点绑定。"""
        if self._closed:
            return
        self._closed = True
        for attr in ("_follow_after", "_focus_after", "_topmost_after", "_poll_after"):
            after_id = getattr(self, attr, None)
            setattr(self, attr, None)
            if after_id is not None:
                try:
                    self.after_cancel(after_id)
                except tk.TclError:
                    pass
        self._unbind_follow_bindings()
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self._anchor = None
        try:
            self.destroy()
        except tk.TclError:
            pass
        callback = self._on_close
        self._on_close = None
        if callback is not None:
            callback()


class PillSelectPopup(tk.Toplevel):
    """与设置界面一致的圆角下拉选项面板：白色圆角卡片、选中勾选与悬停反馈。"""

    def __init__(self, anchor: tk.Widget, *, values: list[str], current: str, on_select, on_close,
                 px, font_factory):
        """创建下拉选项面板并绑定窗口焦点事件。"""
        super().__init__(anchor)
        self._anchor = anchor
        self._values = list(values)
        self._current = current
        self._on_select = on_select
        self._on_close = on_close
        self._px = px
        self._closed = False
        self._hover_index: int | None = None
        self._pressed_index: int | None = None
        self._parent_toplevel = anchor.winfo_toplevel()
        self._bound: list[tuple[tk.Misc, str, str]] = []
        self._sync_after: str | None = None
        self._focus_after: str | None = None
        self._topmost_after: str | None = None
        self._previous_grab: tk.Misc | None = None
        self._font = font_factory(12)
        self._font_obj = tkfont.Font(font=self._font)
        self._outer_pad = px(5)
        self._row_h = px(34)
        self._row_radius = px(8)
        self._check_size = px(12)
        self._check_x = self._outer_pad + px(13)
        self._text_x = self._outer_pad + px(32)
        self._gap = px(5)

        self.withdraw()
        self.overrideredirect(True)
        self.configure(bg=BG)
        try:
            self.transient(self._parent_toplevel)
        except tk.TclError:
            pass
        try:
            if os.name == "nt":
                self.wm_attributes("-transparentcolor", BG)
        except tk.TclError:
            pass

        max_text_w = 0
        for value in self._values:
            try:
                max_text_w = max(max_text_w, self._font_obj.measure(value))
            except tk.TclError:
                max_text_w = max(max_text_w, len(value) * px(12))
        try:
            anchor_w = int(anchor.winfo_width())
        except tk.TclError:
            anchor_w = px(176)
        if anchor_w <= 1:
            anchor_w = px(176)
        self._menu_w = int(round(max(anchor_w, max_text_w + self._text_x + px(14))))
        self._menu_h = int(round(self._outer_pad * 2 + self._row_h * len(self._values)))
        if current in self._values:
            self._hover_index = self._values.index(current)

        self.canvas = tk.Canvas(
            self, width=self._menu_w, height=self._menu_h, bg=BG, highlightthickness=0, bd=0, takefocus=1,
        )
        self.canvas.pack(fill="both", expand=True)
        self._card_photo = _pill_photo(
            self.canvas, self._menu_w, self._menu_h, fill=CARD, border=BORDER_STRONG, bg=BG,
            radius=px(12), border_width=1.0,
        )
        self._hover_photo = _pill_photo(
            self.canvas, self._menu_w - 2 * self._outer_pad, self._row_h, fill=HOVER_BG, border="", bg=CARD,
            radius=self._row_radius, border_width=0.0,
        )
        self._selected_photo = _pill_photo(
            self.canvas, self._menu_w - 2 * self._outer_pad, self._row_h, fill=PRIMARY_SOFT, border="", bg=CARD,
            radius=self._row_radius, border_width=0.0,
        )
        self._selected_hover_photo = _pill_photo(
            self.canvas, self._menu_w - 2 * self._outer_pad, self._row_h, fill=PRIMARY_SOFT_HOVER, border="", bg=CARD,
            radius=self._row_radius, border_width=0.0,
        )
        self._render()

        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Escape>", lambda _e: self.close())
        self.bind("<Down>", lambda _e: self._move_hover(1))
        self.bind("<Up>", lambda _e: self._move_hover(-1))
        self.bind("<Home>", lambda _e: self._set_hover(0))
        self.bind("<End>", lambda _e: self._set_hover(len(self._values) - 1))
        self.bind("<Return>", lambda _e: self._invoke_hover())
        self.bind("<KP_Enter>", lambda _e: self._invoke_hover())
        self.bind("<Tab>", lambda _e: self.close())
        self.bind("<FocusOut>", self._on_self_focus_out)

        self._show()

    def _compute_position(self) -> tuple[int, int] | None:
        px = self._px
        try:
            if not self._anchor.winfo_exists() or not self._anchor.winfo_viewable():
                return None
            ax = self._anchor.winfo_rootx()
            ay = self._anchor.winfo_rooty()
            aw = self._anchor.winfo_width()
            ah = self._anchor.winfo_height()
        except tk.TclError:
            return None
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        x = ax
        if x + self._menu_w > sw - px(6):
            # 右侧放不下时改为与按钮右边缘对齐，保持面板与按钮贴靠
            x = ax + aw - self._menu_w
        below_y = ay + ah + self._gap
        above_y = ay - self._gap - self._menu_h
        if below_y + self._menu_h <= sh - px(8):
            y = below_y
        elif above_y >= px(8):
            y = above_y
        else:
            y = below_y if (sh - below_y) >= above_y else above_y
        x = max(px(6), min(int(round(x)), sw - self._menu_w - px(6)))
        y = max(px(6), min(int(round(y)), sh - self._menu_h - px(6)))
        return x, y

    def _show(self) -> None:
        """计算位置后显示选项面板。"""
        pos = self._compute_position()
        if pos is None:
            self.close()
            return
        x, y = pos
        self.geometry(f"{self._menu_w}x{self._menu_h}+{x}+{y}")
        self.deiconify()
        self.lift()
        try:
            self.attributes("-topmost", True)
            self._topmost_after = self.after(120, self._clear_topmost)
        except tk.TclError:
            pass
        self._previous_grab = self.grab_current()
        try:
            self.update_idletasks()
            self.grab_set()
        except tk.TclError:
            pass
        try:
            self.canvas.focus_force()
        except tk.TclError:
            pass
        self._install_bindings()
        self._schedule_sync()

    def _clear_topmost(self) -> None:
        self._topmost_after = None
        if self._closed:
            return
        try:
            self.attributes("-topmost", False)
        except tk.TclError:
            pass

    def _install_bindings(self) -> None:
        bindings = (
            (self._parent_toplevel, "<Configure>", self._on_parent_configure),
            (self._parent_toplevel, "<ButtonPress-1>", self._on_parent_press),
            (self._parent_toplevel, "<Unmap>", self._on_parent_unmap),
            (self._parent_toplevel, "<FocusOut>", self._on_parent_focus_out),
        )
        for widget, sequence, callback in bindings:
            try:
                funcid = widget.bind(sequence, callback, add="+")
                if funcid:
                    self._bound.append((widget, sequence, funcid))
            except tk.TclError:
                pass

    def _unbind_all(self) -> None:
        for widget, sequence, funcid in self._bound:
            try:
                widget.unbind(sequence, funcid)
            except (tk.TclError, TypeError):
                pass
        self._bound.clear()

    def _on_parent_configure(self, event: tk.Event) -> None:
        if not self._closed and event.widget is self._parent_toplevel:
            self._reposition()

    def _on_parent_press(self, event: tk.Event) -> None:
        if self._closed:
            return
        widget: tk.Misc | None = event.widget
        while widget is not None:
            if widget is self._anchor:
                return
            widget = getattr(widget, "master", None)
        self.close()

    def _on_parent_unmap(self, event: tk.Event) -> None:
        if not self._closed and event.widget is self._parent_toplevel:
            self.close()

    def _reposition(self) -> None:
        if self._closed:
            return
        pos = self._compute_position()
        if pos is None:
            self.close()
            return
        x, y = pos
        try:
            self.geometry(f"{self._menu_w}x{self._menu_h}+{x}+{y}")
        except tk.TclError:
            pass

    def _schedule_sync(self) -> None:
        if self._closed or self._sync_after is not None:
            return
        try:
            self._sync_after = self.after(90, self._sync_position)
        except tk.TclError:
            pass

    def _sync_position(self) -> None:
        self._sync_after = None
        if self._closed:
            return
        try:
            if not self._anchor.winfo_exists() or not self._anchor.winfo_viewable():
                self.close()
                return
            ay = self._anchor.winfo_rooty()
            ah = self._anchor.winfo_height()
            sh = self.winfo_screenheight()
            if ay + ah < 0 or ay > sh:
                self.close()
                return
        except tk.TclError:
            self.close()
            return
        self._reposition()
        self._schedule_sync()

    def _on_parent_focus_out(self, event: tk.Event) -> None:
        if not self._closed and event.widget is self._parent_toplevel:
            self._schedule_focus_check()

    def _on_self_focus_out(self, _event: tk.Event) -> None:
        if not self._closed:
            self._schedule_focus_check()

    def _schedule_focus_check(self) -> None:
        if self._closed or self._focus_after is not None:
            return
        try:
            self._focus_after = self.after(110, self._check_focus)
        except tk.TclError:
            pass

    def _check_focus(self) -> None:
        self._focus_after = None
        if self._closed:
            return
        try:
            focused = self.focus_get()
        except (tk.TclError, KeyError):
            focused = None
        if focused is not None:
            try:
                top = focused.winfo_toplevel()
                if top is self or top is self._parent_toplevel:
                    return
            except tk.TclError:
                pass
        self.close()

    def _render(self) -> None:
        try:
            c = self.canvas
            c.delete("all")
            c.create_image(0, 0, anchor="nw", image=self._card_photo)
            px = self._px
            left = float(self._outer_pad)
            for idx, value in enumerate(self._values):
                y0 = float(self._outer_pad + idx * self._row_h)
                selected = value == self._current
                hovered = idx == self._hover_index
                if selected:
                    photo = self._selected_hover_photo if hovered else self._selected_photo
                    c.create_image(left, y0, anchor="nw", image=photo)
                elif hovered:
                    c.create_image(left, y0, anchor="nw", image=self._hover_photo)
                if selected:
                    cs = int(round(self._check_size))
                    cx = int(round(self._check_x))
                    cy = int(round(y0 + (self._row_h - self._check_size) / 2.0))
                    check_bg = PRIMARY_SOFT_HOVER if hovered else PRIMARY_SOFT
                    check_photo = _pill_photo(
                        c, cs, cs, fill=check_bg, border="", bg=check_bg,
                        radius=0.0, border_width=0.0,
                        icon="check", icon_color=PRIMARY,
                        icon_x=0, icon_y=0, icon_size=cs,
                        icon_stroke=max(1.5, px(1.9)),
                    )
                    self._check_photo = check_photo
                    c.create_image(cx, cy, anchor="nw", image=check_photo)
                text_color = PRIMARY if selected else (TEXT if hovered else TEXT_SOFT)
                c.create_text(
                    self._text_x, y0 + self._row_h / 2.0, text=value, anchor="w",
                    fill=text_color, font=self._font,
                )
        except tk.TclError:
            return

    def _hit(self, x: float, y: float) -> int | None:
        if x < self._outer_pad or x > self._menu_w - self._outer_pad:
            return None
        rel = y - self._outer_pad
        if rel < 0:
            return None
        idx = int(rel // self._row_h)
        if 0 <= idx < len(self._values):
            return idx
        return None

    def _on_motion(self, event: tk.Event) -> None:
        idx = self._hit(event.x, event.y)
        if idx != self._hover_index:
            self._hover_index = idx
            self._render()

    def _on_leave(self, _event: tk.Event) -> None:
        if self._pressed_index is None and self._hover_index is not None:
            self._hover_index = None
            self._render()

    def _on_press(self, event: tk.Event) -> None:
        idx = self._hit(event.x, event.y)
        if idx is None:
            self._pressed_index = None
            self.close()
            return
        self._pressed_index = idx
        if idx != self._hover_index:
            self._hover_index = idx
            self._render()

    def _on_release(self, event: tk.Event) -> None:
        idx = self._hit(event.x, event.y)
        pressed = self._pressed_index
        self._pressed_index = None
        if idx is None:
            return
        if pressed == idx:
            value = self._values[idx]
            self.close()
            if self._on_select is not None:
                self._on_select(value)

    def _set_hover(self, idx: int | None) -> None:
        if idx is not None and 0 <= idx < len(self._values):
            if idx != self._hover_index:
                self._hover_index = idx
                self._render()
        return "break"

    def _move_hover(self, step: int) -> str:
        count = len(self._values)
        if count:
            if self._hover_index is None:
                pos = 0 if step > 0 else count - 1
            else:
                pos = (self._hover_index + step) % count
            self._set_hover(pos)
        return "break"

    def _invoke_hover(self) -> str:
        idx = self._hover_index
        if idx is not None and 0 <= idx < len(self._values):
            value = self._values[idx]
            self.close()
            if self._on_select is not None:
                self._on_select(value)
        return "break"

    def close(self) -> None:
        """关闭选项面板并清理绑定。"""
        if self._closed:
            return
        self._closed = True
        for attr in ("_sync_after", "_focus_after", "_topmost_after"):
            after_id = getattr(self, attr, None)
            setattr(self, attr, None)
            if after_id is not None:
                try:
                    self.after_cancel(after_id)
                except tk.TclError:
                    pass
        self._unbind_all()
        try:
            self.grab_release()
        except tk.TclError:
            pass
        previous = self._previous_grab
        self._previous_grab = None
        if previous is not None:
            try:
                if previous.winfo_exists() and previous.winfo_viewable():
                    previous.grab_set()
            except tk.TclError:
                pass
        try:
            if self._anchor.winfo_exists():
                self._anchor.focus_set()
        except tk.TclError:
            pass
        try:
            self.destroy()
        except tk.TclError:
            pass
        callback = self._on_close
        self._on_close = None
        self._anchor = None
        if callback is not None:
            callback()


class PillSelect(tk.Canvas):
    """圆角下拉选择器，兼容 ttk.Combobox 的 state=readonly/disabled 用法。"""

    def __init__(self, parent: tk.Widget, *, variable: tk.StringVar, values: list[str], px, font_factory,
                 width: float = 176, height: float = 38, state: str = "readonly"):
        """创建圆角下拉选择控件并绑定点击与焦点事件。"""
        try:
            outer_bg = parent.cget("bg")
        except tk.TclError:
            outer_bg = CARD
        self._px = px
        self._outer_bg = outer_bg
        self.variable = variable
        self.values = list(values)
        self._state = state
        self._hover = False
        self._focused = False
        self._menu_open = False
        self._menu: PillSelectPopup | None = None
        self._font_factory = font_factory
        self._font_tuple = font_factory(12)
        self._font_obj = tkfont.Font(font=self._font_tuple)
        self._h = px(height)
        super().__init__(
            parent, width=px(width), height=self._h, bg=outer_bg, highlightthickness=0, bd=0,
            cursor="hand2" if state != "disabled" else "arrow", takefocus=1,
        )
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Button-1>", self._open_menu)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.bind("<FocusOut>", lambda _e: self._set_focus(False))
        self.bind("<space>", self._open_menu)
        self.bind("<Destroy>", self._on_destroy)
        self._trace = variable.trace_add("write", lambda *_: self._redraw())
        self._redraw()

    def configure(self, cnf=None, **kw):
        """兼容 ttk 风格修改选项列表、当前值或状态。"""
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
            cnf = None
        changed = False
        if "state" in kw:
            self._state = str(kw.pop("state"))
            try:
                super().configure(cursor="hand2" if self._state != "disabled" else "arrow")
            except tk.TclError:
                pass
            changed = True
        if cnf is not None:
            super().configure(cnf)
        if kw:
            super().configure(**kw)
        if changed:
            self._redraw()

    config = configure

    def cget(self, key):
        """读取下拉框属性。"""
        if key == "state":
            return self._state
        return super().cget(key)

    def get(self) -> str:
        """返回当前选中的选项文本。"""
        return self.variable.get()

    def set(self, value: str) -> None:
        """设置当前选中项并刷新显示。"""
        self.variable.set(value)

    def _enabled(self) -> bool:
        return self._state != "disabled"

    def _on_enter(self, _e=None) -> None:
        self._hover = True
        self._redraw()

    def _on_leave(self, _e=None) -> None:
        self._hover = False
        self._redraw()

    def _set_focus(self, focused: bool) -> None:
        self._focused = focused
        self._redraw()

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        menu = self._menu
        self._menu = None
        self._menu_open = False
        if menu is not None:
            try:
                menu.close()
            except tk.TclError:
                pass

    def _on_popup_closed(self) -> None:
        self._menu = None
        self._menu_open = False
        self._redraw()

    def _open_menu(self, _e=None) -> str:
        """打开与该下拉框关联的选项面板。"""
        if not self._enabled():
            return "break"
        menu = self._menu
        if menu is not None and not menu._closed:
            menu.close()
            return "break"
        self._menu_open = True
        self._redraw()

        def select_value(value: str) -> None:
            self.variable.set(value)

        self._menu = PillSelectPopup(
            self, values=self.values, current=self.variable.get(),
            on_select=select_value, on_close=self._on_popup_closed,
            px=self._px, font_factory=self._font_factory,
        )
        return "break"

    def _redraw(self) -> None:
        try:
            self.delete("all")
            w = self.winfo_width()
            h = self.winfo_height()
            if w <= 1 or h <= 1:
                w, h = self._px(176), self._h
            enabled = self._enabled()
            fill = FIELD_BG if enabled else FIELD_DISABLED_BG
            active = self._focused or self._menu_open
            if not enabled:
                border, fg = BORDER_SUBTLE, SUBTLE
            elif active:
                border, fg = PRIMARY, TEXT
            elif self._hover:
                border, fg = BORDER_STRONG, TEXT
            else:
                border, fg = BORDER, TEXT
            try:
                photo = _pill_photo(
                    self, int(round(w)), int(round(h)), fill=fill, border=border,
                    bg=self._outer_bg, radius=self._px(10),
                    border_width=2.0 if active else 1.0,
                )
                self._shape_photo = photo
                self.create_image(0, 0, anchor="nw", image=photo)
            except Exception:
                draw_round_rect(self, 0.5, 0.5, w - 0.5, h - 0.5, self._px(10), fill=fill, outline=border,
                                width=2 if active else 1)
            px = self._px
            pad = px(14)
            self.create_text(pad, h / 2.0, text=self.variable.get(), fill=fg, font=self._font_tuple, anchor="w")
            arrow_half = px(4)
            cx = w - pad - arrow_half
            cy = h / 2.0
            chevron = SUBTLE if not enabled else (PRIMARY if self._menu_open else MUTED)
            if self._menu_open:
                self.create_line(cx - arrow_half, cy + px(2), cx, cy - px(2.5), cx + arrow_half, cy + px(2),
                                 fill=chevron, width=max(1.5, px(1.6)), capstyle=tk.ROUND, joinstyle=tk.ROUND)
            else:
                self.create_line(cx - arrow_half, cy - px(2), cx, cy + px(2.5), cx + arrow_half, cy - px(2),
                                 fill=chevron, width=max(1.5, px(1.6)), capstyle=tk.ROUND, joinstyle=tk.ROUND)
        except tk.TclError:
            return


class RoundedEntry(tk.Canvas):
    """圆角输入框容器，对上层提供与原 Entry 一致的 bind / configure 接口。"""

    def __init__(self, parent: tk.Widget, *, textvariable: tk.StringVar, px, font_factory, placeholder: str = ""):
        """创建圆角输入框，内部使用真实 Entry 处理输入与占位提示。"""
        try:
            outer_bg = parent.cget("bg")
        except tk.TclError:
            outer_bg = CARD
        self._px = px
        self._outer_bg = outer_bg
        self._state = "normal"
        self._focused = False
        self._h = px(36)
        self._textvar = textvariable
        self._placeholder_text = placeholder
        super().__init__(parent, height=self._h, bg=outer_bg, highlightthickness=0, bd=0)
        # 使用抗锯齿位图绘制圆角底板，避免 Tk Canvas 描边在聚焦态出现阶梯锯齿。
        self._shape_win = self.create_image(0, 0, anchor="nw", tags=("shape",))
        self._shape_photo: tk.PhotoImage | None = None
        self.entry = tk.Entry(
            self, textvariable=textvariable, bd=0, relief="flat",
            bg=FIELD_BG, fg=TEXT, disabledbackground=FIELD_DISABLED_BG, disabledforeground=SUBTLE,
            insertbackground=TEXT, font=font_factory(12), highlightthickness=0,
            selectbackground=PRIMARY_SOFT, selectforeground=TEXT,
        )
        self._win = self.create_window(
            px(14), self._h / 2.0, anchor="w", window=self.entry, height=max(1, self._h - px(5) * 2),
        )
        self._ph_label = tk.Label(
            self, text=placeholder, bg=FIELD_BG, fg=SUBTLE, font=font_factory(12),
            anchor="w", padx=0, pady=0, bd=0, highlightthickness=0, cursor="xterm",
        )
        self._ph_win = self.create_window(
            px(14), self._h / 2.0, anchor="w", window=self._ph_label, state="hidden",
            height=max(1, self._h - px(5) * 2),
        )
        self._ph_label.bind("<Button-1>", self._on_placeholder_click)
        self._var_trace = textvariable.trace_add("write", self._on_text_changed) if placeholder else None
        super().bind("<Destroy>", self._on_destroy, add="+")
        super().bind("<Configure>", self._on_configure)
        self.entry.bind("<FocusIn>", self._on_focus_in)
        self.entry.bind("<FocusOut>", self._on_focus_out)
        self._redraw()
        self._sync_placeholder()

    def _on_placeholder_click(self, _e=None):
        try:
            if self._state != "disabled":
                self.entry.focus_set()
        except tk.TclError:
            pass
        return "break"

    def _on_text_changed(self, *_args) -> None:
        self._sync_placeholder()

    def _on_destroy(self, event=None) -> None:
        if event is not None and event.widget is not self:
            return
        trace_id = getattr(self, "_var_trace", None)
        if trace_id is not None:
            try:
                self._textvar.trace_remove("write", trace_id)
            except Exception:
                pass
            self._var_trace = None

    def _sync_placeholder(self) -> None:
        if not self._placeholder_text:
            return
        try:
            show = (
                self._state != "disabled"
                and not self._focused
                and not self._textvar.get().strip()
            )
            self.itemconfigure(self._ph_win, state="normal" if show else "hidden")
        except tk.TclError:
            pass

    def bind(self, sequence=None, func=None, add=None):
        if sequence == "<Configure>":
            return super().bind(sequence, func, add)
        return self.entry.bind(sequence, func, add)

    def configure(self, cnf=None, **kw):
        """兼容 ttk 风格修改占位文本、状态等属性并重绘。"""
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
            cnf = None
        changed = False
        if "state" in kw:
            self._state = str(kw.pop("state"))
            self.entry.configure(state=self._state)
            changed = True
        if cnf is not None:
            super().configure(cnf)
        if kw:
            super().configure(**kw)
        if changed:
            self._redraw()
            self._sync_placeholder()

    config = configure

    def cget(self, key):
        """读取输入框属性。"""
        if key == "state":
            return self._state
        return super().cget(key)

    def focus_set(self) -> None:
        """把键盘焦点移到内部输入框并同步焦点外观。"""
        self.entry.focus_set()

    def _on_configure(self, event: tk.Event) -> None:
        h = max(1, int(event.height))
        inner_h = max(1, h - self._px(5) * 2)
        self.coords(self._win, self._px(14), h / 2.0)
        width = max(20, int(event.width) - self._px(28))
        self.itemconfigure(self._win, width=width, height=inner_h)
        self.coords(self._ph_win, self._px(14), h / 2.0)
        self.itemconfigure(self._ph_win, width=width, height=inner_h)
        self._redraw()

    def _on_focus_in(self, _e=None) -> None:
        self._focused = True
        self._redraw()
        self._sync_placeholder()

    def _on_focus_out(self, _e=None) -> None:
        self._focused = False
        self._redraw()
        self._sync_placeholder()

    def _redraw(self) -> None:
        """用抗锯齿位图重绘输入框背景、边框与聚焦态。"""
        try:
            w = int(self.winfo_width())
            h = int(self.winfo_height())
        except tk.TclError:
            return
        if w <= 1 or h <= 1:
            return
        if self._state == "disabled":
            fill, border, width = FIELD_DISABLED_BG, BORDER_SUBTLE, 1.0
        elif self._focused:
            fill, border, width = _mix_colors(FIELD_BG, PRIMARY, 0.06), PRIMARY, 1.6
        else:
            fill, border, width = FIELD_BG, BORDER, 1.0
        try:
            self.entry.configure(bg=fill)
            self._ph_label.configure(bg=fill)
            photo = _pill_photo(
                self, w, h, fill=fill, border=border, bg=self._outer_bg,
                radius=self._px(10), border_width=width,
            )
            self._shape_photo = photo
            self.itemconfigure(self._shape_win, image=photo)
            self.coords(self._shape_win, 0, 0)
            self.tag_lower(self._shape_win)
        except tk.TclError:
            pass


class RoundedProgress(tk.Canvas):
    """细圆角进度条，兼容 ttk.Progressbar 的 configure(value=..., maximum=...) 接口。"""

    def __init__(self, parent: tk.Widget, *, px):
        """创建圆角进度条画布。"""
        try:
            outer_bg = parent.cget("bg")
        except tk.TclError:
            outer_bg = CARD
        self._px = px
        self._bg = outer_bg
        self._maximum = 100.0
        self._value = 0.0
        self._fill_color = PRIMARY
        self._h = px(7)
        super().__init__(parent, width=px(120), height=self._h, bg=outer_bg, highlightthickness=0, bd=0)
        self._last_configure_size: tuple[int, int] | None = None
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, event) -> None:
        size = (int(event.width), int(event.height))
        if size == self._last_configure_size:
            return
        self._last_configure_size = size
        self._redraw()

    def configure(self, cnf=None, **kw):
        """兼容 ttk 风格修改 maximum/value/fill_color 等属性。"""
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
            cnf = None
        changed = False
        if "maximum" in kw:
            try:
                self._maximum = max(1.0, float(kw.pop("maximum")))
            except (TypeError, ValueError):
                kw.pop("maximum", None)
            changed = True
        if "value" in kw:
            try:
                self._value = float(kw.pop("value"))
            except (TypeError, ValueError):
                kw.pop("value", None)
            changed = True
        if "mode" in kw:
            kw.pop("mode", None)
        if "fill_color" in kw:
            self._fill_color = str(kw.pop("fill_color"))
            changed = True
        if cnf is not None:
            super().configure(cnf)
        if kw:
            super().configure(**kw)
        if changed:
            self._redraw()

    config = configure

    def _redraw(self) -> None:
        """按当前数值与配色重绘进度条。"""
        try:
            self.delete("all")
            w = self.winfo_width()
            h = self.winfo_height()
            if w <= 1 or h <= 1:
                return
        except tk.TclError:
            return
        r = h / 2.0
        draw_round_rect(self, 0.0, 0.0, w, h, r, fill=PROGRESS_TRACK)
        ratio = max(0.0, min(1.0, self._value / self._maximum if self._maximum else 0.0))
        if ratio > 0:
            fw = max(h, w * ratio)
            draw_round_rect(self, 0.0, 0.0, fw, h, r, fill=self._fill_color)


class PillScrollbar(tk.Canvas):
    """设置页使用的细圆角滚动条，与界面胶囊风格一致。"""

    def __init__(self, parent: tk.Widget, *, command, px, width: float = 10, bg: str = CARD):
        """创建可拖拽的自定义胶囊滚动条。"""
        self._px = px
        self._command = command
        self._bg = bg
        self._w = px(width)
        self._first = 0.0
        self._last = 1.0
        self._hover = False
        self._drag_offset: float | None = None
        self._thumb_y0 = 0.0
        self._thumb_y1 = 0.0
        self._photo = None
        super().__init__(
            parent, width=self._w, height=px(36), bg=bg, highlightthickness=0, bd=0,
            cursor="arrow", takefocus=0,
        )
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)

    def set(self, first, last) -> None:
        """接收 Tk 滚动位置参数并重绘滑块。"""
        try:
            f, l = float(first), float(last)
        except (TypeError, ValueError):
            return
        f = max(0.0, min(1.0, f))
        l = max(f, min(1.0, l))
        self._first, self._last = f, l
        self._redraw()

    def _geometry_info(self):
        try:
            w = self.winfo_width()
            h = self.winfo_height()
        except tk.TclError:
            return None
        if w <= 1 or h <= 1:
            return None
        pad = float(self._px(2))
        track_h = max(1.0, h - 2.0 * pad)
        view = max(0.0, min(1.0, self._last - self._first))
        thumb_h = min(track_h, max(float(self._px(34)), view * track_h))
        travel = max(1.0, track_h - thumb_h)
        max_first = max(0.0, 1.0 - view)
        frac = (self._first / max_first) if max_first > 1e-9 else 0.0
        y0 = pad + max(0.0, min(1.0, frac)) * travel
        return w, h, pad, y0, thumb_h, travel, view

    def _redraw(self) -> None:
        """绘制滚动槽与圆角滑块。"""
        try:
            self.delete("all")
        except tk.TclError:
            return
        info = self._geometry_info()
        if info is None:
            return
        w, _h, _pad, y0, thumb_h, _travel, view = info
        self._thumb_y0 = y0
        self._thumb_y1 = y0 + thumb_h
        if view >= 0.999:
            return
        color = MUTED if (self._hover or self._drag_offset is not None) else BORDER_STRONG
        try:
            photo = _pill_photo(
                self, int(round(w)), int(round(thumb_h)), fill=color, border="",
                bg=self._bg, radius=min(w, thumb_h) / 2.0, border_width=0.0,
            )
            self.create_image(0, int(round(y0)), anchor="nw", image=photo)
            self._photo = photo
        except Exception:
            draw_round_rect(self, 0, y0, w, y0 + thumb_h, min(w, thumb_h) / 2.0, fill=color)

    def _scroll_to_y(self, top_y: float) -> None:
        info = self._geometry_info()
        if info is None:
            return
        _w, _h, pad, _y0, _thumb_h, travel, view = info
        frac = max(0.0, min(1.0, (top_y - pad) / travel))
        max_first = max(0.0, 1.0 - view)
        if callable(self._command):
            self._command("moveto", frac * max_first)

    def _on_enter(self, _event=None) -> None:
        self._hover = True
        self._redraw()

    def _on_leave(self, _event=None) -> None:
        if self._drag_offset is None:
            self._hover = False
            self._redraw()

    def _on_press(self, event: tk.Event) -> None:
        info = self._geometry_info()
        if info is None or info[6] >= 0.999:
            return
        _w, _h, _pad, y0, thumb_h, _travel, _view = info
        if y0 <= event.y <= y0 + thumb_h:
            self._drag_offset = float(event.y) - y0
        else:
            self._drag_offset = thumb_h / 2.0
            self._scroll_to_y(float(event.y) - self._drag_offset)
        self._redraw()

    def _on_drag(self, event: tk.Event) -> None:
        if self._drag_offset is None:
            return
        self._scroll_to_y(float(event.y) - self._drag_offset)

    def _on_release(self, _event: tk.Event) -> None:
        self._drag_offset = None
        self._redraw()


class ModernCheck(tk.Frame):
    """自绘圆角复选框，避免 clam 主题默认的粗框与叉号样式。"""

    def __init__(self, parent: tk.Widget, text: str, variable: tk.BooleanVar, px, font_factory, bg: str = CARD):
        """创建自定义圆角复选框并绑定点击切换。"""
        super().__init__(parent, bg=bg, cursor="hand2")
        self.variable = variable
        self._px = px
        self._bg = bg
        self._enabled = True
        self._hover = False
        self.canvas = tk.Canvas(self, width=px(18), height=px(18), bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self.canvas.pack(side="left")
        self.label = tk.Label(self, text=text, bg=bg, fg=TEXT_SOFT, font=font_factory(12), cursor="hand2")
        self.label.pack(side="left", padx=(px(6), 0))
        for widget in (self.canvas, self.label):
            widget.bind("<Button-1>", self._toggle)
            widget.bind("<Enter>", lambda _e: self._set_hover(True))
            widget.bind("<Leave>", lambda _e: self._set_hover(False))
        self._trace = variable.trace_add("write", lambda *_: self.redraw())
        self.redraw()

    def _toggle(self, _event: tk.Event | None = None) -> None:
        """切换勾选状态并调用变更回调。"""
        if not self._enabled:
            return
        self.variable.set(not bool(self.variable.get()))

    def _set_hover(self, hover: bool) -> None:
        if self._enabled:
            self._hover = hover
            self.redraw()

    def set_enabled(self, enabled: bool) -> None:
        """启用或禁用复选框并更新外观。"""
        self._enabled = bool(enabled)
        cursor = "hand2" if enabled else "arrow"
        self.configure(cursor=cursor)
        self.canvas.configure(cursor=cursor)
        self.label.configure(cursor=cursor)
        self.redraw()

    def redraw(self) -> None:
        """重新生成抗锯齿方框与对勾位图。"""
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        px = self._px
        c = self.canvas
        c.delete("all")
        selected = bool(self.variable.get())
        if not self._enabled:
            fill, outline = DISABLED_BG, DISABLED_BORDER
        elif selected:
            fill, outline = PRIMARY, PRIMARY
        else:
            fill = FIELD_BG
            outline = PRIMARY if self._hover else CHECK_BORDER
        x0, y0 = px(1), px(1)
        size = px(16)
        border_width = 1.5 if (self._hover and not selected and self._enabled) else 1.0
        col = ON_PRIMARY if self._enabled else SUBTLE
        try:
            photo = _pill_photo(
                c, int(round(size)), int(round(size)), fill=fill, border=outline,
                bg=self._bg, radius=px(5), border_width=border_width,
                icon="check" if selected else "",
                icon_color=col if selected else "",
                icon_x=0, icon_y=0,
                icon_size=int(round(size)) if selected else 0,
                icon_stroke=max(1.8, px(2.0)),
            )
            self._checkbox_photo = photo
            c.create_image(x0, y0, anchor="nw", image=photo)
        except Exception:
            draw_round_rect(c, x0, y0, x0 + size, y0 + size, px(5), fill=fill, outline=outline,
                            width=max(1, px(1.4 if self._hover and not selected else 1)))
            if selected:
                c.create_line(
                    x0 + px(3.3), y0 + px(8.3), x0 + px(6.6), y0 + px(11.5), x0 + px(12.7), y0 + px(4.8),
                    fill=col, width=max(2, px(2)), capstyle=tk.ROUND, joinstyle=tk.ROUND,
                )
        self.label.configure(fg=TEXT_SOFT if self._enabled else SUBTLE)


# 主题切换后刷新胶囊按钮的配色缓存
register_theme_refresh(PillButton.refresh_palettes)
