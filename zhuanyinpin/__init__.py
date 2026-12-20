"""转音频应用包。

目录结构：
    zhuanyinpin/core    音乐 / 视频转换核心（不依赖界面）
    zhuanyinpin/system  单实例、DPI 与系统托盘
    zhuanyinpin/ui      主题渲染、控件、设置窗口、弹窗、主窗口与视频页面
    zhuanyinpin/application.py  程序入口 main()

本模块统一导出常用符号，`import app` 或 `import zhuanyinpin` 后可直接访问。
"""
from __future__ import annotations

from tkinter import filedialog, font as tkfont, messagebox, ttk

from .config import *
from .theme import *
from .theme import expose_theme_colors
from .core.converter import *
from .core.video_converter import *
from .system.integration import (
    _acquire_single_instance,
    _bring_existing_window_to_front,
    _close_win_handle,
    _consume_show_event,
    _create_show_event_handle,
    enable_dpi_awareness,
    open_folder,
    open_in_explorer,
)
from .ui.rendering import *
from .ui.rendering import (
    _build_atlas_photos,
    _capture_screen_rgb,
    _color_rgb,
    _corner_photo,
    _encode_png_rgb,
    _grab_widget_snapshot_photo,
    _icon_alpha_mask,
    _photo_from_rgb,
    _pill_photo,
    _render_pill_pixels,
    _slice_rgb,
)
from .ui.widgets import *
from .ui.settings_dialog import SettingsDialog
from .ui.dialogs import *
from .ui.video_panel import VideoPanel
from .system.tray import SystemTray
from .ui.main_window import MusicToMp3App
from .application import main

expose_theme_colors(globals())
