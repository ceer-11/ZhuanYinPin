"""设置窗口（常规设置、转换设置、字体与主题、关于）。"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import tkinter as tk
import webbrowser
from tkinter import colorchooser, filedialog, messagebox

from ..core.converter import APP_NAME, APP_VERSION, BITRATE_OPTIONS, DEFAULT_BITRATE
from ..core.video_converter import (
    DEFAULT_VIDEO_BITRATE,
    DEFAULT_VIDEO_FORMAT,
    VIDEO_BITRATE_OPTIONS,
    VIDEO_FORMAT_OPTIONS,
)
from ..config import (
    CLOSE_ACTION_OPTIONS,
    CLOSE_ACTION_TRAY,
    DEFAULT_AUTO_OPEN_OUTPUT,
    DEFAULT_CLOSE_ACTION,
    DEFAULT_CONFIRM_EXIT,
    DEFAULT_FONT_SCALE,
    FONT_SCALE_MAP,
    FONT_SCALE_OPTIONS,
    app_dir,
    resource_dir,
)
from ..theme import *
from ..theme import expose_theme_colors

expose_theme_colors(globals())

from .rendering import _pill_photo, draw_icon, draw_round_rect
from .widgets import ModernCheck, PillButton, PillScrollbar, PillSelect, RoundedCard, RoundedEntry


# 项目 GitHub 仓库地址：设置「关于」页展示并可一键打开
GITHUB_REPO_URL = "https://github.com/ceer-11/ZhuanYinPin"


# ---------------------------------------------------------------------------
# 窗口定位用到的 Win32 接口（按可见窗口矩形精确对齐，抵消标题栏与边框偏移）
# ---------------------------------------------------------------------------
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.GetAncestor.restype = wintypes.HWND
_user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
_user32.GetWindowRect.restype = wintypes.BOOL
_user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_user32.SetWindowPos.restype = wintypes.BOOL
_user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT,
]
_GA_ROOT = 2
_SWP_NOSIZE = 0x0001
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010


def _visible_hwnd(widget: tk.Misc) -> int:
    """返回控件所属的可见顶层窗口句柄（含标题栏的框架窗口）。"""
    try:
        hwnd = widget.winfo_id()
    except tk.TclError:
        return 0
    root = _user32.GetAncestor(hwnd, _GA_ROOT)
    return int(root or hwnd or 0)


# ============================================================================
# 设置窗口
# ============================================================================

class SettingsDialog(tk.Toplevel):
    """设置窗口：包含转换设置、字体与主题、关于三个章节。"""

    def __init__(self, app: "MusicToMp3App", initial_tab: str = "general"):
        """创建设置窗口，读取当前配置并构建四个分页章节。"""
        super().__init__(app.root)
        self.withdraw()
        try:
            self.attributes("-alpha", 0.0)
        except tk.TclError:
            pass
        self.app = app
        self.px = app.px
        self.font = app.font
        self.title("设置")
        self.configure(bg=BG)
        self.transient(app.root)
        self.resizable(False, False)
        try:
            ico = resource_dir() / "assets" / "icon.ico"
            if ico.exists() and os.name == "nt":
                self.iconbitmap(default=str(ico))
        except Exception:
            pass

        # 临时变量：只有点击“保存设置”才会写回主界面
        self.tmp_output = tk.StringVar(value=app.output_var.get())
        self.tmp_bitrate = tk.StringVar(value=app.bitrate_var.get())
        self.tmp_preserve = tk.BooleanVar(value=bool(app.preserve_var.get()))
        self.tmp_overwrite = tk.BooleanVar(value=bool(app.overwrite_var.get()))
        self.tmp_video_output = tk.StringVar(value=app.video_output_var.get())
        self.tmp_video_format = tk.StringVar(value=app.video_format_var.get())
        self.tmp_video_bitrate = tk.StringVar(value=app.video_bitrate_var.get())
        self.tmp_video_preserve = tk.BooleanVar(value=bool(app.video_preserve_var.get()))
        self.tmp_video_overwrite = tk.BooleanVar(value=bool(app.video_overwrite_var.get()))
        saved_close_action = str(
            app.settings.get("close_action", getattr(app, "close_action", DEFAULT_CLOSE_ACTION))
            or getattr(app, "close_action", DEFAULT_CLOSE_ACTION)
        )
        if saved_close_action not in CLOSE_ACTION_OPTIONS:
            saved_close_action = DEFAULT_CLOSE_ACTION
        self.tmp_close_action = tk.StringVar(value=saved_close_action)
        self.tmp_confirm_exit = tk.BooleanVar(value=bool(getattr(app, "confirm_exit", DEFAULT_CONFIRM_EXIT)))
        self.tmp_auto_open_output = tk.BooleanVar(
            value=bool(getattr(app, "auto_open_output", DEFAULT_AUTO_OPEN_OUTPUT)),
        )
        font_options = app.font_family_options()
        saved_family = str(app.settings.get("font_family", app.family) or app.family)
        self.tmp_font_family = tk.StringVar(
            value=saved_family if saved_family in font_options else app.family,
        )
        saved_scale = str(app.settings.get("font_scale", DEFAULT_FONT_SCALE) or DEFAULT_FONT_SCALE)
        if saved_scale not in FONT_SCALE_MAP:
            saved_scale = DEFAULT_FONT_SCALE
        self.tmp_font_scale = tk.StringVar(value=saved_scale)
        saved_theme = str(app.settings.get("theme", app.theme) or app.theme)
        if saved_theme not in THEME_OPTIONS:
            saved_theme = DEFAULT_THEME
        self.tmp_theme = tk.StringVar(value=saved_theme)
        saved_custom_color = str(
            app.settings.get("custom_theme_color", getattr(app, "custom_theme_color", DEFAULT_CUSTOM_THEME_COLOR))
            or DEFAULT_CUSTOM_THEME_COLOR
        )
        self.tmp_custom_color = tk.StringVar(value=normalize_hex_color(saved_custom_color))
        self._color_chips: list[tuple[tk.Canvas, str]] = []
        self.tmp_ffmpeg: Path | None = app.ffmpeg_path
        self._closed = False
        self._active_tab = "general"
        self._section_order = ("general", "convert", "appearance", "about")
        self._suppress_scroll_sync = True
        self._scroll_suppress_after: str | None = None
        self._pages: dict[str, tk.Frame] = {}
        self._tab_buttons: dict[str, PillButton] = {}

        self._center()
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda _e: self._cancel())
        self.bind("<MouseWheel>", self._on_mousewheel)
        initial_key = initial_tab if initial_tab in self._section_order else "general"
        self._set_active_tab(initial_key)
        # 窗口先在隐藏状态下完成布局、定位与滚动，再一次性显示，避免在默认位置闪一下
        self.after_idle(lambda: self._show_initial(initial_key))
        self.after(80, self._activate_grab)

    def _show_initial(self, key: str) -> None:
        if self._closed:
            return
        # 透明状态下先完成映射、帮助文本自适应、卡片高度同步与定位，再整体显示
        self.deiconify()
        try:
            self.update_idletasks()
        except tk.TclError:
            pass
        fit_help = getattr(self, "_fit_help_text", None)
        if fit_help is not None:
            try:
                fit_help()
            except tk.TclError:
                pass
        for card in self._page_cards.values():
            try:
                card.sync_height()
            except tk.TclError:
                pass
        try:
            self.update_idletasks()
            self._on_scroll_body_configure()
        except tk.TclError:
            pass
        self._initial_scroll_to_section(key)
        try:
            self.update_idletasks()
            self.attributes("-alpha", 1.0)
        except tk.TclError:
            pass
        if not self._closed and self.winfo_exists():
            self._refine_center()
            self.after(200, self._refine_center)
            self.lift()

    def _refine_center(self) -> None:
        """窗口显示后按可见窗口矩形精确对齐，让设置窗口真正落在主窗口正中。"""
        if self._closed or not self.winfo_exists():
            return
        try:
            main_hwnd = _visible_hwnd(self.app.root)
            dlg_hwnd = _visible_hwnd(self)
            if not main_hwnd or not dlg_hwnd:
                return
            main_rect = wintypes.RECT()
            dlg_rect = wintypes.RECT()
            if not _user32.GetWindowRect(main_hwnd, ctypes.byref(main_rect)):
                return
            if not _user32.GetWindowRect(dlg_hwnd, ctypes.byref(dlg_rect)):
                return
            width = dlg_rect.right - dlg_rect.left
            height = dlg_rect.bottom - dlg_rect.top
            if width <= 0 or height <= 0:
                return
            x = main_rect.left + (main_rect.right - main_rect.left - width) // 2
            y = main_rect.top + (main_rect.bottom - main_rect.top - height) // 2
            left, top, right, bottom = self.app._work_area()
            if right > left and bottom > top:
                x = max(left, min(x, max(left, right - width)))
                y = max(top, min(y, max(top, bottom - height)))
            _user32.SetWindowPos(
                dlg_hwnd, None, int(x), int(y), 0, 0, _SWP_NOSIZE | _SWP_NOZORDER | _SWP_NOACTIVATE,
            )
        except Exception:
            pass

    def _initial_scroll_to_section(self, key: str) -> None:
        if self._closed:
            return
        self._scroll_to_section(key)
        self._set_active_tab(key)

    def _activate_grab(self) -> None:
        if self._closed:
            return
        try:
            if self.winfo_exists():
                self.grab_set()
                self.focus_set()
        except tk.TclError:
            pass

    def _center(self) -> None:
        """把设置窗口定位到主窗口正中，同时保证整窗不会超出屏幕工作区。"""
        px = self.px
        left, top, right, bottom = self.app._work_area()
        work_w = (right - left) if right > left else self.winfo_screenwidth()
        work_h = (bottom - top) if bottom > top else self.winfo_screenheight()
        w = min(px(700), max(px(580), work_w - px(28)))
        h = min(px(640), max(px(560), work_h - px(64)))
        # 弹出位置固定在主窗口上：以主窗口中心为基准
        x: int | None = None
        y: int | None = None
        try:
            root = self.app.root
            if root.winfo_exists() and root.winfo_viewable() and root.winfo_width() > 1:
                x = int(root.winfo_rootx() + (root.winfo_width() - w) / 2)
                y = int(root.winfo_rooty() + (root.winfo_height() - h) / 2)
        except tk.TclError:
            x = y = None
        if x is None or y is None:
            x = left + max(0, (work_w - w) // 2)
            y = top + max(0, (work_h - h - px(30)) // 2)
        # 仍然保证整窗可见
        if right > left and bottom > top:
            min_x, min_y = left, top
            max_x, max_y = max(left, right - w), max(top, bottom - h)
        else:
            min_x = min_y = 0
            max_x = max(0, self.winfo_screenwidth() - w)
            max_y = max(0, self.winfo_screenheight() - h)
        x = max(min_x, min(x, max_x))
        y = max(min_y, min(y, max_y))
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _build(self) -> None:
        """构建设置窗口骨架：顶部分页按钮、滚动区域与底部按钮。"""
        px = self.px
        font = self.font
        outer = tk.Frame(self, bg=BG)
        outer.pack(fill="both", expand=True, padx=px(20), pady=(px(14), px(12)))

        tk.Label(outer, text="设置", bg=BG, fg=TEXT, font=font(20, "bold")).pack(anchor="w")
        tk.Label(
            outer, text="常规、转换、字体主题与关于信息都在这里调整", bg=BG, fg=MUTED, font=font(11),
        ).pack(anchor="w", pady=(px(2), px(10)))

        tabs = tk.Frame(outer, bg=BG)
        tabs.pack(fill="x", pady=(0, px(10)))
        tab_defs = (
            ("general", "常规设置", "gear"),
            ("convert", "转换设置", "note"),
            ("appearance", "字体与主题", "text"),
            ("about", "关于", "info"),
        )
        for key, label, icon in tab_defs:
            btn = PillButton(
                tabs, text=label, icon=icon, variant="ghost",
                command=lambda k=key: self.show_tab(k),
                px=px, font_factory=font, font_size=11.5, font_weight="normal", height=34, pad_x=13,
            )
            btn.pack(side="left", padx=(0, px(7)))
            self._tab_buttons[key] = btn

        content_area = tk.Frame(outer, bg=BG)
        content_area.pack(fill="both", expand=True)
        scroll_host = tk.Frame(content_area, bg=BG)
        scroll_host.pack(fill="both", expand=True)
        self.scroll_canvas = tk.Canvas(
            scroll_host, bg=BG, highlightthickness=0, bd=0, takefocus=0,
        )
        self.scroll_canvas.pack(side="left", fill="both", expand=True)
        self.scroll_bar = PillScrollbar(
            scroll_host, command=self._on_scrollbar_move, px=px, bg=BG,
        )
        self.scroll_bar.pack(side="right", fill="y", padx=(px(4), 0), pady=px(6))
        self.scroll_body = tk.Frame(self.scroll_canvas, bg=BG)
        self._scroll_window = self.scroll_canvas.create_window(
            (0, 0), anchor="nw", window=self.scroll_body,
        )
        self.scroll_canvas.configure(yscrollcommand=self._on_scroll_yview)
        self.scroll_body.bind("<Configure>", self._on_scroll_body_configure)
        self.scroll_canvas.bind("<Configure>", self._on_scroll_canvas_configure)
        self.scroll_canvas.bind("<MouseWheel>", self._on_mousewheel)

        builders = (
            ("general", self._build_general_page),
            ("convert", self._build_convert_page),
            ("appearance", self._build_appearance_page),
            ("about", self._build_about_page),
        )
        self._page_cards: dict[str, RoundedCard] = {}
        self._card_sync_pending: set[str] = set()
        for idx, (key, builder) in enumerate(builders):
            card = RoundedCard(
                self.scroll_body, inset=px(10), radius=px(14),
                fill=CARD, outline=BORDER, auto_height=True,
            )
            page = builder(card.body)
            page.pack(fill="x")
            card.sync_height()
            card.pack(fill="x", padx=(0, px(2)), pady=(0, px(10)))
            self._pages[key] = card
            self._page_cards[key] = card
            page.bind("<Configure>", lambda _e, k=key: self._schedule_card_sync(k), add="+")

        footer = tk.Frame(outer, bg=BG)
        footer.pack(fill="x", pady=(px(12), 0))
        self.btn_restore = PillButton(
            footer, text="恢复默认", variant="outline", command=self._restore_defaults,
            px=px, font_factory=font, font_size=11.5, font_weight="normal", height=36, pad_x=14,
        )
        self.btn_restore.pack(side="left")
        self.footer_hint = tk.Label(footer, text="", bg=BG, fg=MUTED, font=font(10.5), anchor="w")
        self.footer_hint.pack(side="left", padx=(px(12), px(8)), fill="x", expand=True)
        self.btn_save = PillButton(
            footer, text="保存设置", variant="primary", command=self._save,
            px=px, font_factory=font, font_size=12, font_weight="bold", height=36, pad_x=18, min_width=104,
        )
        self.btn_save.pack(side="right")
        self.btn_cancel = PillButton(
            footer, text="取消", variant="outline", command=self._cancel,
            px=px, font_factory=font, font_size=12, font_weight="normal", height=36, pad_x=16,
        )
        self.btn_cancel.pack(side="right", padx=(0, px(8)))

    def _make_page(self, parent: tk.Widget) -> tk.Frame:
        return tk.Frame(parent, bg=CARD)

    def _schedule_card_sync(self, key: str) -> None:
        if key in self._card_sync_pending or self._closed:
            return
        self._card_sync_pending.add(key)

        def _run() -> None:
            self._card_sync_pending.discard(key)
            if self._closed:
                return
            card = self._page_cards.get(key)
            if card is None:
                return
            try:
                card.sync_height()
            except tk.TclError:
                pass

        try:
            self.after_idle(_run)
        except tk.TclError:
            self._card_sync_pending.discard(key)

    def _page_heading(self, parent: tk.Widget, title: str, subtitle: str = "") -> None:
        px = self.px
        head = tk.Frame(parent, bg=CARD)
        head.pack(fill="x", padx=px(8), pady=(px(8), 0))
        tk.Label(head, text=title, bg=CARD, fg=TEXT, font=self.font(16, "bold")).pack(anchor="w")
        if subtitle:
            tk.Label(head, text=subtitle, bg=CARD, fg=MUTED, font=self.font(10.5)).pack(
                anchor="w", pady=(px(3), 0),
            )

    def _on_scroll_canvas_configure(self, event: tk.Event) -> None:
        try:
            self.scroll_canvas.itemconfigure(self._scroll_window, width=max(1, int(event.width)))
        except tk.TclError:
            pass

    def _on_scroll_body_configure(self, _event=None) -> None:
        try:
            self.scroll_canvas.configure(scrollregion=self.scroll_canvas.bbox("all"))
        except tk.TclError:
            pass

    def _on_scrollbar_move(self, *args) -> None:
        self._suppress_scroll_sync = False
        try:
            self.scroll_canvas.yview(*args)
        except tk.TclError:
            pass

    def _on_scroll_yview(self, first, last) -> None:
        try:
            self.scroll_bar.set(first, last)
        except tk.TclError:
            pass
        if self._suppress_scroll_sync:
            return
        try:
            f, l = float(first), float(last)
        except (TypeError, ValueError):
            return
        self._sync_active_from_scroll(f, l)

    def _on_mousewheel(self, event: tk.Event) -> str:
        delta = getattr(event, "delta", 0)
        if not delta:
            return "break"
        self._suppress_scroll_sync = False
        if self._scroll_suppress_after is not None:
            try:
                self.after_cancel(self._scroll_suppress_after)
            except tk.TclError:
                pass
            self._scroll_suppress_after = None
        try:
            steps = int(-delta / 120) if abs(delta) >= 120 else (-1 if delta > 0 else 1)
            if steps:
                self.scroll_canvas.yview_scroll(steps, "units")
        except tk.TclError:
            pass
        return "break"

    def _clear_scroll_suppress(self) -> None:
        self._scroll_suppress_after = None
        self._suppress_scroll_sync = False

    def _scroll_to_section(self, key: str) -> None:
        page = self._pages.get(key)
        if page is None or self._closed:
            return
        try:
            self.update_idletasks()
            total_h = max(1, self.scroll_body.winfo_height())
            view_h = max(1, self.scroll_canvas.winfo_height())
            max_scroll = max(0, total_h - view_h)
            page_y = max(0, page.winfo_y())
            target = min(max_scroll, max(0, page_y - self.px(4)))
            if self._scroll_suppress_after is not None:
                try:
                    self.after_cancel(self._scroll_suppress_after)
                except tk.TclError:
                    pass
            self._suppress_scroll_sync = True
            self.scroll_canvas.yview_moveto(target / total_h)
            try:
                self.scroll_canvas.update_idletasks()
                first, last = self.scroll_canvas.yview()
                self.scroll_bar.set(first, last)
            except tk.TclError:
                pass
            self._scroll_suppress_after = self.after(200, self._clear_scroll_suppress)
        except tk.TclError:
            pass

    def _set_active_tab(self, key: str) -> None:
        if key not in self._pages:
            return
        self._active_tab = key
        for name, btn in self._tab_buttons.items():
            btn.set_variant("soft" if name == key else "ghost")

    def _sync_active_from_scroll(self, first: float, last: float) -> None:
        try:
            total_h = max(1, self.scroll_body.winfo_height())
            view_h = max(1, self.scroll_canvas.winfo_height())
        except tk.TclError:
            return
        if total_h <= view_h + 1:
            key = self._section_order[0]
        elif last >= 0.999 and first > 0.001:
            key = self._section_order[-1]
        else:
            threshold = first * total_h + self.px(34)
            key = self._section_order[0]
            for name in self._section_order:
                page = self._pages.get(name)
                if page is None:
                    continue
                try:
                    if page.winfo_y() <= threshold:
                        key = name
                    else:
                        break
                except tk.TclError:
                    continue
        if key != self._active_tab:
            self._set_active_tab(key)

    def _auto_wrap(self, label: tk.Label, parent: tk.Widget, reserve: int = 20) -> None:
        px = self.px
        parent.bind(
            "<Configure>",
            lambda e, l=label, r=reserve: l.configure(wraplength=max(px(120), int(e.width) - px(r))),
            add="+",
        )

    def _separator(self, parent: tk.Widget) -> None:
        px = self.px
        tk.Frame(parent, bg=HAIRLINE, height=1).pack(fill="x", pady=(px(24), px(24)))

    def _section_label(self, parent: tk.Widget, text: str) -> None:
        tk.Label(parent, text=text, bg=CARD, fg=SECTION_FG, font=self.font(12.5, "bold")).pack(
            anchor="w", pady=(0, self.px(9)),
        )

    def _build_general_page(self, parent: tk.Widget) -> tk.Frame:
        """构建“常规设置”分页（窗口与托盘、任务与通知）。"""
        px = self.px
        font = self.font
        page = self._make_page(parent)
        self._page_heading(page, "常规设置", "窗口、系统托盘与任务选项")
        holder = tk.Frame(page, bg=CARD)
        holder.pack(fill="x", padx=px(8), pady=(px(16), px(8)))

        def _block_title(title: str, subtitle: str = "") -> None:
            row = tk.Frame(holder, bg=CARD)
            row.pack(fill="x", pady=(0, px(9)))
            tk.Label(row, text=title, bg=CARD, fg=SECTION_FG, font=font(12.5, "bold")).pack(side="left")
            if subtitle:
                tk.Label(
                    row, text=subtitle, bg=CARD, fg=MUTED, font=font(10.5),
                ).pack(side="left", padx=(px(10), 0), pady=(px(2), 0))

        # ---------------------------- 窗口与托盘
        _block_title("窗口与托盘", "关闭主窗口与系统托盘行为")
        close_row = tk.Frame(holder, bg=CARD)
        close_row.pack(fill="x")
        tk.Label(
            close_row, text="关闭主窗口", bg=CARD, fg=TEXT, font=font(12, "bold"), width=8, anchor="w",
        ).pack(side="left")
        self.close_action_combo = PillSelect(
            close_row, variable=self.tmp_close_action, values=list(CLOSE_ACTION_OPTIONS),
            px=px, font_factory=font, width=190, height=36,
        )
        self.close_action_combo.pack(side="left", padx=(px(6), 0))
        tk.Label(
            close_row, text="最小化到托盘可在后台继续任务", bg=CARD, fg=SUBTLE, font=font(10.5),
        ).pack(side="right")
        self.close_action_hint = tk.Label(
            holder, text="", bg=CARD, fg=MUTED, font=font(10.5), anchor="w", justify="left",
        )
        self.close_action_hint.pack(fill="x", pady=(px(6), 0))
        self._auto_wrap(self.close_action_hint, holder, reserve=12)

        tray_hint = tk.Label(
            holder,
            text="隐藏到托盘时不会弹出系统提示；左键单击或双击托盘图标可恢复主窗口，右键托盘图标可选择「显示主窗口」或「退出程序」。",
            bg=CARD, fg=MUTED, font=font(10.5), anchor="w", justify="left",
        )
        tray_hint.pack(fill="x", pady=(px(8), 0))
        self._auto_wrap(tray_hint, holder, reserve=12)

        self._separator(holder)

        # ---------------------------- 任务与通知
        _block_title("任务与通知", "转换完成操作与退出确认")
        auto_row = tk.Frame(holder, bg=CARD)
        auto_row.pack(fill="x")
        self.chk_auto_open_output = ModernCheck(
            auto_row, "转换完成后自动打开输出文件夹", self.tmp_auto_open_output, px, font, bg=CARD,
        )
        self.chk_auto_open_output.pack(side="left")
        auto_hint = tk.Label(
            holder,
            text="仅在转换正常结束且至少有一个文件成功转换或跳过时打开输出文件夹；取消任务或全部失败时不会自动打开。",
            bg=CARD, fg=MUTED, font=font(10.5), anchor="w", justify="left",
        )
        auto_hint.pack(fill="x", pady=(px(8), 0))
        self._auto_wrap(auto_hint, holder, reserve=12)

        exit_row = tk.Frame(holder, bg=CARD)
        exit_row.pack(fill="x", pady=(px(14), 0))
        self.chk_confirm_exit = ModernCheck(
            exit_row, "转换进行中退出前先确认", self.tmp_confirm_exit, px, font, bg=CARD,
        )
        self.chk_confirm_exit.pack(side="left")
        exit_hint = tk.Label(
            holder,
            text="开启时，退出程序或从托盘退出若仍有转换任务，会先询问是否取消并退出；关闭后直接取消任务并退出。",
            bg=CARD, fg=MUTED, font=font(10.5), anchor="w", justify="left",
        )
        exit_hint.pack(fill="x", pady=(px(8), 0))
        self._auto_wrap(exit_hint, holder, reserve=12)

        def _update_close_action_hint(*_args) -> None:
            if self.tmp_close_action.get() == CLOSE_ACTION_TRAY:
                text = (
                    "关闭主窗口后隐藏到系统托盘，程序继续在后台运行；双击托盘图标可重新打开，"
                    "右键托盘图标可显示主窗口或退出程序。"
                )
            else:
                text = "关闭主窗口时直接退出程序；如正在转换，会按下方设置决定是否先确认取消当前任务。"
            self.close_action_hint.configure(text=text)

        _update_close_action_hint()
        self._close_action_trace = self.tmp_close_action.trace_add("write", _update_close_action_hint)
        return page

    def _build_convert_page(self, parent: tk.Widget) -> tk.Frame:
        """构建“转换设置”分页（音乐与视频合并设置）。"""
        px = self.px
        font = self.font
        page = self._make_page(parent)
        self._page_heading(page, "转换设置", "音乐转 MP3 与视频转音频的输出、格式与通用选项")
        holder = tk.Frame(page, bg=CARD)
        holder.pack(fill="x", padx=px(8), pady=(px(16), px(8)))

        def _block_title(title: str, subtitle: str = "") -> None:
            row = tk.Frame(holder, bg=CARD)
            row.pack(fill="x", pady=(0, px(9)))
            tk.Label(row, text=title, bg=CARD, fg=SECTION_FG, font=font(12.5, "bold")).pack(side="left")
            if subtitle:
                tk.Label(
                    row, text=subtitle, bg=CARD, fg=MUTED, font=font(10.5),
                ).pack(side="left", padx=(px(10), 0), pady=(px(2), 0))

        # ---------------------------- 音乐转 MP3
        _block_title("音乐转 MP3", "加密音乐解密与批量转码")
        out_row = tk.Frame(holder, bg=CARD)
        out_row.pack(fill="x")
        tk.Label(out_row, text="输出目录", bg=CARD, fg=TEXT, font=font(12, "bold"), width=8, anchor="w").pack(side="left")
        self.output_entry = RoundedEntry(
            out_row, textvariable=self.tmp_output, px=px, font_factory=font,
            placeholder=self.app._default_output_placeholder(video=False),
        )
        self.output_entry.pack(side="left", fill="x", expand=True, padx=(px(6), px(8)))
        self.btn_browse_out = PillButton(
            out_row, text="浏览…", variant="outline", command=self._browse_output,
            px=px, font_factory=font, font_size=11.5, font_weight="normal", height=36, pad_x=16,
        )
        self.btn_browse_out.pack(side="left")
        out_hint = tk.Label(
            holder,
            text="留空则自动输出到来源旁边：选择文件夹时保存到同级「文件夹名_MP3」，选择单个文件时保存到同级「MP3输出」。",
            bg=CARD, fg=MUTED, font=font(10.5), anchor="w", justify="left",
        )
        out_hint.pack(fill="x", pady=(px(6), 0))
        self._auto_wrap(out_hint, holder, reserve=12)

        opt_row = tk.Frame(holder, bg=CARD)
        opt_row.pack(fill="x", pady=(px(12), 0))
        tk.Label(opt_row, text="MP3 音质", bg=CARD, fg=TEXT, font=font(12, "bold"), width=8, anchor="w").pack(side="left")
        self.bitrate_combo = PillSelect(
            opt_row, variable=self.tmp_bitrate, values=list(BITRATE_OPTIONS),
            px=px, font_factory=font, width=190, height=36,
        )
        self.bitrate_combo.pack(side="left", padx=(px(6), 0))
        tk.Label(
            opt_row, text="仅对需要转码的音频生效", bg=CARD, fg=SUBTLE, font=font(10.5),
        ).pack(side="right")

        chk_row = tk.Frame(holder, bg=CARD)
        chk_row.pack(fill="x", pady=(px(10), 0))
        self.chk_structure = ModernCheck(
            chk_row, "保留子文件夹结构", self.tmp_preserve, px, font, bg=CARD,
        )
        self.chk_structure.pack(side="left")
        self.chk_overwrite = ModernCheck(
            chk_row, "覆盖已存在的同名文件", self.tmp_overwrite, px, font, bg=CARD,
        )
        self.chk_overwrite.pack(side="left", padx=(px(22), 0))
        conv_hint = tk.Label(
            holder,
            text="已经是 MP3 的文件会直接复制，不二次压缩；覆盖模式下，同一批次内的重名文件仍会自动编号，避免互相覆盖。",
            bg=CARD, fg=MUTED, font=font(10.5), anchor="w", justify="left",
        )
        conv_hint.pack(fill="x", pady=(px(8), 0))
        self._auto_wrap(conv_hint, holder, reserve=12)

        self._separator(holder)

        # ---------------------------- 视频转音频
        _block_title("视频转音频", "视频音轨提取与输出设置")
        out_row = tk.Frame(holder, bg=CARD)
        out_row.pack(fill="x")
        tk.Label(out_row, text="输出目录", bg=CARD, fg=TEXT, font=font(12, "bold"), width=8, anchor="w").pack(side="left")
        self.video_output_entry = RoundedEntry(
            out_row, textvariable=self.tmp_video_output, px=px, font_factory=font,
            placeholder=self.app._default_output_placeholder(video=True),
        )
        self.video_output_entry.pack(side="left", fill="x", expand=True, padx=(px(6), px(8)))
        self.btn_browse_video_out = PillButton(
            out_row, text="浏览…", variant="outline", command=self._browse_video_output,
            px=px, font_factory=font, font_size=11.5, font_weight="normal", height=36, pad_x=16,
        )
        self.btn_browse_video_out.pack(side="left")
        out_hint = tk.Label(
            holder,
            text="留空则自动输出到视频旁边：选择文件夹时保存到同级「文件夹名_音频」，选择单个视频时保存到同级「视频音频」。",
            bg=CARD, fg=MUTED, font=font(10.5), anchor="w", justify="left",
        )
        out_hint.pack(fill="x", pady=(px(6), 0))
        self._auto_wrap(out_hint, holder, reserve=12)

        fmt_row = tk.Frame(holder, bg=CARD)
        fmt_row.pack(fill="x", pady=(px(12), 0))
        tk.Label(fmt_row, text="输出格式", bg=CARD, fg=TEXT, font=font(12, "bold"), width=8, anchor="w").pack(side="left")
        self.video_format_combo = PillSelect(
            fmt_row, variable=self.tmp_video_format, values=list(VIDEO_FORMAT_OPTIONS),
            px=px, font_factory=font, width=218, height=36,
        )
        self.video_format_combo.pack(side="left", padx=(px(6), 0))
        tk.Label(
            fmt_row, text="MP3 兼容性最好，也可选择 M4A / WAV / FLAC", bg=CARD, fg=SUBTLE, font=font(10.5),
        ).pack(side="right")

        rate_row = tk.Frame(holder, bg=CARD)
        rate_row.pack(fill="x", pady=(px(8), 0))
        tk.Label(rate_row, text="音频码率", bg=CARD, fg=TEXT, font=font(12, "bold"), width=8, anchor="w").pack(side="left")
        self.video_bitrate_combo = PillSelect(
            rate_row, variable=self.tmp_video_bitrate, values=list(VIDEO_BITRATE_OPTIONS),
            px=px, font_factory=font, width=180, height=36,
        )
        self.video_bitrate_combo.pack(side="left", padx=(px(6), 0))
        tk.Label(
            rate_row, text="WAV / FLAC 为无损格式，不受码率影响", bg=CARD, fg=SUBTLE, font=font(10.5),
        ).pack(side="right")

        chk_row = tk.Frame(holder, bg=CARD)
        chk_row.pack(fill="x", pady=(px(10), 0))
        self.chk_video_structure = ModernCheck(
            chk_row, "保留子文件夹结构", self.tmp_video_preserve, px, font, bg=CARD,
        )
        self.chk_video_structure.pack(side="left")
        self.chk_video_overwrite = ModernCheck(
            chk_row, "覆盖已存在的同名文件", self.tmp_video_overwrite, px, font, bg=CARD,
        )
        self.chk_video_overwrite.pack(side="left", padx=(px(22), 0))
        conv_hint = tk.Label(
            holder,
            text="音频直接提取自视频音轨；默认不覆盖已有文件，遇到重名会自动编号为「文件名 (1)」。",
            bg=CARD, fg=MUTED, font=font(10.5), anchor="w", justify="left",
        )
        conv_hint.pack(fill="x", pady=(px(8), 0))
        self._auto_wrap(conv_hint, holder, reserve=12)

        self._separator(holder)

        # ---------------------------- 共用转换组件
        _block_title("转换组件", "音乐与视频共用同一个 FFmpeg 组件")
        ff_row = tk.Frame(holder, bg=CARD)
        ff_row.pack(fill="x")
        tk.Label(ff_row, text="FFmpeg", bg=CARD, fg=TEXT, font=font(12, "bold"), width=8, anchor="w").pack(side="left")
        self.ffmpeg_value_label = tk.Label(ff_row, text="", bg=CARD, fg=TEXT_SOFT, font=font(11.5), anchor="w")
        self.ffmpeg_value_label.pack(side="left", fill="x", expand=True, padx=(px(6), px(8)))
        self.btn_change_ffmpeg = PillButton(
            ff_row, text="更改…", variant="outline", command=self._change_ffmpeg,
            px=px, font_factory=font, font_size=11.5, font_weight="normal", height=36, pad_x=16,
        )
        self.btn_change_ffmpeg.pack(side="right")
        self.ffmpeg_hint = tk.Label(
            holder, text="", bg=CARD, fg=MUTED, font=font(10.5), anchor="w", justify="left",
        )
        self.ffmpeg_hint.pack(fill="x", pady=(px(6), 0))
        self._auto_wrap(self.ffmpeg_hint, holder, reserve=12)
        return page

    def _build_appearance_page(self, parent: tk.Widget) -> tk.Frame:
        """构建“字体与主题”分页（主题、自定义颜色、字体与字号）。"""
        px = self.px
        font = self.font
        page = self._make_page(parent)
        self._page_heading(page, "字体与主题", "界面字体、缩放与配色设置")
        holder = tk.Frame(page, bg=CARD)
        holder.pack(fill="x", padx=px(8), pady=(px(16), px(8)))

        # 字体
        self._section_label(holder, "界面字体")
        fam_row = tk.Frame(holder, bg=CARD)
        fam_row.pack(fill="x")
        tk.Label(fam_row, text="字体", bg=CARD, fg=TEXT, font=font(12, "bold"), width=8, anchor="w").pack(side="left")
        self.font_family_combo = PillSelect(
            fam_row, variable=self.tmp_font_family,
            values=list(self.app.font_family_options()),
            px=px, font_factory=font, width=260, height=36,
        )
        self.font_family_combo.pack(side="left", padx=(px(6), 0))
        tk.Label(
            fam_row, text="系统已安装的中文字体", bg=CARD, fg=SUBTLE, font=font(10.5),
        ).pack(side="right")
        fam_hint = tk.Label(
            holder, text="界面标题、按钮与列表将统一使用所选字体；若所选字体不可用会自动回退到默认字体。",
            bg=CARD, fg=MUTED, font=font(10.5), anchor="w", justify="left",
        )
        fam_hint.pack(fill="x", pady=(px(6), 0))
        self._auto_wrap(fam_hint, holder, reserve=12)
        self._separator(holder)

        # 字体大小
        self._section_label(holder, "字体大小")
        scale_row = tk.Frame(holder, bg=CARD)
        scale_row.pack(fill="x")
        tk.Label(scale_row, text="字体缩放", bg=CARD, fg=TEXT, font=font(12, "bold"), width=8, anchor="w").pack(side="left")
        self.font_scale_combo = PillSelect(
            scale_row, variable=self.tmp_font_scale, values=list(FONT_SCALE_OPTIONS),
            px=px, font_factory=font, width=180, height=36,
        )
        self.font_scale_combo.pack(side="left", padx=(px(6), 0))
        tk.Label(
            scale_row, text="默认标准（100%）", bg=CARD, fg=SUBTLE, font=font(10.5),
        ).pack(side="right")
        scale_hint = tk.Label(
            holder, text="同时放大或缩小侧边栏与主界面的文字；保存后立即生效。",
            bg=CARD, fg=MUTED, font=font(10.5), anchor="w", justify="left",
        )
        scale_hint.pack(fill="x", pady=(px(6), 0))
        self._auto_wrap(scale_hint, holder, reserve=12)
        self._separator(holder)

        # 主题
        self._section_label(holder, "界面主题")
        theme_row = tk.Frame(holder, bg=CARD)
        theme_row.pack(fill="x")
        tk.Label(theme_row, text="主题", bg=CARD, fg=TEXT, font=font(12, "bold"), width=8, anchor="w").pack(side="left")
        self.theme_combo = PillSelect(
            theme_row, variable=self.tmp_theme, values=list(THEME_OPTIONS),
            px=px, font_factory=font, width=180, height=36,
        )
        self.theme_combo.pack(side="left", padx=(px(6), 0))
        tk.Label(
            theme_row, text="跟随系统 / 浅色 / 深色 / 自定义", bg=CARD, fg=SUBTLE, font=font(10.5),
        ).pack(side="right")
        theme_hint = tk.Label(
            holder,
            text="默认跟随系统，按 Windows 的应用亮暗设置自动切换；选择「自定义」可使用自定义主题颜色，明暗背景仍随系统自动适配。",
            bg=CARD, fg=MUTED, font=font(10.5), anchor="w", justify="left",
        )
        theme_hint.pack(fill="x", pady=(px(6), 0))
        self._auto_wrap(theme_hint, holder, reserve=12)

        # 自定义主题颜色（仅主题为「自定义」时显示）
        cf = tk.Frame(holder, bg=CARD)
        self.custom_color_frame = cf
        color_row = tk.Frame(cf, bg=CARD)
        color_row.pack(fill="x", pady=(px(12), 0))
        tk.Label(color_row, text="主题颜色", bg=CARD, fg=TEXT, font=font(12, "bold"), width=8, anchor="w").pack(side="left")
        self.custom_color_swatch = tk.Canvas(
            color_row, width=px(36), height=px(36), bg=CARD, highlightthickness=0, bd=0, cursor="hand2",
        )
        self.custom_color_swatch.pack(side="left", padx=(px(6), px(8)))
        self.custom_color_swatch.bind("<Button-1>", lambda _e: self._pick_custom_color())
        self.custom_color_entry = RoundedEntry(
            color_row, textvariable=self.tmp_custom_color, px=px, font_factory=font,
        )
        self.custom_color_entry.pack(side="left", fill="x", expand=True, padx=(0, px(8)))
        self.custom_color_entry.bind("<FocusOut>", self._on_color_entry_focus_out, add="+")
        self.btn_pick_color = PillButton(
            color_row, text="选择颜色…", variant="outline", command=self._pick_custom_color,
            px=px, font_factory=font, font_size=11.5, font_weight="normal", height=36, pad_x=16,
        )
        self.btn_pick_color.pack(side="left")

        preset_row = tk.Frame(cf, bg=CARD)
        preset_row.pack(fill="x", pady=(px(8), 0))
        tk.Label(
            preset_row, text="常用颜色", bg=CARD, fg=MUTED, font=font(10.5),
        ).pack(side="left", padx=(0, px(10)))
        self._color_chips = []
        for preset in CUSTOM_THEME_PRESET_COLORS:
            chip = tk.Canvas(
                preset_row, width=px(24), height=px(24), bg=CARD,
                highlightthickness=0, bd=0, cursor="hand2",
            )
            chip.pack(side="left", padx=(0, px(8)))
            chip.bind("<Button-1>", lambda _e, c=preset: self._set_custom_color(c))
            self._color_chips.append((chip, preset))
        color_hint = tk.Label(
            cf,
            text="支持输入 #RRGGBB 十六进制颜色，也可点击色块或「选择颜色…」从调色板选取；自定义颜色会应用到主按钮、选中状态与强调色。",
            bg=CARD, fg=MUTED, font=font(10.5), anchor="w", justify="left",
        )
        color_hint.pack(fill="x", pady=(px(6), 0))
        self._auto_wrap(color_hint, cf, reserve=12)
        self._theme_trace = self.tmp_theme.trace_add(
            "write", lambda *_: self._sync_custom_color_visibility(),
        )
        self._custom_color_trace = self.tmp_custom_color.trace_add(
            "write", lambda *_: self._redraw_custom_color_controls(),
        )
        self._sync_custom_color_visibility()
        return page

    def _sync_custom_color_visibility(self) -> None:
        try:
            show = self.tmp_theme.get() == "自定义"
            changed = False
            if show:
                if not self.custom_color_frame.winfo_manager():
                    self.custom_color_frame.pack(fill="x")
                    changed = True
                self._redraw_custom_color_controls()
            elif self.custom_color_frame.winfo_manager():
                self.custom_color_frame.pack_forget()
                changed = True
            if changed:
                self._schedule_card_sync("appearance")
        except tk.TclError:
            pass

    def _redraw_custom_color_controls(self) -> None:
        px = self.px
        try:
            raw = self.tmp_custom_color.get().strip()
            valid = is_valid_hex_color(raw)
            color = normalize_hex_color(raw) if valid else None
            swatch = self.custom_color_swatch
            sw = int(swatch.cget("width"))
            sh = int(swatch.cget("height"))
            swatch.delete("all")
            swatch_bg = swatch.cget("bg")
            try:
                photo = _pill_photo(
                    swatch, sw, sh, fill=color or HOVER_BG,
                    border=BORDER_STRONG if valid else BORDER, bg=swatch_bg,
                    radius=px(10), border_width=1.0,
                )
                self._swatch_photo = photo
                swatch.create_image(0, 0, anchor="nw", image=photo)
            except Exception:
                draw_round_rect(
                    swatch, 0.5, 0.5, sw - 0.5, sh - 0.5, px(10),
                    fill=color or HOVER_BG, outline=BORDER_STRONG if valid else BORDER, width=1,
                )
            if not valid:
                swatch.create_text(sw / 2.0, sh / 2.0, text="?", fill=MUTED, font=self.font(14, "bold"))
            chip_photos: list[tk.PhotoImage] = []
            for chip, chip_color in self._color_chips:
                cw = int(chip.cget("width"))
                ch = int(chip.cget("height"))
                chip.delete("all")
                selected = bool(color) and chip_color.upper() == color.upper()
                chip_bg = chip.cget("bg")
                try:
                    photo = _pill_photo(
                        chip, cw, ch, fill=chip_color,
                        border=TEXT if selected else chip_color, bg=chip_bg,
                        radius=px(7), border_width=px(2) if selected else 1.0,
                    )
                    chip_photos.append(photo)
                    chip.create_image(0, 0, anchor="nw", image=photo)
                except Exception:
                    draw_round_rect(
                        chip, 0.5, 0.5, cw - 0.5, ch - 0.5, px(7),
                        fill=chip_color, outline=TEXT if selected else chip_color,
                        width=px(2) if selected else 1,
                    )
            self._chip_photos = chip_photos
        except tk.TclError:
            pass

    def _set_custom_color(self, color: str) -> None:
        self.tmp_custom_color.set(normalize_hex_color(color))

    def _on_color_entry_focus_out(self, _event=None) -> None:
        raw = self.tmp_custom_color.get().strip()
        if is_valid_hex_color(raw):
            self.tmp_custom_color.set(normalize_hex_color(raw))
        self._redraw_custom_color_controls()

    def _pick_custom_color(self) -> None:
        current = normalize_hex_color(self.tmp_custom_color.get())
        try:
            _rgb, chosen = colorchooser.askcolor(color=current, parent=self, title="选择主题颜色")
        except tk.TclError:
            return
        if chosen:
            self.tmp_custom_color.set(normalize_hex_color(chosen))

    def _build_help_page(self, parent: tk.Widget) -> tk.Frame:
        px = self.px
        font = self.font
        page = self._make_page(parent)
        self._page_heading(page, "使用说明", "快速了解功能、格式与常见问题")
        wrap = tk.Frame(page, bg=CARD)
        wrap.pack(fill="x", padx=px(8), pady=px(8))
        content = tk.Frame(wrap, bg=CARD)
        content.pack(fill="x", padx=px(8), pady=px(2))
        blocks: list[tuple[str, str]] = []

        def add(content_text: str, tag: str = "body") -> None:
            blocks.append((str(content_text), tag))

        add("功能与界面", "h1")
        add("1. 左侧侧边栏可在「音乐转 MP3」与「视频转音频」之间切换；顶部左上角的侧边栏按钮可随时隐藏或显示侧边栏，侧边栏底部提供设置按钮（齿轮图标）与「帮助」菜单。", "li")
        add("2. 未添加文件时工作区只显示居中的选择按钮；添加文件后显示详细列表、进度与开始转换按钮。", "li")
        add("3. 点击顶部「设置」或侧边栏底部齿轮会直接打开设置窗口；音乐转 MP3 与视频转音频设置合并在「转换设置」章节中，所有设置项在同一页面内滚动显示，滚动到对应章节时顶部分页按钮会自动选中，点击分页按钮也可快速跳转到对应位置。", "li")
        add("4. 点击顶部或侧边栏的「帮助」会弹出菜单，内含「使用说明」与「关于」两个入口。", "li")

        add("字体与主题", "h2")
        add("• 在「设置 → 字体与主题」中可选择界面字体、字体缩放比例与跟随系统/浅色/深色/自定义主题。", "li")
        add("• 选择「自定义」主题时，可输入十六进制颜色、点击常用色块或使用「选择颜色…」调色板自定义主题颜色；字体与主题设置保存后立即生效，选择「跟随系统」或「自定义」时会随 Windows 浅色/深色模式自动切换背景。", "li")

        add("音乐转 MP3", "h2")
        add("• 点击「选择文件夹」或「选择文件」添加音乐；选择文件夹会自动递归扫描子文件夹，再次添加相同文件会自动去重。", "li")
        add("• 输出目录留空时为自动模式：选择文件夹会在同级生成「文件夹名_MP3」，选择单个文件会在同级生成「MP3输出」。", "li")
        add("• 默认 320 kbps，也可选择 256 / 192 / 128 kbps 或 V0 可变码率，只对需要转码的文件生效。", "li")
        add("• 已经是 MP3 的文件（包括解密后本身是 MP3 的加密文件）会直接复制，不二次压缩。", "li")
        add("• 支持的加密格式：网易云 NCM；QQ 音乐 QMC / QMCFLAC / QMCOGG / TKM / TM / MFLAC / MGG 系列；酷狗 KGM / KGMA / KGG / VPR；酷我 KWM；虾米 XM / X2M / X3M；Moo 音乐 BKC 系列。", "li")
        add("• 支持普通音频：MP3、FLAC、WAV、M4A、AAC、OGG、OPUS、WMA、APE、AIFF、ALAC、WV、MKA。", "li")

        add("视频转音频", "h2")
        add("• 点击侧边栏的「视频转音频」，选择视频或文件夹，将视频中的音轨提取为音频文件。", "li")
        add("• 支持 MP4、M4V、MKV、MOV、AVI、WMV、FLV、WEBM、TS、MTS、M2TS、MPG、MPEG、3GP、RMVB、VOB、OGV、ASF、F4V 等常见视频格式。", "li")
        add("• 输出格式可选 MP3（兼容性最好）、M4A（AAC）、WAV（无损）或 FLAC（无损）；MP3 / M4A 可在设置中调整音频码率。", "li")
        add("• 视频输出目录留空时为自动模式：选择文件夹会在同级生成「文件夹名_音频」，选择单个视频会在同级生成「视频音频」。", "li")
        add("• 如果视频本身没有音轨，转换会失败并提示「该视频没有可用的音轨」，不影响其他文件。", "li")

        add("重名规则与日志", "h2")
        add("• 两个功能默认都不覆盖已有文件，遇到重名会自动编号为「歌曲 (1).mp3」或「视频 (1).mp3」等。", "li")
        add("• 开启覆盖后，同一批次内的重名文件仍会自动编号，避免互相覆盖。", "li")
        add("• 开启「保留子文件夹结构」时，输出目录内会保持与来源相同的相对目录层级。", "li")
        add("• 每次转换都会在输出目录生成「转换日志_日期_时间.txt」，记录每个文件的结果与失败原因。", "li")

        add("常见问题", "h2")
        add("• 为什么有文件失败？可能是文件损坏、下载不完整，或加密版本尚未被解密组件支持。选中红色条目可在列表下方查看原因，完整记录见输出目录的转换日志。", "li")
        add("• 转换中可以取消吗？可以。已完成的文件会保留，未完成的临时文件会自动清理，不会破坏原文件。", "li")
        add("• 为什么 Windows 提示程序未知？程序未购买商业代码签名证书，可能触发 SmartScreen 提示，确认来源后可点击「更多信息 → 仍要运行」。", "li")
        add("• 软件会联网或上传文件吗？不会。解密与转码都在本机完成，不联网、不上传文件。", "li")

        add("使用提醒", "h2")
        add("本工具只做本地格式转换，不提供音视频下载服务，也不绕过付费内容的获取环节。请仅转换您本人合法购买、下载或拥有使用权的音乐与视频文件，并遵守相应软件的服务条款与当地法律。", "note")

        text = tk.Text(
            content, wrap="char", bd=0, highlightthickness=0, relief="flat",
            bg=CARD, fg=TEXT_BODY, font=font(11.5),
            padx=px(4), pady=px(2), height=1, cursor="arrow",
            insertwidth=0, takefocus=0, spacing1=0, spacing2=0, spacing3=0,
        )
        text.tag_configure("h1", font=font(15, "bold"), foreground=TEXT, spacing1=px(2), spacing3=px(6))
        text.tag_configure("h2", font=font(12, "bold"), foreground=TEXT, spacing1=px(14), spacing3=px(6))
        text.tag_configure("li", font=font(11.5), foreground=TEXT_BODY, lmargin1=px(8), lmargin2=px(22), spacing3=px(5))
        text.tag_configure("note", font=font(10.5), foreground=MUTED, spacing1=px(10), spacing3=px(8), lmargin1=px(2), lmargin2=px(2))
        for idx, (block_text, tag) in enumerate(blocks):
            if idx:
                text.insert("end", "\n", tag)
            text.insert("end", block_text, tag)
        text.configure(state="disabled")
        text.pack(fill="x")
        text.bind("<MouseWheel>", self._on_mousewheel)

        fit_state = {"width": -1, "busy": False, "pending": None}

        def _fit_help_text(_event=None) -> None:
            try:
                if not self.winfo_viewable():
                    return
                width = text.winfo_width()
            except tk.TclError:
                return
            if width <= 1 or width == fit_state["width"]:
                return
            if fit_state["busy"]:
                fit_state["pending"] = width
                return
            fit_state["busy"] = True
            fit_state["width"] = width
            try:
                first_info = text.dlineinfo("1.0")
                line_h = first_info[3] if first_info else max(1, int(text.tk.call("font", "metrics", text.cget("font"), "-linespace")))
                try:
                    total_px = int(text.count("1.0", "end-1c", "ypixels")[0]) + px(6)
                except Exception:
                    total_px = 0
                if total_px > 0:
                    needed = max(1, -(-total_px // max(1, line_h)))
                    if int(text.cget("height")) != needed:
                        text.configure(height=needed)
            except tk.TclError:
                pass
            finally:
                fit_state["busy"] = False
                pending = fit_state["pending"]
                fit_state["pending"] = None
                if pending is not None and pending != fit_state["width"]:
                    self.after_idle(_fit_help_text)

        self._fit_help_text = _fit_help_text
        text.bind("<Configure>", _fit_help_text)
        self.after_idle(_fit_help_text)
        return page

    def _build_about_page(self, parent: tk.Widget) -> tk.Frame:
        """构建“关于”分页（版本信息、使用说明、支持与反馈）。"""
        px = self.px
        font = self.font
        page = self._make_page(parent)
        self._page_heading(page, "关于", "关于转音频与第三方组件")
        box = tk.Frame(page, bg=CARD)
        box.pack(fill="x", padx=px(8), pady=px(2))

        top = tk.Frame(box, bg=CARD)
        top.pack(fill="x", pady=(0, 0))
        if self.app.logo_img is not None:
            tk.Label(top, image=self.app.logo_img, bg=CARD, bd=0).pack()
        tk.Label(top, text=APP_NAME, bg=CARD, fg=TEXT, font=font(18, "bold")).pack(pady=(px(4), 0))
        tk.Label(top, text=f"版本 v{APP_VERSION}", bg=CARD, fg=MUTED, font=font(11)).pack(pady=(0, 0))
        tk.Label(
            top, text="在本地批量转换加密音乐与视频音轨。",
            bg=CARD, fg=TEXT_SOFT, font=font(11.5),
        ).pack(pady=(px(4), 0))

        info_card = RoundedCard(box, inset=px(10), radius=px(12), fill=SURFACE, outline=BORDER_SUBTLE, auto_height=True)
        info_card.pack(fill="x", padx=px(30), pady=(px(8), 0))
        info = tk.Frame(info_card.body, bg=SURFACE)
        info.pack(fill="x", padx=px(8), pady=px(2))
        rows = (
            ("解密组件", "Unlock Music CLI v0.2.20 · MIT 许可"),
            ("转码组件", "FFmpeg 8.0.1 · GPL v3 许可"),
            ("隐私说明", "全程本地处理，不联网、不上传文件"),
        )
        for idx, (k, v) in enumerate(rows):
            tk.Label(info, text=k, bg=SURFACE, fg=MUTED, font=font(11), anchor="w").grid(
                row=idx, column=0, sticky="w", padx=(0, px(14)), pady=px(2),
            )
            tk.Label(info, text=v, bg=SURFACE, fg=TEXT_SOFT, font=font(11), anchor="w", justify="left").grid(
                row=idx, column=1, sticky="w", pady=px(2),
            )
        info.columnconfigure(1, weight=1)
        info_card.sync_height()

        support_card = RoundedCard(
            box, inset=px(10), radius=px(12), fill=SURFACE,
            outline=BORDER_SUBTLE, auto_height=True,
        )
        support_card.pack(fill="x", padx=px(30), pady=(px(8), 0))
        support = tk.Frame(support_card.body, bg=SURFACE)
        support.pack(fill="x", padx=px(8), pady=px(2))
        tk.Label(
            support, text="支持与反馈", bg=SURFACE, fg=SECTION_FG, font=font(12.5, "bold"),
        ).pack(anchor="w", pady=(0, px(7)))

        def _support_badge(kind: str, bg: str, parent: tk.Widget) -> tk.Canvas:
            side = px(30)
            icon_side = px(15)
            badge = tk.Canvas(
                parent, width=side, height=side, bg=bg, highlightthickness=0, bd=0,
            )
            try:
                photo = _pill_photo(
                    badge, side, side, fill=PRIMARY_SOFT, border="", bg=bg,
                    radius=side / 2.0, border_width=0.0,
                    icon=kind, icon_color=SOFT_FG,
                    icon_x=(side - icon_side) / 2.0, icon_y=(side - icon_side) / 2.0,
                    icon_size=icon_side, icon_stroke=max(1.5, px(1.5)),
                )
                badge._badge_photo = photo
                badge.create_image(0, 0, anchor="nw", image=photo)
            except Exception:
                badge.create_oval(1, 1, side - 1, side - 1, fill=PRIMARY_SOFT, outline="")
                draw_icon(
                    badge, kind, (side - icon_side) / 2.0, (side - icon_side) / 2.0,
                    icon_side, SOFT_FG, max(1.5, px(1.5)),
                )
            return badge

        def _support_row(
            kind: str, title: str, subtitle: str, button_text: str,
            command, *, divider: bool,
        ) -> None:
            if divider:
                tk.Frame(support, bg=HAIRLINE, height=1).pack(fill="x", pady=px(9))
            row = tk.Frame(support, bg=SURFACE)
            row.pack(fill="x")
            _support_badge(kind, SURFACE, row).pack(side="left", padx=(0, px(10)))
            text_box = tk.Frame(row, bg=SURFACE)
            text_box.pack(side="left", fill="x", expand=True)
            tk.Label(
                text_box, text=title, bg=SURFACE, fg=TEXT, font=font(11.5, "bold"),
            ).pack(anchor="w")
            tk.Label(
                text_box, text=subtitle, bg=SURFACE, fg=MUTED, font=font(10.5),
                anchor="w", justify="left",
            ).pack(anchor="w", pady=(px(1), 0))
            PillButton(
                row, text=button_text, variant="soft", command=command,
                px=px, font_factory=font, font_size=11, font_weight="normal",
                height=32, pad_x=14,
            ).pack(side="right", padx=(px(10), 0))

        _support_row(
            "heart", "打赏作者", "喜欢这个小工具，欢迎请作者喝杯咖啡",
            "打赏作者", lambda: self.app.open_donate_dialog(), divider=False,
        )
        _support_row(
            "message", "问题反馈", "遇到问题或有改进建议，告诉我们",
            "问题反馈", lambda: self.app.open_feedback_dialog(), divider=True,
        )
        _support_row(
            "code", "GitHub 开源仓库", GITHUB_REPO_URL.replace("https://", ""),
            "打开", lambda: webbrowser.open(GITHUB_REPO_URL, new=2), divider=True,
        )
        support_card.sync_height()

        tk.Label(
            box, text="使用说明将在默认浏览器中打开；第三方组件许可说明可在下方查看，完整许可文本位于 licenses 文件夹。",
            bg=CARD, fg=SUBTLE, font=font(10.5),
        ).pack(pady=(px(6), 0))
        actions = tk.Frame(box, bg=CARD)
        actions.pack(pady=(px(8), 0))
        PillButton(
            actions, text="查看使用说明", icon="file", variant="outline",
            command=self.app.open_help_dialog,
            px=px, font_factory=font, font_size=11.5, font_weight="normal", height=34, pad_x=16,
        ).pack(side="left", padx=(0, px(8)))
        PillButton(
            actions, text="查看第三方许可说明", icon="file", variant="outline",
            command=self.app.open_third_party_notices,
            px=px, font_factory=font, font_size=11.5, font_weight="normal", height=34, pad_x=16,
        ).pack(side="left")
        return page

    def show_tab(self, key: str) -> None:
        """切换到指定分页并滚动到对应章节。"""
        if key in ("video", "help"):
            key = "convert" if key == "video" else "about"
        if key not in self._pages:
            return
        self._set_active_tab(key)
        self._scroll_to_section(key)
        self._set_footer_hint("")

    def _set_footer_hint(self, text: str, is_error: bool = False) -> None:
        color = ERROR if is_error else (SUCCESS if text.startswith("已") and "生效" in text else MUTED)
        self.footer_hint.configure(text=text, fg=color)

    def _refresh_ffmpeg_text(self) -> None:
        targets = [(self.ffmpeg_value_label, self.ffmpeg_hint)]
        path = self.tmp_ffmpeg
        if path is None:
            for value_label, hint_label in targets:
                value_label.configure(text="未找到 FFmpeg", fg=ERROR)
                hint_label.configure(text="未找到 FFmpeg，请点击右侧「更改…」选择 ffmpeg.exe。", fg=ERROR)
            return
        try:
            bundled = path.resolve(strict=False) == (app_dir() / "bin" / "ffmpeg.exe").resolve(strict=False)
        except OSError:
            bundled = False
        for value_label, hint_label in targets:
            value_label.configure(text="内置版本（推荐）" if bundled else "自定义路径", fg=TEXT_SOFT)
            hint_label.configure(text=f"程序：{path}", fg=MUTED)

    def _browse_video_output(self) -> None:
        current = self.tmp_video_output.get().strip().strip('"')
        initial = self.app._initial_input_dir()
        if current:
            try:
                p = Path(os.path.expandvars(os.path.expanduser(current)))
                if p.is_dir():
                    initial = str(p)
            except Exception:
                pass
        folder = filedialog.askdirectory(
            parent=self, title="选择音频输出文件夹", initialdir=initial, mustexist=False,
        )
        if folder:
            self.tmp_video_output.set(folder)
            self._set_footer_hint("已选择输出目录，点击「保存设置」后生效。")

    def _browse_output(self) -> None:
        current = self.tmp_output.get().strip().strip('"')
        initial = self.app._initial_input_dir()
        if current:
            try:
                p = Path(os.path.expandvars(os.path.expanduser(current)))
                if p.is_dir():
                    initial = str(p)
            except Exception:
                pass
        folder = filedialog.askdirectory(
            parent=self, title="选择 MP3 输出文件夹", initialdir=initial, mustexist=False,
        )
        if folder:
            self.tmp_output.set(folder)
            self._set_footer_hint("已选择输出目录，点击「保存设置」后生效。")

    def _change_ffmpeg(self) -> None:
        initial = self.tmp_ffmpeg.parent if self.tmp_ffmpeg else (app_dir() / "bin")
        path = self.app._pick_ffmpeg_path(self, initial)
        if path is not None:
            self.tmp_ffmpeg = path
            self._refresh_ffmpeg_text()
            self._set_footer_hint("已选择新的 FFmpeg，点击「保存设置」后生效。")

    def _restore_defaults(self) -> None:
        if self._active_tab == "appearance":
            self.tmp_font_family.set(self.app.default_family)
            self.tmp_font_scale.set(DEFAULT_FONT_SCALE)
            self.tmp_theme.set(DEFAULT_THEME)
            self.tmp_custom_color.set(DEFAULT_CUSTOM_THEME_COLOR)
            self._set_footer_hint("已恢复字体与主题默认选项，点击「保存设置」后生效。")
            return
        if self._active_tab == "general":
            self.tmp_close_action.set(DEFAULT_CLOSE_ACTION)
            self.tmp_confirm_exit.set(DEFAULT_CONFIRM_EXIT)
            self.tmp_auto_open_output.set(DEFAULT_AUTO_OPEN_OUTPUT)
            self._set_footer_hint("已恢复常规设置默认选项，点击「保存设置」后生效。")
            return
        if self._active_tab == "about":
            self._set_footer_hint("「关于」页没有需要恢复的默认选项。")
            return
        self.tmp_output.set("")
        self.tmp_bitrate.set(DEFAULT_BITRATE)
        self.tmp_preserve.set(True)
        self.tmp_overwrite.set(False)
        self.tmp_video_output.set("")
        self.tmp_video_format.set(DEFAULT_VIDEO_FORMAT)
        self.tmp_video_bitrate.set(DEFAULT_VIDEO_BITRATE)
        self.tmp_video_preserve.set(True)
        self.tmp_video_overwrite.set(False)
        self._set_footer_hint("已恢复音乐与视频转换默认选项（不含 FFmpeg 路径），点击「保存设置」后生效。")

    def _validate_output(self, raw: str, tab: str, title: str) -> str | None:
        raw = raw.strip().strip('"')
        if not raw:
            return ""
        try:
            out_path = Path(os.path.expandvars(os.path.expanduser(raw))).resolve(strict=False)
            if out_path.exists() and not out_path.is_dir():
                messagebox.showerror("输出目录无效", f"该路径不是文件夹：\n{out_path}", parent=self)
                self.show_tab(tab)
                return None
            return str(out_path)
        except Exception as exc:
            messagebox.showerror("输出目录无效", f"无法识别该输出目录：\n{raw}\n\n{exc}", parent=self)
            self.show_tab(tab)
            return None

    def _save(self) -> None:
        """校验并保存设置，通知主应用应用新的外观与行为。"""
        music_raw = self._validate_output(self.tmp_output.get(), "convert", "音乐转MP3")
        if music_raw is None:
            return
        video_raw = self._validate_output(self.tmp_video_output.get(), "convert", "视频转音频")
        if video_raw is None:
            return

        app = self.app
        old_family = str(app.settings.get("font_family", app.family) or app.family)
        old_scale = str(app.settings.get("font_scale", DEFAULT_FONT_SCALE) or DEFAULT_FONT_SCALE)
        old_theme = str(app.settings.get("theme", app.theme) or app.theme)
        old_close_action = getattr(app, "close_action", DEFAULT_CLOSE_ACTION)
        old_confirm_exit = bool(getattr(app, "confirm_exit", DEFAULT_CONFIRM_EXIT))
        old_auto_open_output = bool(getattr(app, "auto_open_output", DEFAULT_AUTO_OPEN_OUTPUT))
        old_custom_color = normalize_hex_color(
            str(app.settings.get("custom_theme_color", getattr(app, "custom_theme_color", DEFAULT_CUSTOM_THEME_COLOR)) or DEFAULT_CUSTOM_THEME_COLOR)
        )
        new_family = self.tmp_font_family.get().strip() or app.default_family
        new_scale = self.tmp_font_scale.get()
        if new_scale not in FONT_SCALE_MAP:
            new_scale = DEFAULT_FONT_SCALE
        new_theme = self.tmp_theme.get()
        if new_theme not in THEME_OPTIONS:
            new_theme = DEFAULT_THEME
        raw_custom_color = self.tmp_custom_color.get().strip()
        if new_theme == "自定义" and not is_valid_hex_color(raw_custom_color):
            messagebox.showerror(
                "颜色格式无效",
                "请输入有效的十六进制颜色，例如 #3B82F6，或点击「选择颜色…」重新选取。",
                parent=self,
            )
            self.show_tab("appearance")
            return
        new_custom_color = (
            normalize_hex_color(raw_custom_color)
            if is_valid_hex_color(raw_custom_color)
            else old_custom_color
        )
        app.output_var.set(music_raw)
        app.bitrate_var.set(self.tmp_bitrate.get())
        app.preserve_var.set(bool(self.tmp_preserve.get()))
        app.overwrite_var.set(bool(self.tmp_overwrite.get()))
        app.video_output_var.set(video_raw)
        app.video_format_var.set(self.tmp_video_format.get())
        app.video_bitrate_var.set(self.tmp_video_bitrate.get())
        app.video_preserve_var.set(bool(self.tmp_video_preserve.get()))
        app.video_overwrite_var.set(bool(self.tmp_video_overwrite.get()))
        app.ffmpeg_path = self.tmp_ffmpeg
        if self.tmp_ffmpeg is not None:
            app.settings["ffmpeg_path"] = str(self.tmp_ffmpeg)
        else:
            app.settings.pop("ffmpeg_path", None)
        new_close_action = self.tmp_close_action.get()
        if new_close_action not in CLOSE_ACTION_OPTIONS:
            new_close_action = DEFAULT_CLOSE_ACTION
        app.close_action = new_close_action
        app.settings["close_action"] = new_close_action
        new_confirm_exit = bool(self.tmp_confirm_exit.get())
        new_auto_open_output = bool(self.tmp_auto_open_output.get())
        app.confirm_exit = new_confirm_exit
        app.auto_open_output = new_auto_open_output
        app.settings["confirm_exit"] = new_confirm_exit
        app.settings["auto_open_output"] = new_auto_open_output
        app.settings.pop("tray_notify", None)
        app.settings.pop("notify_on_done", None)
        app.settings["font_family"] = new_family
        app.settings["font_scale"] = new_scale
        app.settings["theme"] = new_theme
        app.settings["custom_theme_color"] = new_custom_color
        app._refresh_tool_status()
        app.video_page.on_settings_changed()
        app._save_settings()
        app._on_output_changed()
        appearance_changed = (
            new_family != old_family
            or new_scale != old_scale
            or new_theme != old_theme
            or new_custom_color != old_custom_color
        )
        self._close()
        app.sync_tray_icon()
        general_changed = (
            new_close_action != old_close_action
            or new_confirm_exit != old_confirm_exit
            or new_auto_open_output != old_auto_open_output
        )
        if appearance_changed:
            app.apply_saved_appearance(new_family, new_scale, new_theme, new_custom_color)
        elif general_changed:
            app._toast("设置已保存，常规设置已更新。")
        else:
            app._toast("设置已保存。")

    def _cancel(self) -> None:
        """放弃本次修改并关闭设置窗口。"""
        self._close()

    def _close(self) -> None:
        """清理资源并关闭设置窗口。"""
        if self._closed:
            return
        self._closed = True
        try:
            self.grab_release()
        except tk.TclError:
            pass
        try:
            self.destroy()
        except tk.TclError:
            pass
