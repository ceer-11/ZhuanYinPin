"""主窗口控制器 MusicToMp3App：音乐转 MP3 页面、任务调度与全局偏好。"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime
import math
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, ttk
import traceback
import webbrowser

from ..core.converter import (
    ALL_SUFFIXES,
    APP_NAME,
    APP_VERSION,
    BITRATE_OPTIONS,
    ConvertOptions,
    ConverterEngine,
    DEFAULT_BITRATE,
    TaskItem,
    _path_key,
    format_size,
    scan_paths,
)
from ..core.video_converter import (
    DEFAULT_VIDEO_BITRATE,
    DEFAULT_VIDEO_FORMAT,
    VIDEO_BITRATE_OPTIONS,
    VIDEO_FORMAT_OPTIONS,
    VIDEO_SUFFIXES,
    VideoConvertOptions,
    VideoConverterEngine,
    scan_video_paths,
)
from ..config import (
    CLOSE_ACTION_OPTIONS,
    CLOSE_ACTION_TRAY,
    DEFAULT_AUTO_OPEN_OUTPUT,
    DEFAULT_CLOSE_ACTION,
    DEFAULT_CONFIRM_EXIT,
    DEFAULT_FONT_SCALE,
    DEFAULT_SIDEBAR_WIDTH,
    FONT_FAMILY_PREFERENCES,
    FONT_SCALE_MAP,
    SETTINGS_DIR,
    SIDEBAR_MAX_WIDTH,
    SIDEBAR_MIN_WIDTH,
    WORKSPACE_MAX_WIDTH,
    app_dir,
    load_settings,
    resource_dir,
    save_settings,
)
from ..theme import *
from ..theme import expose_theme_colors

expose_theme_colors(globals())

from ..system.integration import (
    _acquire_single_instance,
    _close_win_handle,
    _consume_show_event,
    _create_show_event_handle,
    enable_dpi_awareness,
    open_folder,
    open_in_explorer,
)
from .rendering import (
    _build_atlas_photos,
    _capture_screen_rgb,
    _corner_photo,
    draw_icon,
    draw_round_rect,
)
from .widgets import PillButton, RoundedCard, RoundedMenu, RoundedProgress, SidebarButton
from .settings_dialog import SettingsDialog
from .dialogs import DonateDialog, FeedbackDialog, NoticesDialog, build_help_html_page
from ..system.dragdrop import install_file_drop
from ..system.tray import SystemTray
from .video_panel import VideoPanel


class MusicToMp3App:
    """主应用控制器：管理音乐转 MP3 页面、任务列表、转换线程与全局偏好。"""
    def __init__(
        self,
        root: tk.Tk,
        startup_paths: list[str] | None = None,
        preset_output: str | None = None,
        auto_start: bool = False,
    ):
        """初始化主窗口：读取设置、准备主题/字体/工具路径，构建界面并注册轮询与关闭事件。"""
        self.root = root
        self.settings = load_settings()
        # 一次性迁移为默认「退出程序」；之后用户仍可在设置中主动选择「最小化到托盘」。
        if not self.settings.get("close_action_default_exit_v1"):
            self.settings["close_action"] = DEFAULT_CLOSE_ACTION
            self.settings["close_action_default_exit_v1"] = True
            save_settings(self.settings)
        saved_close_action = str(self.settings.get("close_action", DEFAULT_CLOSE_ACTION) or DEFAULT_CLOSE_ACTION)
        self.close_action = saved_close_action if saved_close_action in CLOSE_ACTION_OPTIONS else DEFAULT_CLOSE_ACTION
        self.confirm_exit = bool(self.settings.get("confirm_exit", DEFAULT_CONFIRM_EXIT))
        self.auto_open_output = bool(self.settings.get("auto_open_output", DEFAULT_AUTO_OPEN_OUTPUT))
        self._tray: SystemTray | None = None
        self._tray_events: queue.Queue[str] = queue.Queue()
        self._hidden_to_tray = False
        self._tray_poll_after: str | None = None
        self._show_event_handle = _create_show_event_handle()
        # 兼容旧版本自动保存的“浅色（默认）”：一次性迁移为跟随系统
        if not self.settings.get("theme_follow_default_v2"):
            old_theme = self.settings.get("theme")
            if old_theme == "浅色（默认）":
                self.settings["theme"] = "跟随系统"
                save_settings(self.settings)
            self.settings["theme_follow_default_v2"] = True
        theme_label = str(self.settings.get("theme", DEFAULT_THEME) or DEFAULT_THEME)
        if theme_label not in THEME_OPTIONS:
            theme_label = DEFAULT_THEME
        self.theme = theme_label
        self.custom_theme_color = normalize_hex_color(
            str(self.settings.get("custom_theme_color", DEFAULT_CUSTOM_THEME_COLOR) or DEFAULT_CUSTOM_THEME_COLOR)
        )
        self._resolved_theme = apply_theme(theme_label, self.custom_theme_color)
        self._auto_start = auto_start
        self.scale = max(1.0, min(2.5, root.winfo_fpixels("1i") / 96.0))
        self._system_families = self._collect_font_families()
        self.default_family = self._pick_font_family(self._system_families)
        saved_family = str(self.settings.get("font_family", "") or "").strip()
        if saved_family and (saved_family in self._system_families or not self._system_families):
            self.family = saved_family
        else:
            self.family = self.default_family
        scale_label = str(self.settings.get("font_scale", DEFAULT_FONT_SCALE) or DEFAULT_FONT_SCALE)
        self._font_scale_label = scale_label if scale_label in FONT_SCALE_MAP else DEFAULT_FONT_SCALE
        self._font_scale = FONT_SCALE_MAP.get(self._font_scale_label, 1.0)
        self.px = lambda n: int(round(n * self.scale))
        self.font = lambda size, weight="normal": (
            self.family, -max(8, int(round(self.px(size) * self._font_scale))), weight,
        )

        # 标题栏显示应用名称（不显示版本号）
        root.title(APP_NAME)
        root.configure(bg=BG)
        self._set_window_geometry()
        self._apply_icon()

        self.items: dict[int, TaskItem] = {}
        self._seen: set[str] = set()
        self._next_index = 0
        self._running = False
        self._cancel_event = threading.Event()
        self._engine: ConverterEngine | None = None
        self._event_queue: queue.Queue = queue.Queue()
        self._run_log_lines: list[str] = []
        self._run_start_time = 0.0
        self._run_counts = {"已完成": 0, "失败": 0, "已跳过": 0, "已取消": 0}
        self._run_total = 0
        self._run_done = 0
        self._toast_after: str | None = None
        self._last_log_path: Path | None = None
        self._auto_output: Path | None = None
        self._auto_source: Path | None = None

        # 输入/选项变量
        initial_output = preset_output if preset_output is not None else str(self.settings.get("output_dir", "") or "")
        self.output_var = tk.StringVar(value=initial_output)
        self.bitrate_var = tk.StringVar(value=str(self.settings.get("bitrate", DEFAULT_BITRATE)))
        if self.bitrate_var.get() not in BITRATE_OPTIONS:
            self.bitrate_var.set(DEFAULT_BITRATE)
        self.preserve_var = tk.BooleanVar(value=bool(self.settings.get("preserve_structure", True)))
        self.overwrite_var = tk.BooleanVar(value=bool(self.settings.get("overwrite", False)))

        # 视频转音频选项变量
        self.video_output_var = tk.StringVar(value=str(self.settings.get("video_output_dir", "") or ""))
        video_format = str(self.settings.get("video_format", DEFAULT_VIDEO_FORMAT))
        if video_format not in VIDEO_FORMAT_OPTIONS:
            video_format = DEFAULT_VIDEO_FORMAT
        self.video_format_var = tk.StringVar(value=video_format)
        video_bitrate = str(self.settings.get("video_bitrate", DEFAULT_VIDEO_BITRATE))
        if video_bitrate not in VIDEO_BITRATE_OPTIONS:
            video_bitrate = DEFAULT_VIDEO_BITRATE
        self.video_bitrate_var = tk.StringVar(value=video_bitrate)
        self.video_preserve_var = tk.BooleanVar(value=bool(self.settings.get("video_preserve_structure", True)))
        self.video_overwrite_var = tk.BooleanVar(value=bool(self.settings.get("video_overwrite", False)))

        active = str(self.settings.get("active_feature", "music") or "music")
        self.active_feature = active if active in ("music", "video") else "music"
        self._sidebar_visible = bool(self.settings.get("sidebar_visible", True))
        try:
            saved_sidebar_width = float(self.settings.get("sidebar_width", DEFAULT_SIDEBAR_WIDTH))
        except (TypeError, ValueError):
            saved_sidebar_width = float(DEFAULT_SIDEBAR_WIDTH)
        self._sidebar_width = int(round(max(
            float(SIDEBAR_MIN_WIDTH), min(float(SIDEBAR_MAX_WIDTH), saved_sidebar_width),
        )))
        self._sidebar_dragging = False
        self._sidebar_handle_hover = False
        self._sidebar_drag_after = None
        self._sidebar_pending_x = None

        # 工具路径
        self.ffmpeg_path: Path | None = self._find_ffmpeg()
        self.um_path: Path | None = self._find_um()

        # 图片资源
        self.logo_img: tk.PhotoImage | None = None
        try:
            logo_path = resource_dir() / "assets" / "logo.png"
            if logo_path.exists():
                source = tk.PhotoImage(file=str(logo_path))
                factor = max(1, int(round(source.width() / 64.0)))
                self.logo_img = source.subsample(factor)
        except Exception:
            self.logo_img = None

        self._configure_styles()
        self._build_ui()
        self._bind_events()
        self._install_file_drop()
        self._refresh_tool_status()
        self.output_var.trace_add("write", lambda *_: self._on_output_changed())
        self.root.after(60, self._apply_window_theme)

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._poll_after: str | None = None
        self._poll_after = self.root.after(60, self._poll_events)
        self._pending_appearance: tuple[str, str, str, str] | None = None
        self._system_theme_after: str | None = None
        self._system_theme_after = self.root.after(1200, self._watch_system_theme)
        self._tray_poll_after = self.root.after(120, self._poll_tray_events)
        self.sync_tray_icon()
        if startup_paths:
            self.root.after(200, lambda: self._startup_add(startup_paths))

    def _startup_add(self, paths: list[str]) -> None:
        """启动参数带入的文件/文件夹路径，延迟到界面就绪后加入列表。"""
        self.add_paths(paths)
        if self._auto_start and self.items:
            self.root.after(260, self.start_conversion)

    def _install_file_drop(self) -> None:
        """注册窗口文件拖放：把文件或文件夹直接拖到窗口即可加入任务列表。"""

        def apply() -> None:
            try:
                install_file_drop(self.root, self._on_files_dropped)
            except Exception:
                pass

        apply()
        # 窗口映射（首次显示、从最小化恢复）时 Tk 可能重设窗口过程，这里再挂一次确保生效
        self.root.bind("<Map>", lambda _event: apply(), add="+")
        self.root.after(500, apply)

    def _on_files_dropped(self, paths: list[str]) -> None:
        """处理拖入的路径：按当前功能页路由到音乐或视频任务列表。"""
        if not paths:
            return
        if getattr(self, "active_feature", "music") == "video" and hasattr(self, "video_page"):
            self.video_page.add_paths(paths)
        else:
            self.add_paths(paths)

    # ------------------------------------------------------------------ 初始化

    def _collect_font_families(self) -> set[str]:
        """枚举系统可用字体族集合。"""
        try:
            return set(tkfont.families(self.root))
        except Exception:
            return set()

    def _pick_font_family(self, families: set[str] | None = None) -> str:
        """从可用字体中挑选默认字体（优先微软雅黑等中文友好字体）。"""
        if families is None:
            families = self._collect_font_families()
        for name in FONT_FAMILY_PREFERENCES:
            if name in families:
                return name
        return "Segoe UI"

    def font_family_options(self) -> tuple[str, ...]:
        """返回设置页字体下拉框的候选字体列表。"""
        installed = self._collect_font_families() or self._system_families
        opts: list[str] = []
        for name in (self.family, self.default_family, *FONT_FAMILY_PREFERENCES):
            if name and name not in opts and (not installed or name in installed):
                opts.append(name)
        # 补入常见中文字体（按系统已安装筛选）
        extras = (
            "Microsoft JhengHei", "PingFang SC", "Noto Sans CJK SC",
            "Source Han Sans SC", "STHeiti", "KaiTi", "FangSong",
        )
        for name in extras:
            if name in installed and name not in opts:
                opts.append(name)
        return tuple(opts)

    @staticmethod
    def _work_area() -> tuple[int, int, int, int]:
        """返回主显示器扣除任务栏后的可用工作区尺寸。"""
        if os.name == "nt":
            try:
                import ctypes.wintypes as wt
                rect = wt.RECT()
                if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                    return rect.left, rect.top, rect.right, rect.bottom
            except Exception:
                pass
        return 0, 0, 0, 0

    def _set_window_geometry(self) -> None:
        """根据工作区设置主窗口初始尺寸与居中位置。"""
        px = self.px
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        left, top, right, bottom = self._work_area()
        work_w = max(px(760), (right - left) if right > left else screen_w)
        work_h = max(px(560), (bottom - top) if bottom > top else screen_h)
        # 预留标题栏空间，确保在 1080p + 125% 缩放下也不会被任务栏遮住。
        w = max(px(780), min(px(1160), work_w - px(28)))
        h = max(px(540), min(px(820), work_h - px(60)))
        min_w = min(px(940), w)
        min_h = min(px(600), h)
        x = left + max(0, (work_w - w) // 2)
        y = top + max(0, (work_h - h - px(34)) // 2)
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.root.minsize(min_w, min_h)

    def _apply_window_theme(self) -> None:
        """把当前主题应用到窗口标题栏与根窗口背景。"""
        if os.name != "nt":
            return
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            value = ctypes.c_int(1 if self._resolved_theme == "深色" else 0)
            for attr in (20, 19):
                try:
                    ctypes.windll.dwmapi.DwmSetWindowAttribute(
                        hwnd, attr, ctypes.byref(value), ctypes.sizeof(value),
                    )
                except Exception:
                    pass
            # Windows 10 上仅设置 DWM 属性不会立刻重绘非客户区，需要手动触发标题栏刷新
            try:
                active = 1 if user32.GetForegroundWindow() == hwnd else 0
                user32.SendMessageW(hwnd, 0x0086, 0, 0)  # WM_NCACTIVATE: 先切为非激活重绘
                if active:
                    user32.SendMessageW(hwnd, 0x0086, 1, 0)
                user32.RedrawWindow(hwnd, None, None, 0x0020 | 0x0100)  # NOERASE | UPDATENOW
            except Exception:
                pass
        except Exception:
            pass

    def _apply_icon(self) -> None:
        """加载并设置窗口/任务栏图标。"""
        try:
            ico = resource_dir() / "assets" / "icon.ico"
            if ico.exists() and os.name == "nt":
                self.root.iconbitmap(default=str(ico))
        except Exception:
            pass

    def _configure_styles(self) -> None:
        """配置 ttk 表格、滚动条等原生控件的主题样式。"""
        px = self.px
        font = self.font
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure(".", font=font(12), background=CARD, foreground=TEXT)

        # 列表
        style.configure(
            "File.Treeview",
            background=CARD, fieldbackground=CARD, foreground=TEXT_SOFT,
            font=font(12), rowheight=px(33), borderwidth=0, relief="flat",
        )
        style.layout("File.Treeview", [("File.Treeview.treearea", {"sticky": "nswe"})])
        style.map(
            "File.Treeview",
            background=[("selected", TREE_SELECT_BG)],
            foreground=[("selected", TEXT)],
        )
        style.configure(
            "File.Treeview.Heading",
            background=TREE_HEAD_BG, foreground=MUTED,
            font=font(11, "bold"), relief="flat", borderwidth=0,
            padding=(px(6), px(8)),
        )
        style.map("File.Treeview.Heading", background=[("active", TREE_HEAD_HOVER)])

        # 滚动条
        style.configure(
            "Vertical.TScrollbar",
            background=SCROLL_THUMB, troughcolor=CARD, bordercolor=CARD,
            lightcolor=SCROLL_THUMB, darkcolor=SCROLL_THUMB, arrowcolor=CARD,
            relief="flat", borderwidth=0, width=px(8), arrowsize=px(0),
        )
        style.map(
            "Vertical.TScrollbar",
            background=[("active", SCROLL_THUMB_ACTIVE), ("pressed", SCROLL_THUMB_PRESSED)],
        )

    # ------------------------------------------------------------------ 界面构建

    def _build_ui(self) -> None:
        """组装主界面：侧边栏、顶栏、音乐页与视频页。"""
        px = self.px
        font = self.font
        self.shell = tk.Frame(self.root, bg=BG)
        self.shell.pack(fill="both", expand=True)
        self._build_topbar()
        self._build_sidebar()

        # 主画布：参考 DeepSeek HARNESS 的纯白圆角面板，四周留出浅灰间隙
        self.main_area = tk.Frame(self.shell, bg=MAIN_BG)
        self.main_area.pack(side="left", fill="both", expand=True, padx=(0, px(8)), pady=(px(4), px(10)))
        self._build_footer()
        self.root.after_idle(self._sync_sidebar_footer_alignment)

        # 内容区：按功能显示对应页面
        self.body = tk.Frame(self.main_area, bg=MAIN_BG)
        self.body.pack(fill="both", expand=True, padx=px(24), pady=(px(10), px(2)))

        self._feature_title_labels: list[tk.Label] = []
        self._feature_subtitle_labels: list[tk.Label] = []

        self.music_page = tk.Frame(self.body, bg=MAIN_BG)
        self.music_page.pack(fill="both", expand=True)
        self.empty_view = tk.Frame(self.music_page, bg=MAIN_BG)
        empty_center = tk.Frame(self.empty_view, bg=MAIN_BG)
        empty_center.place(relx=0.5, rely=0.5, anchor="center")
        self.empty_title = tk.Label(
            empty_center, text="音乐转 MP3", bg=MAIN_BG, fg=TEXT, font=font(24, "bold"),
        )
        self.empty_title.pack()
        self.empty_subtitle = tk.Label(
            empty_center, text="本地解密国内音乐缓存，批量转换为 MP3",
            bg=MAIN_BG, fg=MUTED, font=font(11.5),
        )
        self.empty_subtitle.pack(pady=(px(8), 0))
        self.header_title = self.empty_title
        self.header_subtitle = self.empty_subtitle
        self._feature_title_labels.append(self.empty_title)
        self._feature_subtitle_labels.append(self.empty_subtitle)
        empty_btn_row = tk.Frame(empty_center, bg=MAIN_BG)
        empty_btn_row.pack(pady=(px(26), 0))
        self.empty_btn_dir = PillButton(
            empty_btn_row, text="选择文件夹", icon="folder", variant="primary", command=self.choose_folder,
            px=px, font_factory=font, font_size=14, font_weight="bold", height=48, pad_x=28, min_width=172,
        )
        self.empty_btn_dir.pack(side="left")
        self.empty_btn_files = PillButton(
            empty_btn_row, text="选择文件", icon="file", variant="outline", command=self.choose_files,
            px=px, font_factory=font, font_size=14, font_weight="normal", height=48, pad_x=28, min_width=164,
        )
        self.empty_btn_files.pack(side="left", padx=(px(14), 0))

        self.workspace_host = tk.Frame(self.music_page, bg=MAIN_BG)
        self.workspace = tk.Frame(self.workspace_host, bg=MAIN_BG)
        self.workspace.grid_columnconfigure(0, weight=1)
        self.workspace.grid_rowconfigure(2, weight=1)
        self.workspace_host.bind(
            "<Configure>",
            lambda e: self._layout_centered_workspace(e.widget, self.workspace),
            add="+",
        )
        self._build_workspace_heading(
            self.workspace, "音乐转 MP3", "本地解密国内音乐缓存，批量转换为 MP3",
        )
        self._build_source_card(self.workspace)
        self._build_list_card(self.workspace)
        self._build_action_card(self.workspace)
        self._show_empty_state(True)

        self.video_page = VideoPanel(self.body, self)
        self._apply_sidebar_visibility()
        self._apply_feature_ui()
        self._build_sidebar_resize_handle()
        self._build_main_corners()

    def _build_workspace_heading(self, parent: tk.Widget, title: str, subtitle: str) -> None:
        """创建工作区顶部的标题与副标题。"""
        px = self.px
        font = self.font
        head = tk.Frame(parent, bg=MAIN_BG)
        head.grid(row=0, column=0, sticky="ew", pady=(0, px(2)))
        title_lbl = tk.Label(head, text=title, bg=MAIN_BG, fg=TEXT, font=font(22, "bold"), anchor="w")
        title_lbl.pack(fill="x")
        sub_lbl = tk.Label(head, text=subtitle, bg=MAIN_BG, fg=MUTED, font=font(11), anchor="w")
        sub_lbl.pack(fill="x", pady=(px(3), 0))
        if hasattr(self, "_feature_title_labels"):
            self._feature_title_labels.append(title_lbl)
            self._feature_subtitle_labels.append(sub_lbl)

    def _build_main_corners(self) -> None:
        """给白色主面板四角叠加抗锯齿圆角，避免 Tk 原生多边形锯齿。"""
        px = self.px
        size = px(24)
        self._corner_canvases: list[tk.Canvas] = []
        for relx, rely, anchor, corner_name in (
            (0.0, 0.0, "nw", "nw"),
            (1.0, 0.0, "ne", "ne"),
            (0.0, 1.0, "sw", "sw"),
            (1.0, 1.0, "se", "se"),
        ):
            corner = tk.Canvas(self.main_area, width=size, height=size, bg=BG, highlightthickness=0, bd=0)
            corner.place(relx=relx, rely=rely, anchor=anchor)
            try:
                photo = _corner_photo(
                    corner, size, px(11), fill=MAIN_BG, bg=BG, corner=corner_name,
                )
                corner.create_image(0, 0, anchor="nw", image=photo)
                corner._photo = photo
            except Exception:
                pass
            try:
                corner.tk.call("raise", corner._w)
            except tk.TclError:
                pass
            self._corner_canvases.append(corner)

    def _layout_centered_workspace(self, host: tk.Widget, workspace: tk.Widget) -> None:
        """工作区最大宽度居中显示；拖动侧边栏时内容保持完整可见、不挤压变形。"""
        try:
            hw = host.winfo_width()
            hh = host.winfo_height()
            if hw <= 1:
                return
            w = min(self.px(WORKSPACE_MAX_WIDTH), hw)
            x = max(0, (hw - w) // 2)
            workspace.place(x=x, y=0, width=max(1, w), height=max(1, hh))
        except tk.TclError:
            pass

    def _show_empty_state(self, empty: bool) -> None:
        """根据列表是否为空切换空状态提示的显示。"""
        self._empty_state = empty
        if empty:
            self.workspace_host.pack_forget()
            if not self.empty_view.winfo_manager():
                self.empty_view.pack(fill="both", expand=True)
        else:
            self.empty_view.pack_forget()
            if not self.workspace_host.winfo_manager():
                self.workspace_host.pack(fill="both", expand=True)
            self._layout_centered_workspace(self.workspace_host, self.workspace)

    def _build_sidebar(self) -> None:
        """构建可拖拽调宽的侧边栏导航与底部状态区。"""
        px = self.px
        font = self.font
        self.sidebar = tk.Frame(self.shell, bg=SIDEBAR_BG, width=px(self._sidebar_width))
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)
        side = tk.Frame(self.sidebar, bg=SIDEBAR_BG)
        side.pack(side="left", fill="both", expand=True)
        self.sidebar_body = side

        # 品牌区：应用图标 + 字标（不显示“本地版”等字样）
        brand = tk.Frame(side, bg=SIDEBAR_BG)
        self.brand_frame = brand
        brand.pack(anchor="w", padx=px(18), pady=(px(12), px(8)))
        if self.logo_img is not None:
            tk.Label(brand, image=self.logo_img, bg=SIDEBAR_BG, bd=0).pack(side="left")
        tk.Label(brand, text=APP_NAME, bg=SIDEBAR_BG, fg=TEXT, font=font(18, "bold")).pack(
            side="left", padx=(px(10), 0),
        )

        # 主操作按钮（对应参考图的“新会话”按钮：居中图标文字 + 右侧快捷键）
        self.sidebar_action_btn = SidebarButton(
            side, text=("选择视频" if self.active_feature == "video" else "选择文件"),
            icon="plus", command=self._sidebar_action,
            px=px, font_factory=font, height=40, radius=11, style="action", shortcut="Ctrl+O",
        )
        self.sidebar_action_btn.pack(fill="x", padx=px(16), pady=(0, px(8)))

        # 功能导航：左侧图标 + 标题单行；仅当前选中项显示柔和底色
        self.nav_music = SidebarButton(
            side, text="音乐转 MP3", icon="note", command=lambda: self.switch_feature("music"),
            px=px, font_factory=font, height=44, radius=10,
        )
        self.nav_music.pack(fill="x", padx=px(12), pady=(0, px(2)))
        self.nav_video = SidebarButton(
            side, text="视频转音频", icon="video", command=lambda: self.switch_feature("video"),
            px=px, font_factory=font, height=44, radius=10,
        )
        self.nav_video.pack(fill="x", padx=px(12), pady=(0, px(2)))

        # 底部：设置 + 使用说明（直接按底部左右锚点放置，拖动侧边栏时无需重排）
        self.btn_settings_sidebar = PillButton(
            side, text="", icon="gear", icon_size=18, variant="ghost",
            command=lambda: self.open_settings("general"),
            px=px, font_factory=font, font_size=11, font_weight="normal", height=30, pad_x=7,
        )
        self.btn_settings_sidebar.place(x=px(16), rely=1.0, y=-px(14), anchor="sw")

        self.btn_help_sidebar = PillButton(
            side, text="帮助", variant="ghost",
            command=lambda: self._show_help_menu(self.btn_help_sidebar, "above_right"),
            px=px, font_factory=font, font_size=11, font_weight="normal", height=28, pad_x=10,
        )
        self.btn_help_sidebar.place(relx=1.0, x=-px(14), rely=1.0, y=-px(15), anchor="se")

    def _build_sidebar_resize_handle(self) -> None:
        """侧边栏右边界内侧的透明拖动热区，避免遮挡主面板圆角。"""
        px = self.px
        try:
            self.sidebar_drag_handle = tk.Canvas(
                self.sidebar, width=px(8), bg=BG, highlightthickness=0, bd=0,
                cursor="size_we", takefocus=0,
            )
        except tk.TclError:
            self.sidebar_drag_handle = tk.Canvas(
                self.sidebar, width=px(8), bg=BG, highlightthickness=0, bd=0,
                cursor="sb_h_double_arrow", takefocus=0,
            )
        self._position_sidebar_handle()
        self.sidebar_drag_handle.bind("<Enter>", self._on_sidebar_handle_enter)
        self.sidebar_drag_handle.bind("<Leave>", self._on_sidebar_handle_leave)
        self.sidebar_drag_handle.bind("<Button-1>", self._on_sidebar_drag_start)
        self.sidebar_drag_handle.bind("<B1-Motion>", self._on_sidebar_drag_motion)
        self.sidebar_drag_handle.bind("<ButtonRelease-1>", self._on_sidebar_drag_end)
        try:
            self.sidebar_drag_handle.tk.call("raise", self.sidebar_drag_handle._w)
        except tk.TclError:
            pass

    def _position_sidebar_handle(self) -> None:
        """把侧边栏拖拽手柄放到右边缘。"""
        handle = getattr(self, "sidebar_drag_handle", None)
        if handle is None:
            return
        try:
            if not self._sidebar_visible:
                handle.place_forget()
                return
            width = max(4, self.px(8))
            handle.place(relx=1.0, x=-width, y=0, relheight=1.0, width=width)
        except tk.TclError:
            pass

    def _sidebar_main_min_width(self) -> float:
        """计算主内容区允许的最小宽度。"""
        return 560.0

    def _clamp_sidebar_width(self, logical: float) -> int:
        """把侧边栏宽度限制在允许范围内。"""
        try:
            container_logical = self.root.winfo_width() / max(0.1, self.scale)
        except Exception:
            container_logical = 1000.0
        max_allowed = min(float(SIDEBAR_MAX_WIDTH), container_logical - self._sidebar_main_min_width())
        max_allowed = max(float(SIDEBAR_MIN_WIDTH), max_allowed)
        return int(round(max(float(SIDEBAR_MIN_WIDTH), min(max_allowed, float(logical)))))

    def _draw_sidebar_handle_line(self, color: str = "", width: int = 1) -> None:
        """绘制侧边栏拖拽手柄的指示线。"""
        handle = getattr(self, "sidebar_drag_handle", None)
        if handle is None:
            return
        try:
            handle.delete("dragline")
            if color:
                hx = max(1, self.px(4))
                handle.create_line(hx, 0, hx, max(400, handle.winfo_height() + 400),
                                   fill=color, width=max(1, self.px(width)), tags=("dragline",))
        except tk.TclError:
            pass

    def _on_sidebar_handle_enter(self, _e=None) -> None:
        """鼠标移入拖拽手柄时高亮。"""
        self._sidebar_handle_hover = True
        self._draw_sidebar_handle_line("", 1)

    def _on_sidebar_handle_leave(self, _e=None) -> None:
        """鼠标移出拖拽手柄时恢复。"""
        self._sidebar_handle_hover = False
        self._draw_sidebar_handle_line("", 1)

    def _destroy_sidebar_snapshot(self) -> None:
        """结束拖动时销毁临时位图快照并恢复真实控件。"""
        data = getattr(self, "_sidebar_drag_overlay", None)
        self._sidebar_drag_overlay = None
        canvas = getattr(self, "_sidebar_snapshot_canvas", None)
        if canvas is None and isinstance(data, dict):
            canvas = data.get("canvas")
        self._sidebar_snapshot_canvas = None
        self._sidebar_snapshot_item = None
        self._sidebar_snapshot_photo = None
        if canvas is not None:
            try:
                canvas.destroy()
            except tk.TclError:
                pass
        if isinstance(data, dict):
            data.clear()

    def _begin_sidebar_drag_freeze(self) -> None:
        """拖动期间用单个覆盖画布实时重绘侧边栏边界与主内容位图快照，
        不触发任何真实控件重排，松手后再一次性回到真实界面。"""
        if getattr(self, "_sidebar_drag_overlay", None) is not None:
            return
        px = self.px
        try:
            self.root.update_idletasks()
            shell = self.shell
            shell_rx, shell_ry = shell.winfo_rootx(), shell.winfo_rooty()
            shell_w, shell_h = shell.winfo_width(), shell.winfo_height()
            top_h = self.topbar.winfo_height()
            overlay_h = shell_h - top_h
            if shell_w <= 10 or overlay_h <= 10:
                return

            side = self.sidebar
            side_rx, side_ry = side.winfo_rootx(), side.winfo_rooty()
            side_w, side_h = side.winfo_width(), side.winfo_height()
            main = self.main_area
            main_rx, main_ry = main.winfo_rootx(), main.winfo_rooty()
            main_w, main_h = main.winfo_width(), main.winfo_height()
            content_ry = shell_ry + top_h
            cap_all = _capture_screen_rgb(shell_rx, content_ry, shell_w, overlay_h)
            if cap_all is None:
                return
            all_w, all_h, all_rgb = cap_all
            side_off_x, side_off_y = side_rx - shell_rx, side_ry - content_ry
            main_off_x, main_off_y = main_rx - shell_rx, main_ry - content_ry

            def crop_all(x, y, w, h):
                x = max(0, min(all_w, int(x)))
                y = max(0, min(all_h, int(y)))
                w = max(0, min(all_w - x, int(w)))
                h = max(0, min(all_h - y, int(h)))
                if w <= 0 or h <= 0:
                    return None
                return (x, y, w, h)

            def crop_side(x, y, w, h):
                return crop_all(side_off_x + x, side_off_y + y, w, h)

            def crop_main(x, y, w, h):
                return crop_all(main_off_x + x, main_off_y + y, w, h)

            def side_rect(widget):
                return (
                    widget.winfo_rootx() - side_rx, widget.winfo_rooty() - side_ry,
                    widget.winfo_width(), widget.winfo_height(),
                )

            def main_rect(widget):
                return (
                    widget.winfo_rootx() - main_rx, widget.winfo_rooty() - main_ry,
                    widget.winfo_width(), widget.winfo_height(),
                )

            photos: list[tk.PhotoImage] = []
            specs: list[tuple[int, int, int, int]] = []

            def keep(spec):
                if spec is not None:
                    specs.append(spec)
                return spec

            brand = getattr(self, "brand_frame", None)
            action = getattr(self, "sidebar_action_btn", None)
            nav_music = getattr(self, "nav_music", None)
            nav_video = getattr(self, "nav_video", None)
            btn_set = getattr(self, "btn_settings_sidebar", None)
            btn_help = getattr(self, "btn_help_sidebar", None)
            if brand is None or action is None or nav_music is None or nav_video is None:
                return

            bx, by, bw, bh = side_rect(brand)
            brand_photo = keep(crop_side(bx, by, bw, bh))
            sx, sy, sw, sh = side_rect(btn_set)
            settings_photo = keep(crop_side(sx, sy, sw, sh))
            hx, hy, hw, hh = side_rect(btn_help)
            help_photo = keep(crop_side(hx, hy, hw, hh))

            # 主操作按钮：左侧图标文字固定，右侧快捷键固定在右端，中间纯色+上下描边随宽度拉伸
            ax, ay, aw, ah = side_rect(action)
            rx_margin = px(14)
            right_w = int(round(action._shortcut_font_obj.measure(action._shortcut) + rx_margin + px(8)))
            label_w = action._font_normal_obj.measure(action._text)
            content_end = px(14) + action._icon_size + action._icon_gap + label_w + px(8)
            act_l = int(max(px(40), min(content_end, aw - right_w - px(4))))
            act_r = int(min(right_w, max(px(20), aw - act_l - px(2))))
            action_left_img = keep(crop_side(ax, ay, act_l, ah))
            action_right_img = keep(crop_side(ax + aw - act_r, ay, act_r, ah))

            # 导航按钮：图标文字直接矢量绘制，选中项背景随宽度实时拉伸
            nav_entries = []
            active_feature = getattr(self, "active_feature", "music")
            for nav, key, is_active in (
                (nav_music, "music", active_feature != "video"),
                (nav_video, "video", active_feature == "video"),
            ):
                nx, ny, nw, nh = side_rect(nav)
                nav_entries.append({
                    "active": is_active, "x": nx, "y": ny, "h": nh,
                    "icon": nav._icon, "text": nav._text,
                    "icon_size": nav._icon_size, "icon_gap": nav._icon_gap,
                    "font": nav._font_active if is_active else nav._font_normal,
                    "icon_color": TEXT if is_active else MUTED_ICON,
                    "text_color": TEXT if is_active else TEXT_SOFT,
                })

            # 主内容区：正文位图 + 页脚左右文字（实时绘制，保证随分栏宽度靠边对齐）
            body = self.body
            body_base_left = int(round(body.winfo_rootx() - shell_rx))
            body_top = int(round(body.winfo_rooty() - (shell_ry + top_h)))
            body_w, body_h = body.winfo_width(), body.winfo_height()
            body_rx, body_ry, _, _ = main_rect(body)
            body_photo = keep(crop_main(body_rx, body_ry, body_w, body_h))

            fl = getattr(self, "ffmpeg_link", None)
            fr = getattr(self, "footer_right_label", None)
            fl_y = fr_y = 0
            fl_text = fr_text = ""
            if fl is not None and fr is not None:
                fl_y = fl.winfo_rooty() - main_ry + fl.winfo_height() / 2.0
                fr_y = fr.winfo_rooty() - main_ry + fr.winfo_height() / 2.0
                fl_text = str(fl.cget("text"))
                fr_text = str(fr.cget("text"))

            if body_photo is None:
                return
            pics, atlas_photos = _build_atlas_photos(specs, all_w, all_h, all_rgb, shell)
            photos.extend(atlas_photos)
            if body_photo not in pics:
                return

            main_rel_x = int(round(main_rx - shell_rx))
            main_rel_y = int(round(main_ry - (shell_ry + top_h)))
            panel_pad_right = int(px(8))
            panel_pad_bottom = int(px(10))
            body_pad_x = int(px(24))
            body_pad_top = int(px(10))
            body_pad_bottom = int(px(2))
            main_right = shell_w - panel_pad_right
            main_bottom = overlay_h - panel_pad_bottom
            start_sb_px = float(px(self._sidebar_width))
            delta0 = int(round(main_rel_x - start_sb_px))

            canvas = tk.Canvas(shell, bg=BG, highlightthickness=0, bd=0)
            canvas.place(x=0, y=top_h, width=shell_w, height=overlay_h)
            self._sidebar_snapshot_canvas = canvas

            # ---- 主面板（先绘制，随后被侧边栏背景在左侧覆盖）----
            panel_rect = canvas.create_rectangle(
                start_sb_px, main_rel_y, main_right, main_bottom, fill=MAIN_BG, outline="",
            )
            body_img_item = canvas.create_image(
                body_base_left, body_top, anchor="nw", image=pics[body_photo],
            )
            left_mask = canvas.create_rectangle(
                start_sb_px + body_pad_x, main_rel_y, start_sb_px + body_pad_x + 1, main_bottom, fill=MAIN_BG, outline="",
            )
            right_mask = canvas.create_rectangle(
                main_right - body_pad_x, main_rel_y, main_right, main_bottom, fill=MAIN_BG, outline="",
            )
            top_mask = canvas.create_rectangle(
                main_rel_x, main_rel_y, main_right, main_rel_y + body_pad_top, fill=MAIN_BG, outline="",
            )
            bottom_mask = canvas.create_rectangle(
                main_rel_x, main_bottom - body_pad_bottom, main_right, main_bottom, fill=MAIN_BG, outline="",
            )
            bg_right_item = canvas.create_rectangle(
                main_right, 0, shell_w, overlay_h, fill=BG, outline="",
            )
            bg_bottom_item = canvas.create_rectangle(
                main_rel_x, main_bottom, shell_w, overlay_h, fill=BG, outline="",
            )

            c_size = int(px(24))
            c_radius = px(11)
            corner_specs = []
            try:
                for corner_name, relx, rely in (
                    ("nw", 0, 0), ("ne", 1, 0), ("sw", 0, 1), ("se", 1, 1),
                ):
                    photo = _corner_photo(
                        canvas, c_size, c_radius, fill=MAIN_BG, bg=BG, corner=corner_name,
                    )
                    item = canvas.create_image(0, 0, anchor="nw", image=photo)
                    corner_specs.append((item, relx, rely, photo))
            except Exception:
                corner_specs = []

            footer_left_item = canvas.create_text(
                0, main_rel_y + fl_y, anchor="w", text=fl_text, fill=MUTED, font=self.font(10.5),
            )
            footer_right_item = canvas.create_text(
                0, main_rel_y + fr_y, anchor="e", text=fr_text, fill=SUBTLE, font=self.font(10.5),
            )

            # ---- 侧边栏背景与内容 ----
            side_bg_item = canvas.create_rectangle(0, 0, start_sb_px, overlay_h, fill=SIDEBAR_BG, outline="")
            # 侧边栏背景会覆盖左侧圆角贴片，需把四角重新提到最上层，保证拖动中四角与静止状态一致
            for item, _relx, _rely, _photo in corner_specs:
                canvas.tag_raise(item)
            brand_item = canvas.create_image(bx, by, anchor="nw", image=pics.get(brand_photo))
            settings_item = canvas.create_image(sx, sy, anchor="nw", image=pics.get(settings_photo))
            help_item = canvas.create_image(0, hy, anchor="nw", image=pics.get(help_photo))

            action_center = canvas.create_rectangle(
                0, ay, 0, ay + ah, fill=ACTION_BG, outline="",
            )
            action_line_top = canvas.create_line(0, ay + 0.5, 0, ay + 0.5, fill=ACTION_BORDER, width=1)
            action_line_bottom = canvas.create_line(0, ay + ah - 0.5, 0, ay + ah - 0.5, fill=ACTION_BORDER, width=1)
            action_left_item = canvas.create_image(ax, ay, anchor="nw", image=pics.get(action_left_img))
            action_right_item = canvas.create_image(0, ay, anchor="nw", image=pics.get(action_right_img))

            nav_items = []
            nav_radius = px(10)
            nav_cap = int(math.ceil(nav_radius))
            for entry in nav_entries:
                nx, ny, nh = entry["x"], entry["y"], entry["h"]
                if entry["active"]:
                    center = canvas.create_rectangle(0, 0, 0, 0, fill=HOVER_BG, outline="")
                    left_mid = canvas.create_rectangle(0, 0, 0, 0, fill=HOVER_BG, outline="")
                    right_mid = canvas.create_rectangle(0, 0, 0, 0, fill=HOVER_BG, outline="")
                    nav_corners = []
                    for cname, relx, rely in (("nw", 0, 0), ("ne", 1, 0), ("sw", 0, 1), ("se", 1, 1)):
                        cphoto = _corner_photo(
                            canvas, nav_cap, nav_radius, fill=HOVER_BG, bg=SIDEBAR_BG, corner=cname,
                        )
                        photos.append(cphoto)
                        citem = canvas.create_image(0, 0, anchor="nw", image=cphoto)
                        nav_corners.append((citem, relx, rely))
                    nav_items.append({
                        "active": True, "entry": entry, "center": center,
                        "left_mid": left_mid, "right_mid": right_mid,
                        "corners": nav_corners, "cap": nav_cap,
                    })
                nav_icon_size = entry["icon_size"]
                icon_x = nx + px(18)
                icon_y = ny + (nh - nav_icon_size) / 2.0
                draw_icon(
                    canvas, entry["icon"], icon_x, icon_y, nav_icon_size, entry["icon_color"],
                    max(1.5, px(1.6)),
                )
                text_x = icon_x + nav_icon_size + entry["icon_gap"]
                canvas.create_text(
                    text_x, ny + nh / 2.0,
                    text=entry["text"], anchor="w", fill=entry["text_color"], font=entry["font"],
                )

            try:
                self.sidebar_drag_handle.tk.call("raise", self.sidebar_drag_handle._w)
            except Exception:
                pass

            data = {
                "canvas": canvas,
                "shell_w": shell_w,
                "shell_h": overlay_h,
                "top_h": top_h,
                "main_right": main_right,
                "main_bottom": main_bottom,
                "main_rel_y": main_rel_y,
                "body_pad_x": px(24),
                "body_pad_top": px(10),
                "body_pad_bottom": px(2),
                "body_base_left": body_base_left,
                "body_top": body_top,
                "start_sb_px": start_sb_px,
                "panel": panel_rect,
                "body_img": body_img_item,
                "left_mask": left_mask,
                "right_mask": right_mask,
                "top_mask": top_mask,
                "bottom_mask": bottom_mask,
                "bg_right": bg_right_item,
                "bg_bottom": bg_bottom_item,
                "side_bg": side_bg_item,
                "corners": corner_specs,
                "footer_left": (footer_left_item, fl_y),
                "footer_right": (footer_right_item, fr_y),
                "footer_pad_x": px(26),
                "brand_item": brand_item,
                "settings_item": settings_item,
                "help_item": help_item,
                "help_w": hw,
                "help_y": hy,
                "action": {
                    "x": ax, "y": ay, "h": ah, "left_w": act_l, "right_w": act_r,
                    "center": action_center, "line_top": action_line_top, "line_bottom": action_line_bottom,
                    "left_img": action_left_item, "right_img": action_right_item,
                },
                "navs": nav_items,
                "photos": photos,
                "main_start_x": main_rel_x,
            }
            self._sidebar_drag_overlay = data
            self._render_sidebar_drag_frame(self._sidebar_width)
        except Exception:
            self._destroy_sidebar_snapshot()

    def _render_sidebar_drag_frame(self, logical: float) -> None:
        """拖动过程中按新宽度重绘位图快照与手柄位置。"""
        data = getattr(self, "_sidebar_drag_overlay", None)
        if not data:
            return
        canvas = data.get("canvas")
        if canvas is None:
            return
        px = self.px
        try:
            sb_w = float(px(logical))
            delta = sb_w - data["start_sb_px"]
            shell_w = data["shell_w"]
            overlay_h = data["shell_h"]
            main_right = data["main_right"]
            main_bottom = data["main_bottom"]
            mt = data["main_rel_y"]
            pad_x = data["body_pad_x"]
            pad_top = data["body_pad_top"]
            pad_bottom = data["body_pad_bottom"]

            # 主面板与居中正文快照
            canvas.coords(data["panel"], sb_w, mt, main_right, main_bottom)
            canvas.coords(data["body_img"], data["body_base_left"] + delta / 2.0, data["body_top"])
            canvas.coords(data["left_mask"], sb_w, mt, sb_w + pad_x, main_bottom)
            canvas.coords(data["right_mask"], main_right - pad_x, mt, main_right, main_bottom)
            canvas.coords(data["top_mask"], sb_w, mt, main_right, mt + pad_top)
            canvas.coords(data["bottom_mask"], sb_w, main_bottom - pad_bottom, main_right, main_bottom)
            canvas.coords(data["bg_bottom"], sb_w, main_bottom, shell_w, overlay_h)

            size = int(px(24))
            for item, relx, rely, _photo in data["corners"]:
                cx = sb_w if relx == 0 else main_right - size
                cy = mt if rely == 0 else main_bottom - size
                canvas.coords(item, cx, cy)

            left_item, fl_y = data["footer_left"]
            if left_item is not None:
                canvas.coords(left_item, sb_w + data["footer_pad_x"], mt + fl_y)
            right_item, fr_y = data["footer_right"]
            if right_item is not None:
                canvas.coords(right_item, main_right - data["footer_pad_x"], mt + fr_y)

            # 侧边栏背景与底部按钮
            canvas.coords(data["side_bg"], 0, 0, sb_w, overlay_h)
            canvas.coords(data["help_item"], sb_w - px(14) - data["help_w"], data["help_y"])

            # 主操作按钮拉伸
            act = data["action"]
            act_x = act["x"]
            act_w = sb_w - 2 * act_x
            aw_left = act_x + act["left_w"]
            aw_right = act_x + act_w - act["right_w"]
            if aw_right < aw_left:
                mid = (aw_left + aw_right) / 2.0
                aw_left = aw_right = mid
            y0 = act["y"]
            y1 = y0 + act["h"]
            canvas.coords(act["center"], aw_left, y0 + 1, aw_right, y1 - 1)
            canvas.coords(act["line_top"], aw_left, y0 + 0.5, aw_right, y0 + 0.5)
            canvas.coords(act["line_bottom"], aw_left, y1 - 0.5, aw_right, y1 - 0.5)
            canvas.coords(act["left_img"], act_x, y0)
            canvas.coords(act["right_img"], act_x + act_w - act["right_w"], y0)

            # 选中导航项背景随宽度实时拉伸（圆角由缓存的抗锯齿角贴片保持清晰）
            for nav in data["navs"]:
                if not nav.get("active"):
                    continue
                entry = nav["entry"]
                nx = entry["x"]
                ny = entry["y"]
                nh = entry["h"]
                nw = sb_w - 2 * nx
                cap = nav["cap"]
                x1 = nx + nw - cap
                canvas.coords(nav["center"], nx + cap, ny, max(nx + cap, x1), ny + nh)
                canvas.coords(nav["left_mid"], nx, ny + cap, nx + cap, ny + nh - cap)
                canvas.coords(nav["right_mid"], x1, ny + cap, nx + nw, ny + nh - cap)
                for citem, relx, rely in nav["corners"]:
                    cx = nx if relx == 0 else x1
                    cy = ny if rely == 0 else ny + nh - cap
                    canvas.coords(citem, cx, cy)
        except tk.TclError:
            pass

    def _end_sidebar_drag_freeze(self) -> None:
        """结束拖动：恢复真实界面并应用最终宽度。"""
        data = getattr(self, "_sidebar_drag_overlay", None)
        canvas = data.get("canvas") if isinstance(data, dict) else None
        try:
            if data is not None:
                self.sidebar.configure(width=self.px(self._sidebar_width))
                self._position_sidebar_handle()
                try:
                    self.root.update_idletasks()
                except Exception:
                    pass
        finally:
            self._destroy_sidebar_snapshot()

    def _apply_sidebar_drag_width(self) -> None:
        """提交侧边栏新宽度，重新布局并保存设置。"""
        self._sidebar_drag_after = None
        if not getattr(self, "_sidebar_dragging", False):
            self._sidebar_pending_x = None
            return
        x_root = self._sidebar_pending_x
        self._sidebar_pending_x = None
        if x_root is None:
            return
        logical = (x_root - self.sidebar.winfo_rootx()) / max(0.1, self.scale)
        logical = self._clamp_sidebar_width(logical)
        changed = logical != self._sidebar_width
        if changed:
            self._sidebar_width = logical
        if getattr(self, "_sidebar_drag_overlay", None) is not None:
            if changed:
                self._render_sidebar_drag_frame(logical)
        elif changed:
            self.sidebar.configure(width=self.px(logical))
        self._position_sidebar_handle()

    def _cancel_sidebar_drag_after(self) -> None:
        """取消尚未执行的拖动重绘定时器。"""
        after_id = getattr(self, "_sidebar_drag_after", None)
        if after_id is not None:
            try:
                self.root.after_cancel(after_id)
            except Exception:
                pass
        self._sidebar_drag_after = None

    def _on_sidebar_drag_start(self, event) -> str:
        """鼠标按下手柄，开始记录拖动起点并进入快照模式。"""
        if not self._sidebar_visible:
            return "break"
        self._sidebar_dragging = True
        self._sidebar_pending_x = None
        self._cancel_sidebar_drag_after()
        self._draw_sidebar_handle_line("", 1)
        self._begin_sidebar_drag_freeze()
        return "break"

    def _on_sidebar_drag_motion(self, event) -> str:
        """鼠标移动时计算目标宽度并请求重绘拖动帧。"""
        if not getattr(self, "_sidebar_dragging", False):
            return "break"
        self._sidebar_pending_x = event.x_root
        if getattr(self, "_sidebar_drag_after", None) is None:
            # 限制为约 60Hz 合并鼠标事件，避免高频事件堆积造成拖动掉帧
            self._sidebar_drag_after = self.root.after(15, self._apply_sidebar_drag_width)
        return "break"

    def _on_sidebar_drag_end(self, event=None) -> str:
        """松开鼠标，结束拖动并应用最终宽度。"""
        if not getattr(self, "_sidebar_dragging", False):
            return "break"
        if getattr(self, "_sidebar_pending_x", None) is not None:
            self._cancel_sidebar_drag_after()
            self._apply_sidebar_drag_width()
        else:
            self._cancel_sidebar_drag_after()
        self._sidebar_dragging = False
        self._end_sidebar_drag_freeze()
        self._position_sidebar_handle()
        try:
            self.root.update_idletasks()
        except Exception:
            pass
        self._sidebar_handle_hover = False
        self._draw_sidebar_handle_line("", 1)
        self._save_settings()
        return "break"

    def _sidebar_action(self) -> None:
        """侧边栏底部动作按钮的统一回调。"""
        if self._running or (hasattr(self, "video_page") and self.video_page.running):
            return
        self._shortcut_page().choose_files()

    def toggle_sidebar(self) -> None:
        """切换侧边栏显示/隐藏。"""
        if self._sidebar_visible:
            self.hide_sidebar()
        else:
            self.show_sidebar()

    def _apply_sidebar_visibility(self) -> None:
        """按当前状态显示或隐藏侧边栏并更新布局。"""
        px = self.px
        if self._sidebar_visible:
            if not self.sidebar.winfo_manager():
                self.sidebar.pack(side="left", fill="y", before=self.main_area)
            self.main_area.pack_configure(padx=(0, px(8)))
        else:
            self.sidebar.pack_forget()
            self.main_area.pack_configure(padx=(px(8), px(8)))
        self._position_sidebar_handle()

    def hide_sidebar(self) -> None:
        """隐藏侧边栏。"""
        if not self._sidebar_visible:
            return
        self._sidebar_visible = False
        self._apply_sidebar_visibility()
        self._save_settings()

    def show_sidebar(self) -> None:
        """显示侧边栏。"""
        if self._sidebar_visible:
            return
        self._sidebar_visible = True
        self._apply_sidebar_visibility()
        self._save_settings()

    def switch_feature(self, feature: str) -> None:
        """在“音乐转 MP3”和“视频转音频”两个功能页之间切换。"""
        if feature not in ("music", "video") or feature == self.active_feature:
            return
        video_running = hasattr(self, "video_page") and self.video_page.running
        if self._running or video_running:
            if hasattr(self, "video_page"):
                self.video_page.toast("转换进行中，完成或取消后再切换功能。", WARN)
            return
        self.active_feature = feature
        self._apply_feature_ui()
        self._save_settings()

    def _apply_feature_ui(self) -> None:
        """根据当前功能页更新导航选中态与可见工作区。"""
        is_video = self.active_feature == "video"
        if hasattr(self, "nav_music"):
            self.nav_music.set_active(not is_video)
            self.nav_video.set_active(is_video)
        if hasattr(self, "sidebar_action_btn"):
            self.sidebar_action_btn.configure(text="选择视频" if is_video else "选择文件")
        if hasattr(self, "music_page"):
            if is_video:
                self.music_page.pack_forget()
                self.video_page.pack(fill="both", expand=True)
            else:
                self.video_page.pack_forget()
                if not self.music_page.winfo_manager():
                    self.music_page.pack(fill="both", expand=True)
        title_text = "视频转音频" if is_video else "音乐转 MP3"
        subtitle_text = (
            "提取视频中的音轨，保存为 MP3 / M4A / WAV / FLAC" if is_video
            else "本地解密国内音乐缓存，批量转换为 MP3"
        )
        for lbl in getattr(self, "_feature_title_labels", []):
            try:
                lbl.configure(text=title_text)
            except tk.TclError:
                pass
        for lbl in getattr(self, "_feature_subtitle_labels", []):
            try:
                lbl.configure(text=subtitle_text)
            except tk.TclError:
                pass
        self._refresh_tool_status()

    def _build_topbar(self) -> None:
        """窗口顶部控制条：侧边栏开关与设置菜单、帮助集中在左侧。"""
        px = self.px
        font = self.font
        self.topbar = tk.Frame(self.shell, bg=BG, height=px(44))
        self.topbar.pack(side="top", fill="x")
        self.topbar.pack_propagate(False)
        inner = tk.Frame(self.topbar, bg=BG)
        inner.pack(fill="both", expand=True, padx=px(12))
        self.btn_sidebar_toggle = PillButton(
            inner, text="", icon="panel", variant="ghost", command=self.toggle_sidebar,
            px=px, font_factory=font, font_size=11, font_weight="normal", height=34, pad_x=11,
        )
        self.btn_sidebar_toggle.pack(side="left", pady=px(4))
        self.btn_show_sidebar = self.btn_sidebar_toggle

        self.btn_settings = PillButton(
            inner, text="设置", variant="ghost",
            command=lambda: self.open_settings("general"),
            px=px, font_factory=font, font_size=12, font_weight="normal", height=34, pad_x=14,
        )
        self.btn_settings.pack(side="left", padx=(px(2), 0), pady=px(4))

        self.btn_help_topbar = PillButton(
            inner, text="帮助", variant="ghost",
            command=lambda: self._show_help_menu(self.btn_help_topbar, "below"),
            px=px, font_factory=font, font_size=12, font_weight="normal", height=34, pad_x=14,
        )
        self.btn_help_topbar.pack(side="left", padx=(px(2), 0), pady=px(4))

    def _make_card(self, parent: tk.Widget) -> RoundedCard:
        """在指定父容器中创建一个统一风格的圆角卡片。"""
        px = self.px
        return RoundedCard(parent, inset=px(11), radius=px(14), fill=CARD, outline=BORDER)

    def _build_source_card(self, parent: tk.Widget) -> None:
        """构建“添加来源/输出目录”卡片。"""
        px = self.px
        font = self.font
        card = self._make_card(parent)
        self.source_card = card
        card.grid(row=1, column=0, sticky="ew", pady=(px(8), px(12)))
        inner = tk.Frame(card.body, bg=CARD)
        inner.pack(fill="x", padx=px(8), pady=px(3))

        head = tk.Frame(inner, bg=CARD)
        head.pack(fill="x")
        tk.Label(head, text="添加音乐", bg=CARD, fg=TEXT, font=font(14, "bold")).pack(side="left")
        self.count_label = tk.Label(head, text="尚未添加文件", bg=CARD, fg=MUTED, font=font(11))
        self.count_label.pack(side="right")

        btn_row = tk.Frame(inner, bg=CARD)
        btn_row.pack(fill="x", pady=(px(11), 0))
        self.btn_add_dir = PillButton(
            btn_row, text="选择文件夹", icon="folder", variant="soft", command=self.choose_folder,
            px=px, font_factory=font, font_size=12, height=36,
        )
        self.btn_add_dir.pack(side="left")
        self.btn_add_files = PillButton(
            btn_row, text="选择文件", icon="file", variant="outline", command=self.choose_files,
            px=px, font_factory=font, font_size=12, font_weight="normal", height=36,
        )
        self.btn_add_files.pack(side="left", padx=(px(8), 0))
        self.btn_clear = PillButton(
            btn_row, text="清空列表", variant="outline", command=self.clear_all,
            px=px, font_factory=font, font_size=11.5, font_weight="normal", height=36, pad_x=13,
        )
        self.btn_clear.pack(side="left", padx=(px(8), 0))
        tk.Label(
            btn_row, text="支持 NCM / QMC / MFLAC / MGG / KGM / VPR / KWM / XM 等",
            bg=CARD, fg=SUBTLE, font=font(10.5),
        ).pack(side="right")
        card.sync_height()

    def _build_list_card(self, parent: tk.Widget) -> None:
        """构建文件列表卡片（表格、计数与空状态）。"""
        px = self.px
        font = self.font
        card = self._make_card(parent)
        self.list_card = card
        card.grid(row=2, column=0, sticky="nsew")
        inner = tk.Frame(card.body, bg=CARD)
        inner.pack(fill="both", expand=True, padx=px(8), pady=px(3))

        head = tk.Frame(inner, bg=CARD)
        head.pack(fill="x", padx=px(4))
        tk.Label(head, text="待转换列表", bg=CARD, fg=TEXT, font=font(14, "bold")).pack(side="left")
        self.summary_label = tk.Label(head, text="暂无任务", bg=CARD, fg=MUTED, font=font(11))
        self.summary_label.pack(side="right")

        # 底部详情先占位，保证永远可见
        detail_row = tk.Frame(inner, bg=CARD)
        detail_row.pack(side="bottom", fill="x", pady=(px(6), 0), padx=px(4))
        self.detail_label = tk.Label(
            detail_row,
            text="提示：双击列表中的文件可打开所在位置；右键可移除文件；按 Delete 也可移除所选。",
            bg=CARD, fg=MUTED, font=font(10.5), anchor="w", justify="left",
        )
        self.detail_label.pack(fill="x")
        self.detail_label.bind(
            "<Configure>",
            lambda e: self.detail_label.configure(wraplength=max(self.px(200), e.width - self.px(4))),
        )

        sep = tk.Frame(inner, bg=HAIRLINE, height=1)
        sep.pack(side="bottom", fill="x", pady=(px(6), 0), padx=px(4))

        tree_wrap = tk.Frame(inner, bg=CARD)
        tree_wrap.pack(fill="both", expand=True, pady=(px(8), 0))
        tree_wrap.grid_rowconfigure(0, weight=1)
        tree_wrap.grid_columnconfigure(0, weight=1)

        columns = ("status", "file", "format", "size", "info")
        self.tree = ttk.Treeview(
            tree_wrap, columns=columns, show="headings", selectmode="browse", style="File.Treeview", height=4,
        )
        self.tree.heading("status", text="状态", anchor="w")
        self.tree.heading("file", text="文件", anchor="w")
        self.tree.heading("format", text="格式", anchor="w")
        self.tree.heading("size", text="大小", anchor="e")
        self.tree.heading("info", text="说明 / 输出文件", anchor="w")
        self.tree.column("status", width=px(72), minwidth=px(66), stretch=False, anchor="w")
        self.tree.column("file", width=px(178), minwidth=px(110), stretch=True, anchor="w")
        self.tree.column("format", width=px(90), minwidth=px(82), stretch=False, anchor="w")
        self.tree.column("size", width=px(64), minwidth=px(56), stretch=False, anchor="e")
        self.tree.column("info", width=px(218), minwidth=px(100), stretch=True, anchor="w")

        self.tree.tag_configure("waiting", foreground=MUTED)
        self.tree.tag_configure("processing", foreground=PRIMARY)
        self.tree.tag_configure("completed", foreground=TEXT_SOFT)
        self.tree.tag_configure("failed", foreground=ERROR)
        self.tree.tag_configure("skipped", foreground=WARN)
        self.tree.tag_configure("cancelled", foreground=SUBTLE)

        scroll = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.tree.yview, style="Vertical.TScrollbar")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")

        # 空状态
        empty = tk.Frame(tree_wrap, bg=CARD)
        self.empty_label = empty
        icon_size = px(56)
        icon = tk.Canvas(empty, width=icon_size, height=icon_size, bg=CARD, highlightthickness=0, bd=0)
        icon.pack()
        draw_round_rect(icon, 0, 0, icon_size, icon_size, icon_size / 2.0, fill=PRIMARY_SOFT, outline="")
        note_size = px(26)
        draw_icon(icon, "note", (icon_size - note_size) / 2.0, (icon_size - note_size) / 2.0,
                  note_size, PRIMARY, max(1.6, px(1.7)))
        tk.Label(empty, text="列表还是空的", bg=CARD, fg=TEXT_BODY, font=font(13, "bold")).pack(pady=(px(10), 0))
        tk.Label(
            empty, text="点击上方「选择文件夹」或「选择文件」开始，支持一次添加多个文件",
            bg=CARD, fg=SUBTLE, font=font(10.5),
        ).pack(pady=(px(3), 0))
        empty.place(relx=0.5, rely=0.47, anchor="center")
        empty.lift()

    def _build_action_card(self, parent: tk.Widget) -> None:
        """构建转换选项与开始/取消按钮卡片。"""
        px = self.px
        font = self.font
        card = self._make_card(parent)
        self.action_card = card
        card.grid(row=3, column=0, sticky="ew", pady=(px(12), 0))
        inner = tk.Frame(card.body, bg=CARD)
        inner.pack(fill="x", padx=px(8), pady=px(0))

        left = tk.Frame(inner, bg=CARD)
        left.pack(side="left", fill="x", expand=True)
        self.status_label = tk.Label(left, text="就绪", bg=CARD, fg=TEXT, font=font(15, "bold"), anchor="w")
        self.status_label.pack(fill="x")
        self.progress = RoundedProgress(left, px=px)
        self.progress.pack(fill="x", pady=(px(8), px(5)))
        self.substatus_label = tk.Label(
            left, text="请选择要转换的音乐文件或文件夹", bg=CARD, fg=MUTED, font=font(11), anchor="w",
        )
        self.substatus_label.pack(fill="x")

        right = tk.Frame(inner, bg=CARD)
        right.pack(side="right", padx=(px(18), 0))
        self.btn_open = PillButton(
            right, text="打开输出目录", icon="open", variant="outline", command=self.open_output_dir,
            px=px, font_factory=font, font_size=11.5, font_weight="normal", height=36, pad_x=13, state="disabled",
        )
        self.btn_open.pack(side="left", padx=(0, px(8)))
        self.btn_cancel = PillButton(
            right, text="取消", icon="x", variant="outline", command=self.cancel_conversion,
            px=px, font_factory=font, font_size=11.5, font_weight="normal", height=36, pad_x=13, state="disabled",
        )
        self.btn_cancel.pack(side="left", padx=(0, px(8)))
        self.btn_start = PillButton(
            right, text="开始转换", icon="play", variant="primary", command=self.start_conversion,
            px=px, font_factory=font, font_size=13, font_weight="bold", height=40, min_width=132,
        )
        self.btn_start.pack(side="left")
        card.sync_height()

    def _build_footer(self) -> None:
        """构建底部状态与进度区域。"""
        px = self.px
        footer = tk.Frame(self.main_area, bg=MAIN_BG)
        footer.pack(fill="x", side="bottom", padx=px(26), pady=(px(0), px(10)))
        self.ffmpeg_link = tk.Label(footer, text="", bg=MAIN_BG, fg=MUTED, font=self.font(10.5), cursor="hand2")
        self.ffmpeg_link.pack(side="left")
        self.ffmpeg_link.bind(
            "<Button-1>",
            lambda _e: self.open_settings("convert"),
        )
        self.footer_right_label = tk.Label(
            footer, text="仅在本机处理 · 请仅转换您合法拥有的音视频文件",
            bg=MAIN_BG, fg=SUBTLE, font=self.font(10.5),
        )
        self.footer_right_label.pack(side="right")

    def _sync_sidebar_footer_alignment(self) -> None:
        """让侧边栏底部设置/帮助按钮与工作区底部页脚保持同一水平中线。"""
        try:
            fl = getattr(self, "ffmpeg_link", None)
            sb = getattr(self, "btn_settings_sidebar", None)
            hb = getattr(self, "btn_help_sidebar", None)
            if fl is None or sb is None or hb is None:
                return
            px = self.px
            # 页脚中线距窗口底部：主面板底部留白 + 页脚底部留白 + 页脚行高的一半
            center_from_bottom = px(10) + px(10) + fl.winfo_reqheight() / 2.0
            for btn, anchor, inset in ((sb, "sw", 16), (hb, "se", 14)):
                h = btn.winfo_reqheight()
                y = -int(round(center_from_bottom - h / 2.0))
                if anchor == "sw":
                    # 齿轮图标墨迹居中于按钮，页脚文字墨迹略低于容器中线，向下微调 1px 对齐
                    btn.place_configure(x=px(inset), rely=1.0, y=y + 1, anchor="sw")
                else:
                    btn.place_configure(relx=1.0, x=-px(inset), rely=1.0, y=y, anchor="se")
        except tk.TclError:
            pass

    def _shortcut_page(self):
        """返回键盘快捷键对应的功能页名称。"""
        if getattr(self, "active_feature", "music") == "video" and hasattr(self, "video_page"):
            return self.video_page
        return self

    def _bind_events(self) -> None:
        """绑定全局快捷键、树形列表右键菜单等事件。"""
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Double-1>", self._on_tree_double_click)
        self.tree.bind("<Button-3>", self._on_tree_right_click)
        self.tree.bind("<Delete>", lambda _e: self.remove_selected())
        self.root.bind("<Control-o>", lambda _e: self._shortcut_page().choose_files())
        self.root.bind("<Control-O>", lambda _e: self._shortcut_page().choose_folder())
        self.root.bind("<Control-Return>", lambda _e: self._shortcut_page().start_conversion())
        self.root.bind("<Escape>", lambda _e: self._shortcut_page().cancel_conversion())
        self.root.bind(
            "<Control-comma>",
            lambda _e: self.open_settings("convert"),
        )

    # ------------------------------------------------------------------ 工具定位

    def _find_ffmpeg(self) -> Path | None:
        """按内置目录、PATH 与设置记录查找 ffmpeg.exe。"""
        saved = str(self.settings.get("ffmpeg_path", "") or "").strip()
        candidates: list[Path] = []
        if saved:
            candidates.append(Path(saved))
        base = app_dir()
        candidates += [base / "bin" / "ffmpeg.exe", base / "ffmpeg.exe", resource_dir() / "bin" / "ffmpeg.exe"]
        found = shutil.which("ffmpeg")
        if found:
            candidates.append(Path(found))
        for candidate in candidates:
            try:
                if candidate.is_file():
                    return candidate
            except OSError:
                continue
        return None

    def _find_um(self) -> Path | None:
        """按内置目录与设置记录查找解密组件 um.exe。"""
        base = app_dir()
        candidates = [base / "bin" / "um.exe", base / "um.exe", resource_dir() / "bin" / "um.exe"]
        found = shutil.which("um")
        if found:
            candidates.append(Path(found))
        for candidate in candidates:
            try:
                if candidate.is_file():
                    return candidate
            except OSError:
                continue
        return None

    def _refresh_tool_status(self) -> None:
        """刷新底部工具状态（FFmpeg/解密组件是否可用）。"""
        if not hasattr(self, "ffmpeg_link"):
            return
        if self.ffmpeg_path is None:
            self.ffmpeg_link.configure(text="⚠ 未找到 FFmpeg，点击此处设置 ffmpeg.exe 路径", fg=ERROR)
        elif self.um_path is None and getattr(self, "active_feature", "music") != "video":
            self.ffmpeg_link.configure(text="⚠ 缺少音乐解密组件 bin\\um.exe，音乐转 MP3 不可用", fg=ERROR)
        else:
            bundled_ff = (app_dir() / "bin" / "ffmpeg.exe").resolve(strict=False)
            try:
                is_bundled = self.ffmpeg_path.resolve(strict=False) == bundled_ff
            except OSError:
                is_bundled = False
            text = "✓ FFmpeg 已就绪（内置）" if is_bundled else "✓ FFmpeg 已就绪（自定义路径）"
            self.ffmpeg_link.configure(text=text, fg=MUTED)

    def _pick_ffmpeg_path(self, parent: tk.Misc, initial: Path) -> Path | None:
        """弹出文件选择框让用户手动指定 ffmpeg.exe。"""
        path = filedialog.askopenfilename(
            parent=parent,
            title="选择 ffmpeg.exe（通常位于工具包的 bin 文件夹）",
            initialdir=str(initial),
            filetypes=[("FFmpeg 可执行文件", "ffmpeg.exe"), ("可执行文件", "*.exe"), ("所有文件", "*.*")],
        )
        if not path:
            return None
        candidate = Path(path)
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
            proc = subprocess.run(
                [str(candidate), "-version"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, timeout=8, creationflags=flags,
            )
            if proc.returncode != 0:
                raise RuntimeError("返回码非 0")
        except Exception as exc:
            messagebox.showerror("FFmpeg 不可用", f"无法运行所选的 ffmpeg.exe：\n{exc}", parent=parent)
            return None
        return candidate.resolve(strict=False)

    def _dismiss_popup_menu(self) -> None:
        """关闭当前打开的自定义下拉菜单。"""
        menu = getattr(self, "_active_popup_menu", None)
        if menu is None:
            return
        try:
            menu.close()
        except Exception:
            self._active_popup_menu = None

    def _show_dropdown_menu(self, anchor: tk.Widget, placement: str, items: list) -> None:
        """在锚点控件旁显示自定义下拉菜单，placement 控制展开方向。"""
        existing = getattr(self, "_active_popup_menu", None)
        if existing is not None:
            try:
                if existing.winfo_exists() and getattr(existing, "anchor", None) is anchor:
                    existing.close()
                    return
            except Exception:
                pass
        self._dismiss_popup_menu()
        px = self.px
        def clear_menu() -> None:
            if getattr(self, "_active_popup_menu", None) is menu:
                self._active_popup_menu = None

        menu = RoundedMenu(
            self.root, items=items, px=px, font_factory=self.font, on_close=clear_menu,
        )
        self._active_popup_menu = menu
        menu.show_near(anchor, placement)

    def _show_help_menu(self, anchor: tk.Widget, placement: str = "below") -> None:
        """帮助菜单：使用说明在独立窗口打开，关于入口进入设置关于页。"""
        self._show_dropdown_menu(anchor, placement, [
            ("使用说明", "help", self.open_help_dialog),
            ("关于", "info", lambda: self.open_settings("about")),
        ])

    def open_help_dialog(self) -> None:
        """在默认浏览器中打开使用说明页面，不阻塞主窗口操作。"""
        self._dismiss_popup_menu()
        try:
            SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
            target = SETTINGS_DIR / "使用说明.html"
            page_text = build_help_html_page()
            try:
                needs_write = (not target.is_file()) or target.read_text(encoding="utf-8") != page_text
            except Exception:
                needs_write = True
            if needs_write:
                target.write_text(page_text, encoding="utf-8")
            opened = False
            try:
                if os.name == "nt":
                    os.startfile(str(target))  # type: ignore[attr-defined]
                    opened = True
            except Exception:
                opened = False
            if not opened:
                opened = bool(webbrowser.open(target.resolve().as_uri(), new=2))
            if not opened:
                raise OSError("未能唤起默认浏览器")
            self._toast("已在浏览器中打开使用说明，可继续操作本程序。")
        except Exception as exc:
            messagebox.showerror(
                "使用说明",
                f"无法在浏览器中打开使用说明：{exc}",
                parent=self._active_dialog_parent(),
            )

    def open_settings(self, tab: str = "general") -> None:
        """打开设置窗口并定位到指定分页。"""
        self._dismiss_popup_menu()
        if tab == "help":
            self.open_help_dialog()
            return
        if tab == "video":
            tab = "convert"
        if self._running or (hasattr(self, "video_page") and self.video_page.running):
            # 转换期间不进入设置编辑，改为打开使用说明
            if tab in ("general", "convert", "appearance"):
                self.open_help_dialog()
                return
        if getattr(self, "_settings_dialog", None) is not None:
            try:
                if self._settings_dialog.winfo_exists():
                    self._settings_dialog.show_tab(tab)
                    self._settings_dialog.lift()
                    self._settings_dialog.focus_set()
                    return
            except tk.TclError:
                pass
        self._settings_dialog = SettingsDialog(self, initial_tab=tab)

    def _default_output_placeholder(self, video: bool = False) -> str:
        """输出目录为空时显示的默认输出路径提示文本。"""
        page = getattr(self, "video_page", None) if video else self
        path = None
        if page is not None:
            try:
                path = getattr(page, "_auto_output", None)
                if path is None and getattr(page, "items", None):
                    first = next(iter(page.items.values()))
                    path = page._suggest_output(first.path)
            except Exception:
                path = None
        if path:
            return f"默认：{path}"
        if video:
            return "默认：输出到视频旁边（如 视频音频 / 文件夹名_音频）"
        return "默认：输出到来源旁边（如 MP3输出 / 文件夹名_MP3）"

    def open_third_party_notices(self) -> None:
        """打开第三方许可说明窗口。"""
        existing = getattr(self, "_notices_dialog", None)
        try:
            if existing is not None and existing.winfo_exists():
                existing.lift()
                existing.focus_set()
                return
        except tk.TclError:
            pass
        self._notices_dialog = NoticesDialog(self)

    def open_donate_dialog(self) -> None:
        """打开打赏作者窗口。"""
        existing = getattr(self, "_donate_dialog", None)
        try:
            if existing is not None and existing.winfo_exists():
                existing.lift()
                existing.focus_set()
                return
        except tk.TclError:
            pass
        self._donate_dialog = DonateDialog(self, self._active_dialog_parent())

    def open_feedback_dialog(self) -> None:
        """打开问题反馈窗口。"""
        existing = getattr(self, "_feedback_dialog", None)
        try:
            if existing is not None and existing.winfo_exists():
                existing.lift()
                existing.focus_set()
                return
        except tk.TclError:
            pass
        self._feedback_dialog = FeedbackDialog(self, self._active_dialog_parent())

    def _active_dialog_parent(self) -> tk.Misc:
        """返回当前最上层可见窗口，作为新对话框的父窗口。"""
        dialog = getattr(self, "_settings_dialog", None)
        try:
            if dialog is not None and dialog.winfo_exists():
                return dialog
        except tk.TclError:
            pass
        return self.root

    def choose_ffmpeg(self) -> None:
        """兼容旧入口：未找到 FFmpeg 时从主界面直接选择。"""
        if self._running:
            return
        initial = self.ffmpeg_path.parent if self.ffmpeg_path else (app_dir() / "bin")
        candidate = self._pick_ffmpeg_path(self.root, initial)
        if candidate is None:
            return
        self.ffmpeg_path = candidate
        self.settings["ffmpeg_path"] = str(candidate)
        self._save_settings()
        self._refresh_tool_status()
        self._toast("已更新 FFmpeg 路径。")

    # ------------------------------------------------------------------ 选择输入/输出

    def _initial_input_dir(self) -> str:
        """选择文件/文件夹对话框的初始目录。"""
        last = str(self.settings.get("last_input_dir", "") or "")
        if last and Path(last).exists():
            return last
        return str(Path.home())

    def choose_folder(self) -> None:
        """选择要扫描的音乐文件夹并加入列表。"""
        if self._running:
            return
        folder = filedialog.askdirectory(
            parent=self.root, title="选择音乐文件夹", initialdir=self._initial_input_dir(), mustexist=True,
        )
        if folder:
            self.settings["last_input_dir"] = folder
            self.add_paths([folder])

    def choose_files(self) -> None:
        """选择音乐文件并加入列表。"""
        if self._running:
            return
        patterns = " ".join(f"*{s}" for s in ALL_SUFFIXES)
        files = filedialog.askopenfilenames(
            parent=self.root, title="选择音乐文件", initialdir=self._initial_input_dir(),
            filetypes=[("支持的音乐格式", patterns), ("所有文件", "*.*")],
        )
        if files:
            self.settings["last_input_dir"] = str(Path(files[0]).parent)
            self.add_paths(list(files))

    def choose_output(self) -> None:
        """选择输出目录并写回输入框。"""
        if self._running:
            return
        self.open_settings("convert")

    def _suggest_output(self, first_path: Path) -> Path | None:
        """根据首个来源文件推算默认输出目录（同级 MP3输出）。"""
        try:
            p = first_path.resolve(strict=False)
            if p.is_dir():
                suggestion = (p.parent / f"{p.name}_MP3") if p.name else (p / "MP3输出")
            else:
                suggestion = p.parent / "MP3输出"
            return suggestion
        except Exception:
            return None

    def _set_auto_output(self, first_path: Path) -> None:
        """输出目录为空时自动填充建议目录。"""
        self._auto_output = self._suggest_output(first_path)
        self._update_open_button()

    def _current_output_dir(self) -> Path | None:
        """解析当前应使用的输出目录；留空时回退到自动建议目录。"""
        text = self.output_var.get().strip().strip('"')
        if not text:
            if self._auto_output is not None:
                return self._auto_output
            if self.items:
                first = next(iter(self.items.values()))
                self._auto_output = self._suggest_output(first.path)
            return self._auto_output
        try:
            return Path(os.path.expandvars(os.path.expanduser(text)))
        except Exception:
            return None

    def add_paths(self, paths: list[str]) -> None:
        """扫描拖入/选择的路径，去重后把支持的音乐加入任务列表。"""
        if self._running or not paths:
            return
        output_text = self.output_var.get().strip().strip('"')
        exclude: list[str] = []
        if output_text:
            exclude.append(os.path.expandvars(os.path.expanduser(output_text)))
        self.root.configure(cursor="watch")
        self.root.update_idletasks()
        try:
            candidates, stats = scan_paths(paths, exclude_dirs=exclude)
        finally:
            self.root.configure(cursor="")

        added_items: list[TaskItem] = []
        duplicates = 0
        for cand in candidates:
            key = _path_key(cand.path)
            if key in self._seen:
                duplicates += 1
                continue
            self._seen.add(key)
            cand.index = self._next_index
            self._next_index += 1
            self.items[cand.index] = cand
            added_items.append(cand)

        if added_items:
            for item in added_items:
                self._insert_row(item)
            self.empty_label.place_forget()
            self._show_empty_state(False)
            if self._auto_source is None:
                self._auto_source = Path(paths[0])
            if not self.output_var.get().strip():
                self._set_auto_output(self._auto_source)
            self._update_counts()
            enc = sum(1 for it in added_items if it.kind == "encrypted")
            msg = f"已添加 {len(added_items)} 个文件"
            if enc:
                msg += f"（其中加密格式 {enc} 个）"
            if duplicates:
                msg += f" · 忽略 {duplicates} 个重复项"
            if stats.get("unsupported"):
                msg += f" · 忽略 {stats['unsupported']} 个不支持的文件"
            if stats.get("missing"):
                msg += f" · {stats['missing']} 个路径不存在"
            self._toast(msg)
        else:
            self._update_counts()
            if duplicates and not stats.get("unsupported") and not stats.get("missing"):
                messagebox.showinfo("提示", "所选文件已经在待转换列表中。", parent=self.root)
            else:
                detail = []
                if stats.get("unsupported"):
                    detail.append(f"{stats['unsupported']} 个文件格式不受支持")
                if stats.get("missing"):
                    detail.append(f"{stats['missing']} 个路径不存在")
                if stats.get("errors"):
                    detail.append(f"{stats['errors']} 个子文件夹无法读取")
                tip = "；".join(detail) if detail else "没有发现可转换的音乐文件"
                messagebox.showinfo(
                    "未添加文件",
                    f"{tip}。\n\n支持：NCM、QMC、MFLAC、MGG、KGM/VPR、KWM、XM，以及 FLAC、WAV、M4A 等常见音频格式。",
                    parent=self.root,
                )

    def _insert_row(self, item: TaskItem) -> None:
        """把任务项插入列表表格。"""
        self.tree.insert(
            "", "end", iid=str(item.index),
            values=self._row_values(item), tags=(self._status_tag(item.status),),
        )

    def _row_values(self, item: TaskItem) -> tuple[str, ...]:
        """生成任务项在表格中显示的列文本。"""
        status_text = {
            "等待": "等待",
            "处理中": "● 转换中",
            "已完成": "✓ 已完成",
            "失败": "✕ 失败",
            "已跳过": "已跳过",
            "已取消": "已取消",
        }.get(item.status, item.status)
        return (
            status_text, item.display_name, item.format_label,
            format_size(item.size), item.message or "—",
        )

    def _status_tag(self, status: str) -> str:
        """把任务状态映射为表格行标签（用于着色）。"""
        return {
            "等待": "waiting", "处理中": "processing", "已完成": "completed",
            "失败": "failed", "已跳过": "skipped", "已取消": "cancelled",
        }.get(status, "waiting")

    def _update_row(self, item: TaskItem) -> None:
        """刷新单个任务项在列表中的显示。"""
        iid = str(item.index)
        if self.tree.exists(iid):
            self.tree.item(iid, values=self._row_values(item), tags=(self._status_tag(item.status),))

    def _update_counts(self) -> None:
        """更新“共 N 个/完成/失败”等统计文字。"""
        total = len(self.items)
        if total == 0:
            self.count_label.configure(text="尚未添加文件")
            self.summary_label.configure(text="暂无任务")
            return
        encrypted = sum(1 for it in self.items.values() if it.kind == "encrypted")
        self.count_label.configure(text=f"共 {total} 个文件 · 加密格式 {encrypted} 个")
        pending = sum(1 for it in self.items.values() if it.status in ("等待", "失败", "已取消"))
        done = sum(1 for it in self.items.values() if it.status == "已完成")
        self.summary_label.configure(text=f"已完成 {done} / {total}")
        if self.items:
            self._update_open_button()

    def clear_all(self) -> None:
        """清空任务列表并重置界面状态（运行中禁用）。"""
        if self._running:
            return
        self.items.clear()
        self._seen.clear()
        self._auto_output = None
        self._auto_source = None
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        self.empty_label.place(relx=0.5, rely=0.48, anchor="center")
        self.empty_label.lift()
        self.progress.configure(value=0, maximum=100, fill_color=PRIMARY)
        self.status_label.configure(text="就绪", fg=TEXT)
        self.substatus_label.configure(text="请选择要转换的音乐文件或文件夹", fg=MUTED)
        self._set_detail("提示：双击列表中的文件可打开所在位置；右键可移除文件；按 Delete 也可移除所选。", MUTED)
        self._update_counts()
        self._update_open_button()
        self._show_empty_state(True)

    def remove_selected(self) -> None:
        """移除当前选中的任务项。"""
        if self._running:
            return
        selected = list(self.tree.selection())
        if not selected:
            return
        for iid in selected:
            try:
                idx = int(iid)
            except ValueError:
                continue
            item = self.items.pop(idx, None)
            if item is not None:
                self._seen.discard(_path_key(item.path))
            if self.tree.exists(iid):
                self.tree.delete(iid)
        if not self.items:
            self.empty_label.place(relx=0.5, rely=0.48, anchor="center")
            self.empty_label.lift()
            self.progress.configure(value=0, maximum=100, fill_color=PRIMARY)
            self.status_label.configure(text="就绪", fg=TEXT)
            self.substatus_label.configure(text="请选择要转换的音乐文件或文件夹", fg=MUTED)
            self._show_empty_state(True)
        self._update_counts()
        self._set_detail("已移除所选文件。", MUTED)

    # ------------------------------------------------------------------ 列表事件

    def _on_tree_select(self, _event: tk.Event | None = None) -> None:
        """选中行变化时更新详情区与按钮状态。"""
        selection = self.tree.selection()
        if not selection:
            return
        try:
            item = self.items.get(int(selection[0]))
        except ValueError:
            item = None
        if item is None:
            return
        text = f"源文件：{item.path}"
        if item.output_path:
            text += f"   →   {item.output_path}"
        if item.detail:
            text += f"\n失败原因：{item.detail}"
        elif item.message:
            text += f"\n说明：{item.message}"
        color = ERROR if item.status == "失败" else MUTED
        self._set_detail(text, color)

    def _on_tree_double_click(self, event: tk.Event) -> None:
        """双击已完成项时在资源管理器中定位输出文件。"""
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        try:
            item = self.items.get(int(iid))
        except ValueError:
            item = None
        if item is not None and item.path.exists():
            open_in_explorer(item.path)

    def _on_tree_right_click(self, event: tk.Event) -> None:
        """右键点击任务行时弹出上下文菜单。"""
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        self._on_tree_select()
        menu = tk.Menu(
            self.root, tearoff=0, font=self.font(11), bg=FIELD_BG, fg=TEXT_SOFT,
            activebackground=PRIMARY_SOFT, activeforeground=PRIMARY_DARK,
            bd=0, relief="flat", activeborderwidth=0,
        )
        menu.add_command(label="打开源文件所在位置", command=self._open_selected_in_explorer)
        menu.add_command(label="复制源文件路径", command=self._copy_selected_path)
        if not self._running:
            menu.add_separator()
            menu.add_command(label="从列表中移除", command=self.remove_selected)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _selected_item(self) -> TaskItem | None:
        """返回当前选中的 TaskItem，没有则返回 None。"""
        selection = self.tree.selection()
        if not selection:
            return None
        try:
            return self.items.get(int(selection[0]))
        except ValueError:
            return None

    def _open_selected_in_explorer(self) -> None:
        """在资源管理器中打开选中项对应的源文件或输出文件。"""
        item = self._selected_item()
        if item and item.path.exists():
            open_in_explorer(item.path)

    def _copy_selected_path(self) -> None:
        """把选中项的源文件路径复制到剪贴板。"""
        item = self._selected_item()
        if item:
            self.root.clipboard_clear()
            self.root.clipboard_append(str(item.path))
            self._toast("已复制源文件路径。")

    # ------------------------------------------------------------------ 输出目录/状态

    def _on_output_changed(self) -> None:
        """输出目录输入变化时刷新占位提示与“打开目录”按钮状态。"""
        if not self.output_var.get().strip():
            if self._auto_source is not None:
                self._auto_output = self._suggest_output(self._auto_source)
            elif self._auto_output is None and self.items:
                first = next(iter(self.items.values()))
                self._auto_output = self._suggest_output(first.path)
        self._update_open_button()

    def _update_open_button(self) -> None:
        """根据输出目录是否存在启用或禁用“打开输出目录”。"""
        if self._running:
            self.btn_open.configure(state="disabled")
            return
        out = self._current_output_dir()
        try:
            ok = bool(out and out.is_dir())
        except OSError:
            ok = False
        self.btn_open.configure(state="normal" if ok else "disabled")

    def open_output_dir(self) -> None:
        """打开当前输出目录。"""
        out = self._current_output_dir()
        if out and out.is_dir():
            open_folder(out)
        else:
            messagebox.showinfo("提示", "输出目录还不存在，完成转换后会自动创建。", parent=self.root)

    def _set_detail(self, text: str, color: str = MUTED) -> None:
        """设置列表下方详情/提示文字及其颜色。"""
        self.detail_label.configure(text=text, fg=color)

    def _toast(self, message: str, color: str = MUTED, timeout_ms: int = 4500) -> None:
        """在界面内显示短暂提示消息（不弹窗阻塞操作）。"""
        if self._running:
            return
        if getattr(self, "active_feature", "music") == "video" and hasattr(self, "video_page"):
            self.video_page.toast(message, color, timeout_ms)
            return
        self.substatus_label.configure(text=message, fg=color)
        if self._toast_after is not None:
            try:
                self.root.after_cancel(self._toast_after)
            except Exception:
                pass
        self._toast_after = self.root.after(timeout_ms, self._reset_substatus)

    def _reset_substatus(self) -> None:
        """把进度副标题恢复为就绪文本。"""
        self._toast_after = None
        if self._running:
            return
        if self.items:
            self.substatus_label.configure(text="准备就绪，点击右侧「开始转换」", fg=MUTED)
        else:
            self.substatus_label.configure(text="请选择要转换的音乐文件或文件夹", fg=MUTED)

    # ------------------------------------------------------------------ 转换流程

    def _set_inputs_enabled(self, enabled: bool) -> None:
        """转换期间统一启用/禁用来源、输出与选项控件。"""
        state = "normal" if enabled else "disabled"
        for widget in (self.btn_add_dir, self.btn_add_files, self.btn_clear, self.btn_settings,
                       self.btn_settings_sidebar, self.empty_btn_dir, self.empty_btn_files,
                       self.sidebar_action_btn):
            widget.configure(state=state)
        video_busy = hasattr(self, "video_page") and self.video_page.running
        self._update_nav_enabled((not enabled) or self._running or video_busy)

    def _update_nav_enabled(self, busy: bool | None = None) -> None:
        """根据是否有任务运行启用或禁用顶部导航切换。"""
        if busy is None:
            video_busy = hasattr(self, "video_page") and self.video_page.running
            busy = self._running or video_busy
        for btn in (getattr(self, "nav_music", None), getattr(self, "nav_video", None)):
            if btn is not None:
                btn.configure(state="disabled" if busy else "normal")

    def _validate_before_start(self) -> tuple[Path, ConverterEngine, list[TaskItem]] | None:
        """检查文件列表、输出目录与外部工具，返回本次转换计划或 None。"""
        if not self.items:
            messagebox.showwarning("还没有文件", "请先选择要转换的音乐文件或文件夹。", parent=self.root)
            return None

        out_dir = self._current_output_dir()
        if out_dir is None:
            messagebox.showwarning(
                "无法确定输出目录",
                "请打开右上角「设置 → 通用设置」，检查输出目录设置；\n也可以留空输出目录，让程序自动保存到来源旁边的「MP3输出」文件夹。",
                parent=self.root,
            )
            return None
        try:
            out_dir = out_dir.resolve(strict=False)
            if out_dir.exists() and not out_dir.is_dir():
                messagebox.showerror("输出目录无效", f"输出路径不是文件夹：\n{out_dir}", parent=self.root)
                return None
            out_dir.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            messagebox.showerror("无法创建输出目录", f"无法创建输出目录：\n{out_dir}\n\n{exc}", parent=self.root)
            return None

        if self.ffmpeg_path is None or not self.ffmpeg_path.is_file():
            messagebox.showinfo("需要 FFmpeg", "未找到 FFmpeg，请先选择 ffmpeg.exe 的位置。", parent=self.root)
            self.choose_ffmpeg()
            if self.ffmpeg_path is None or not self.ffmpeg_path.is_file():
                return None
        if self.um_path is None or not self.um_path.is_file():
            messagebox.showerror(
                "缺少解密组件",
                "未找到解密组件 um.exe。\n\n请确认工具包完整，um.exe 应位于程序目录的 bin 文件夹中。",
                parent=self.root,
            )
            return None

        pending = [it for it in self.items.values() if it.status in ("等待", "失败", "已取消", "已跳过")]
        if not pending:
            messagebox.showinfo("已全部完成", "列表中的文件已全部处理完成。\n如需重新转换，可清空列表后重新添加文件。", parent=self.root)
            return None

        engine = ConverterEngine(self.um_path, self.ffmpeg_path)
        return out_dir, engine, pending

    def start_conversion(self) -> None:
        """校验参数并在后台线程启动批量转换，通过事件队列回传进度。"""
        if self._running:
            return
        plan = self._validate_before_start()
        if plan is None:
            return
        out_dir, engine, pending = plan
        if self._toast_after is not None:
            try:
                self.root.after_cancel(self._toast_after)
            except Exception:
                pass
            self._toast_after = None
        self._engine = engine
        self._cancel_event = threading.Event()
        self._running = True
        self._run_counts = {"已完成": 0, "失败": 0, "已跳过": 0, "已取消": 0}
        self._run_total = len(pending)
        self._run_done = 0
        self._run_start_time = time.time()
        self._last_log_path = None
        self._run_log_lines = [
            f"{APP_NAME} v{APP_VERSION} 转换日志",
            f"开始时间：{datetime.now():%Y-%m-%d %H:%M:%S}",
            f"输出目录：{out_dir}",
            f"MP3 音质：{self.bitrate_var.get()}",
            f"保留子文件夹结构：{'是' if self.preserve_var.get() else '否'}",
            f"覆盖同名文件：{'是' if self.overwrite_var.get() else '否'}",
            f"本次任务：{len(pending)} 个文件",
            "-" * 60,
        ]

        # 重置待处理项
        for item in pending:
            item.status = "等待"
            item.message = ""
            item.detail = ""
            item.output_path = None
            self._update_row(item)

        self._set_inputs_enabled(False)
        self.btn_start.configure(state="disabled")
        self.btn_cancel.configure(state="normal")
        self.btn_open.configure(state="disabled")
        self.progress.configure(maximum=max(1, len(pending)), value=0, fill_color=PRIMARY)
        self.status_label.configure(text=f"正在转换 0/{len(pending)}", fg=TEXT)
        self.substatus_label.configure(text="正在准备转换任务…", fg=MUTED)
        self._set_detail("转换进行中：可随时点击「取消」停止。完成后会在此显示结果与日志位置。", MUTED)
        self._update_counts()
        self._save_settings()

        options = ConvertOptions(
            bitrate_label=self.bitrate_var.get(),
            preserve_structure=bool(self.preserve_var.get()),
            overwrite=bool(self.overwrite_var.get()),
        )

        def runner() -> None:
            try:
                counts = engine.convert_batch(
                    pending, out_dir, options, self._cancel_event,
                    on_item_update=lambda *args: self._event_queue.put(("item", args)),
                    on_progress=lambda *args: self._event_queue.put(("progress", args)),
                    on_log=lambda text: self._event_queue.put(("log", text)),
                )
            except Exception as exc:  # 兜底：协调线程异常
                self._event_queue.put(("fatal", str(exc)))
            else:
                self._event_queue.put(("done", (counts, out_dir)))

        threading.Thread(target=runner, daemon=True, name="m2mp3-coordinator").start()

    def cancel_conversion(self) -> None:
        """请求取消当前转换并终止运行中的外部进程。"""
        if not self._running or self._cancel_event.is_set():
            return
        self._cancel_event.set()
        self.btn_cancel.configure(state="disabled")
        self.status_label.configure(text="正在取消…", fg=WARN)
        self.substatus_label.configure(text="正在停止当前任务并清理临时文件，请稍候…", fg=WARN)
        if self._engine is not None:
            self._engine.cancel_running()

    def _poll_events(self) -> None:
        """定时从事件队列取出后台线程消息并更新界面。"""
        processed = 0
        try:
            while processed < 500:
                kind, payload = self._event_queue.get_nowait()
                processed += 1
                try:
                    if kind == "item":
                        self._on_item_event(*payload)
                    elif kind == "progress":
                        self._on_progress_event(*payload)
                    elif kind == "log":
                        self._on_log_event(payload)
                    elif kind == "done":
                        self._on_done(*payload)
                    elif kind == "fatal":
                        self._on_fatal(payload)
                except Exception:
                    self._log_ui_error()
        except queue.Empty:
            pass
        if hasattr(self, "video_page"):
            try:
                self.video_page.poll_events()
            except Exception:
                self._log_ui_error()
        self._poll_after = self.root.after(60, self._poll_events)

    @staticmethod
    def _log_ui_error() -> None:
        """把界面回调中的未捕获异常追加写入 ui_error.log。"""
        try:
            SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
            with open(SETTINGS_DIR / "ui_error.log", "a", encoding="utf-8") as fh:
                fh.write(f"\n[{datetime.now():%Y-%m-%d %H:%M:%S}]\n{traceback.format_exc()}\n")
        except Exception:
            pass

    def _on_item_event(self, idx: int, status: str, message: str, output_path: Path | None, detail: str) -> None:
        """处理单个文件的状态更新事件。"""
        item = self.items.get(idx)
        if item is None:
            return
        item.status = status
        item.message = message or ""
        if detail:
            item.detail = detail
        if output_path:
            item.output_path = Path(output_path)
        self._update_row(item)
        if status in ("已完成", "失败", "已跳过", "已取消"):
            self._update_counts()

    def _on_progress_event(self, done: int, total: int, counts: dict[str, int]) -> None:
        """处理整体进度事件并刷新进度条与统计。"""
        self._run_done = done
        self._run_total = total
        self._run_counts = dict(counts)
        self.progress.configure(maximum=max(1, total), value=done)
        pct = int(round(done * 100 / total)) if total else 0
        self.status_label.configure(text=f"正在转换 {done}/{total}（{pct}%）", fg=TEXT)
        parts = [f"成功 {counts.get('已完成', 0)}"]
        if counts.get("失败"):
            parts.append(f"失败 {counts['失败']}")
        if counts.get("已跳过"):
            parts.append(f"跳过 {counts['已跳过']}")
        if counts.get("已取消"):
            parts.append(f"取消 {counts['已取消']}")
        self.substatus_label.configure(text=" · ".join(parts), fg=MUTED)

    def _on_log_event(self, text: str) -> None:
        """追加一行本次转换日志到内存缓冲。"""
        self._run_log_lines.append(f"[{datetime.now():%H:%M:%S}] {text}")

    def _write_log(self, out_dir: Path, summary_line: str) -> Path | None:
        """把本次转换日志写入输出目录下的文本文件。"""
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            log_path = out_dir / f"转换日志_{datetime.now():%Y%m%d_%H%M%S}.txt"
            lines = list(self._run_log_lines)
            lines += ["-" * 60, summary_line]
            log_path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
            return log_path
        except Exception:
            return None

    def _on_done(self, counts: dict[str, int], out_dir: Path) -> None:
        """转换结束后的收尾：恢复控件、生成摘要、写入日志并更新详情。"""
        self._running = False
        self._run_counts = dict(counts)
        elapsed = max(0.0, time.time() - self._run_start_time)
        success = counts.get("已完成", 0)
        failed = counts.get("失败", 0)
        skipped = counts.get("已跳过", 0)
        cancelled = counts.get("已取消", 0)
        total = success + failed + skipped + cancelled
        was_cancelled = self._cancel_event.is_set() and cancelled > 0

        self._set_inputs_enabled(True)
        self.btn_start.configure(state="normal")
        self.btn_cancel.configure(state="disabled")
        self.progress.configure(maximum=max(1, total), value=success + failed + skipped + cancelled)
        if was_cancelled:
            self.progress.configure(value=max(0, total - cancelled))

        if was_cancelled and success == 0 and failed == 0 and skipped == 0:
            headline = "已取消转换"
            color = WARN
        elif failed:
            headline = f"转换结束，有 {failed} 个文件失败"
            color = ERROR
        elif was_cancelled:
            headline = "已取消，已完成部分文件"
            color = WARN
        else:
            headline = "转换完成"
            color = SUCCESS
        self.progress.configure(fill_color=color if (was_cancelled or failed) else SUCCESS)

        parts = [f"成功 {success}"]
        if skipped:
            parts.append(f"跳过 {skipped}")
        if failed:
            parts.append(f"失败 {failed}")
        if cancelled:
            parts.append(f"取消 {cancelled}")
        parts.append(f"用时 {elapsed:.1f} 秒")
        self.status_label.configure(text=headline, fg=color)
        self.substatus_label.configure(text=" · ".join(parts), fg=MUTED)

        summary_line = f"结束时间：{datetime.now():%Y-%m-%d %H:%M:%S} | {headline} | " + "，".join(parts)
        log_path = self._write_log(out_dir, summary_line)
        self._last_log_path = log_path

        if failed:
            detail = f"有 {failed} 个文件转换失败。选中列表中红色条目可查看失败原因。"
            if log_path:
                detail += f"  日志：{log_path}"
            self._set_detail(detail, ERROR)
            if not self._hidden_to_tray:
                extra = f"\n\n完整日志：{log_path}" if log_path else ""
                messagebox.showwarning(
                    "部分文件转换失败",
                    f"转换结束：成功 {success} 个，失败 {failed} 个。\n\n选中列表中标红的条目可查看失败原因。{extra}",
                    parent=self.root,
                )
        elif was_cancelled:
            detail = "转换已取消，已完成的部分文件已保存到输出目录。"
            if log_path:
                detail += f"  日志：{log_path}"
            self._set_detail(detail, WARN)
        else:
            detail = "全部处理完成。"
            if log_path:
                detail += f"  日志：{log_path}"
            self._set_detail(detail, SUCCESS)

        self._update_counts()
        self._on_output_changed()
        self._save_settings()
        self._after_conversion_finished("音乐", counts, out_dir, was_cancelled)

    def _after_conversion_finished(
        self, kind: str, counts: dict[str, int], out_dir: Path, was_cancelled: bool,
    ) -> None:
        """转换结束后的公共后续处理（刷新按钮、状态与自动打开输出目录）。"""
        success = counts.get("已完成", 0)
        failed = counts.get("失败", 0)
        skipped = counts.get("已跳过", 0)
        cancelled = counts.get("已取消", 0)
        if (
            bool(getattr(self, "auto_open_output", DEFAULT_AUTO_OPEN_OUTPUT))
            and not was_cancelled
            and (success + skipped) > 0
        ):
            try:
                out_path = Path(out_dir)
                if out_path.is_dir():
                    open_folder(out_path)
            except Exception:
                pass

    def _on_fatal(self, message: str) -> None:
        """处理后台协调线程抛出的致命错误。"""
        self._running = False
        self._engine = None
        self._set_inputs_enabled(True)
        self.btn_start.configure(state="normal")
        self.btn_cancel.configure(state="disabled")
        self.status_label.configure(text="转换任务异常终止", fg=ERROR)
        self.substatus_label.configure(text="请查看错误提示后重试", fg=ERROR)
        self.progress.configure(fill_color=ERROR)
        self._on_output_changed()
        if not self._hidden_to_tray:
            messagebox.showerror("转换任务异常", f"转换任务意外终止：\n\n{message}", parent=self.root)

    # ------------------------------------------------------------------ 设置/退出

    def _has_running_tasks(self) -> bool:
        """判断音乐或视频任一页面是否有任务正在运行。"""
        return bool(self._running or (hasattr(self, "video_page") and self.video_page.running))

    def apply_saved_appearance(
        self, family: str, scale_label: str, theme_label: str, custom_color: str | None = None,
    ) -> None:
        """设置窗口保存外观后立即应用；若正在转换则延后到任务结束。"""
        if scale_label not in FONT_SCALE_MAP:
            scale_label = DEFAULT_FONT_SCALE
        if theme_label not in THEME_OPTIONS:
            theme_label = DEFAULT_THEME
        custom_color = normalize_hex_color(
            custom_color if custom_color is not None
            else getattr(self, "custom_theme_color", DEFAULT_CUSTOM_THEME_COLOR)
        )
        if self._has_running_tasks():
            self._pending_appearance = (family, scale_label, theme_label, custom_color)
            self._toast("设置已保存，将在当前转换完成后立即切换外观。", timeout_ms=5000)
            return
        self._pending_appearance = None
        new_resolved = resolve_theme(theme_label)
        old_custom_color = getattr(self, "custom_theme_color", DEFAULT_CUSTOM_THEME_COLOR)
        changed = (
            family != self.family
            or scale_label != self._font_scale_label
            or theme_label != self.theme
            or custom_color != old_custom_color
            or new_resolved != self._resolved_theme
        )
        if not changed:
            self._toast("设置已保存。")
            return
        self._rebuild_ui_for_appearance(family, scale_label, theme_label, custom_color)
        if theme_label == "跟随系统":
            self._toast(f"已跟随系统切换为{'深色' if new_resolved == '深色' else '浅色'}主题。")
        elif theme_label == "自定义":
            self._toast(f"已应用自定义主题颜色 {custom_color}。")
        else:
            self._toast("外观已立即生效。")

    def _watch_system_theme(self) -> None:
        """轮询 Windows 亮暗模式与延后的外观切换，让“跟随系统”和自定义主题即时生效。"""
        self._system_theme_after = None
        try:
            if self._pending_appearance is not None and not self._has_running_tasks():
                family, scale_label, theme_label, custom_color = self._pending_appearance
                self._pending_appearance = None
                self._rebuild_ui_for_appearance(family, scale_label, theme_label, custom_color)
                self._toast("外观已立即生效。")
            elif self.theme in ("跟随系统", "自定义") and not self._has_running_tasks():
                dlg_open = False
                dlg = getattr(self, "_settings_dialog", None)
                if dlg is not None:
                    try:
                        dlg_open = bool(dlg.winfo_exists())
                    except tk.TclError:
                        dlg_open = False
                if not dlg_open and resolve_theme(self.theme) != self._resolved_theme:
                    self._rebuild_ui_for_appearance(
                        self.family, self._font_scale_label, self.theme,
                        getattr(self, "custom_theme_color", DEFAULT_CUSTOM_THEME_COLOR),
                    )
                    resolved = self._resolved_theme
                    if self.theme == "自定义":
                        self._toast(f"自定义主题已随系统切换为{'深色' if resolved == '深色' else '浅色'}背景。")
                    else:
                        self._toast(f"已跟随系统切换为{'深色' if resolved == '深色' else '浅色'}主题。")
        except tk.TclError:
            return
        except Exception:
            self._log_ui_error()
        try:
            self._system_theme_after = self.root.after(1200, self._watch_system_theme)
        except tk.TclError:
            pass

    def _rebuild_ui_for_appearance(
        self, family: str, scale_label: str, theme_label: str, custom_color: str | None = None,
    ) -> None:
        """按新字体/主题重建界面，同时保留已添加的列表与任务状态。"""
        for after_id in (getattr(self, "_toast_after", None),):
            if after_id:
                try:
                    self.root.after_cancel(after_id)
                except Exception:
                    pass
        self._toast_after = None
        old_video = getattr(self, "video_page", None)
        if old_video is not None:
            v_after = getattr(old_video, "_toast_after", None)
            if v_after:
                try:
                    old_video.after_cancel(v_after)
                except Exception:
                    pass
        # 保存列表与自动输出状态
        music_items = self.items
        music_seen = self._seen
        music_next_index = self._next_index
        music_auto_output = self._auto_output
        music_auto_source = self._auto_source
        video_items: dict[int, TaskItem] = {}
        video_seen: set[str] = set()
        video_next_index = 0
        video_auto_output = None
        video_auto_source = None
        if old_video is not None:
            video_items = old_video.items
            video_seen = old_video._seen
            video_next_index = old_video._next_index
            video_auto_output = old_video._auto_output
            video_auto_source = old_video._auto_source

        if family not in self._system_families and self._system_families:
            family = self.default_family
        self.family = family
        self._font_scale_label = scale_label if scale_label in FONT_SCALE_MAP else DEFAULT_FONT_SCALE
        self._font_scale = FONT_SCALE_MAP.get(self._font_scale_label, 1.0)
        self.theme = theme_label if theme_label in THEME_OPTIONS else DEFAULT_THEME
        self.custom_theme_color = normalize_hex_color(
            custom_color if custom_color is not None
            else getattr(self, "custom_theme_color", DEFAULT_CUSTOM_THEME_COLOR)
        )
        self._resolved_theme = apply_theme(self.theme, self.custom_theme_color)

        for child in list(self.root.winfo_children()):
            try:
                child.destroy()
            except tk.TclError:
                pass
        self._settings_dialog = None
        self.root.configure(bg=BG)
        self._configure_styles()
        self._build_ui()
        self._bind_events()

        # 恢复音乐转 MP3 列表
        self.items = music_items
        self._seen = music_seen
        self._next_index = music_next_index
        self._auto_output = music_auto_output
        self._auto_source = music_auto_source
        if self.items:
            self.empty_label.place_forget()
            self._show_empty_state(False)
            for idx in sorted(self.items):
                self._insert_row(self.items[idx])
            self._update_counts()
            self._update_open_button()

        # 恢复视频转音频列表
        vp = self.video_page
        vp.items = video_items
        vp._seen = video_seen
        vp._next_index = video_next_index
        vp._auto_output = video_auto_output
        vp._auto_source = video_auto_source
        if vp.items:
            vp.empty_label.place_forget()
            vp._show_empty_state(False)
            for idx in sorted(vp.items):
                vp._insert_row(vp.items[idx])
            vp._update_counts()
            vp._update_open_button()

        self._refresh_tool_status()
        self._apply_window_theme()
        try:
            self.root.update_idletasks()
        except tk.TclError:
            pass

    def _save_settings(self) -> None:
        """把当前界面选项与偏好汇总写回 settings.json。"""
        data = {
            "output_dir": self.output_var.get().strip(),
            "bitrate": self.bitrate_var.get(),
            "preserve_structure": bool(self.preserve_var.get()),
            "overwrite": bool(self.overwrite_var.get()),
            "video_output_dir": self.video_output_var.get().strip(),
            "video_format": self.video_format_var.get(),
            "video_bitrate": self.video_bitrate_var.get(),
            "video_preserve_structure": bool(self.video_preserve_var.get()),
            "video_overwrite": bool(self.video_overwrite_var.get()),
            "active_feature": self.active_feature,
            "close_action": self.close_action,
            "confirm_exit": bool(getattr(self, "confirm_exit", DEFAULT_CONFIRM_EXIT)),
            "auto_open_output": bool(getattr(self, "auto_open_output", DEFAULT_AUTO_OPEN_OUTPUT)),
            "sidebar_visible": bool(self._sidebar_visible),
            "sidebar_width": int(self._sidebar_width),
            "last_input_dir": self.settings.get("last_input_dir", ""),
            "font_family": str(self.settings.get("font_family", self.family) or self.family),
            "font_scale": str(self.settings.get("font_scale", DEFAULT_FONT_SCALE) or DEFAULT_FONT_SCALE),
            "theme": str(self.settings.get("theme", self.theme) or DEFAULT_THEME),
            "custom_theme_color": normalize_hex_color(
                str(self.settings.get("custom_theme_color", getattr(self, "custom_theme_color", DEFAULT_CUSTOM_THEME_COLOR)) or DEFAULT_CUSTOM_THEME_COLOR)
            ),
        }
        if self.ffmpeg_path is not None:
            data["ffmpeg_path"] = str(self.ffmpeg_path)
        self.settings.update(data)
        save_settings(self.settings)

    def _ensure_tray_icon(self) -> bool:
        """确保系统托盘图标已创建，成功返回 True。"""
        if os.name != "nt":
            return False
        if self._tray is not None and self._tray.running:
            return True
        icon_path: Path | None = None
        for base in (resource_dir(), app_dir()):
            candidate = base / "assets" / "icon.ico"
            try:
                if candidate.is_file():
                    icon_path = candidate
                    break
            except OSError:
                continue
        tray = SystemTray(APP_NAME, icon_path, self._tray_events)
        if tray.start():
            self._tray = tray
            return True
        self._tray = None
        return False

    def _stop_tray_icon(self) -> None:
        """停止并移除系统托盘图标。"""
        tray = self._tray
        self._tray = None
        if tray is not None:
            try:
                tray.stop()
            except Exception:
                pass

    def sync_tray_icon(self) -> None:
        """根据“关闭主窗口时”的设置启用或移除托盘图标。"""
        if self.close_action == CLOSE_ACTION_TRAY:
            self._ensure_tray_icon()
        elif not self._hidden_to_tray:
            self._stop_tray_icon()

    def _poll_tray_events(self) -> None:
        """定时处理托盘菜单事件与第二实例唤醒事件。"""
        self._tray_poll_after = None
        if _consume_show_event(getattr(self, "_show_event_handle", None)):
            self._restore_from_tray()
        while True:
            try:
                event = self._tray_events.get_nowait()
            except queue.Empty:
                break
            if event == "show":
                self._restore_from_tray()
            elif event == "exit":
                self._tray_exit_requested()
        try:
            if self.root.winfo_exists():
                self._tray_poll_after = self.root.after(120, self._poll_tray_events)
        except tk.TclError:
            pass

    def _hide_to_tray(self) -> None:
        """隐藏主窗口到系统托盘（静默，不弹提示）。"""
        self._dismiss_popup_menu()
        try:
            self.root.withdraw()
        except tk.TclError:
            return
        self._hidden_to_tray = True

    def _restore_from_tray(self) -> None:
        """从托盘恢复并置前主窗口。"""
        self._hidden_to_tray = False
        try:
            self.root.deiconify()
            try:
                if self.root.state() == "iconic":
                    self.root.state("normal")
            except tk.TclError:
                pass
            self.root.lift()
            self.root.focus_force()
            self.root.update_idletasks()
            if os.name == "nt":
                try:
                    hwnd = int(self.root.wm_frame(), 16)
                except Exception:
                    hwnd = 0
                if hwnd:
                    user32 = ctypes.WinDLL("user32", use_last_error=True)
                    show_window = user32.ShowWindow
                    show_window.argtypes = [wintypes.HWND, ctypes.c_int]
                    show_window.restype = wintypes.BOOL
                    set_foreground = user32.SetForegroundWindow
                    set_foreground.argtypes = [wintypes.HWND]
                    set_foreground.restype = wintypes.BOOL
                    show_window(hwnd, 9)
                    set_foreground(hwnd)
        except tk.TclError:
            pass

    def _tray_exit_requested(self) -> None:
        """响应托盘菜单“退出”，恢复窗口后走正常退出流程。"""
        if self._hidden_to_tray:
            self._restore_from_tray()
        self._on_close(force_exit=True)

    def _on_close(self, force_exit: bool = False) -> None:
        """主窗口关闭处理：按设置隐藏到托盘或确认后彻底退出。"""
        self._dismiss_popup_menu()
        if not force_exit and self.close_action == CLOSE_ACTION_TRAY:
            if self._ensure_tray_icon():
                self._hide_to_tray()
                return
            # 托盘不可用时退回直接退出，避免窗口消失后无法恢复
            try:
                messagebox.showwarning(
                    "系统托盘不可用",
                    "无法创建系统托盘图标，程序将直接退出。",
                    parent=self.root,
                )
            except tk.TclError:
                pass
        video_running = hasattr(self, "video_page") and self.video_page.running
        if self._running or video_running:
            if bool(getattr(self, "confirm_exit", DEFAULT_CONFIRM_EXIT)):
                if not messagebox.askyesno(
                    "退出确认", "转换任务仍在进行中，确定要取消并退出吗？", parent=self.root,
                ):
                    return
            self._cancel_event.set()
            if self._engine is not None:
                self._engine.cancel_running()
            if video_running:
                self.video_page.cancel_conversion()
        for after_id in (
            getattr(self, "_poll_after", None),
            getattr(self, "_toast_after", None),
            getattr(self, "_system_theme_after", None),
            getattr(self, "_tray_poll_after", None),
        ):
            if after_id:
                try:
                    self.root.after_cancel(after_id)
                except Exception:
                    pass
        video_after = getattr(getattr(self, "video_page", None), "_toast_after", None)
        if video_after:
            try:
                self.video_page.after_cancel(video_after)
            except Exception:
                pass
        self._save_settings()
        self._stop_tray_icon()
        _close_win_handle(getattr(self, "_show_event_handle", None))
        self._show_event_handle = None
        self.root.destroy()
