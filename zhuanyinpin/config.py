"""运行环境、全局常量与本地设置读写。

本模块不依赖界面库，供主题、控件、设置窗口和主程序共享。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

IS_FROZEN = bool(getattr(sys, "frozen", False))
SETTINGS_DIR = Path(os.environ.get("APPDATA") or Path.home()) / "MusicToMP3"
SETTINGS_FILE = SETTINGS_DIR / "settings.json"

# 作者联系方式（可选）：留空时，问题反馈通过“复制反馈信息 / 保存为文件”完成；
# 填写邮箱或链接后，反馈窗口会自动显示对应的发送按钮。
FEEDBACK_EMAIL = "yili_0660@163.com"
FEEDBACK_URL = ""

# 关闭主窗口时的行为
CLOSE_ACTION_TRAY = "最小化到托盘"
CLOSE_ACTION_EXIT = "退出程序"
CLOSE_ACTION_OPTIONS = (CLOSE_ACTION_EXIT, CLOSE_ACTION_TRAY)
DEFAULT_CLOSE_ACTION = CLOSE_ACTION_EXIT
DEFAULT_CONFIRM_EXIT = True
DEFAULT_AUTO_OPEN_OUTPUT = False

DEFAULT_SIDEBAR_WIDTH = 250
SIDEBAR_MIN_WIDTH = 200
SIDEBAR_MAX_WIDTH = 360
WORKSPACE_MAX_WIDTH = 680.0

FONT_SCALE_OPTIONS = ("较小（90%）", "标准（100%）", "较大（110%）", "大（120%）")
DEFAULT_FONT_SCALE = "标准（100%）"
FONT_SCALE_MAP = {
    "较小（90%）": 0.90,
    "标准（100%）": 1.00,
    "较大（110%）": 1.10,
    "大（120%）": 1.20,
}
FONT_FAMILY_PREFERENCES = (
    "Microsoft YaHei UI", "Microsoft YaHei", "DengXian", "SimHei",
    "SimSun", "Segoe UI", "Arial",
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def app_dir() -> Path:
    """可执行文件（或源码入口）所在目录，用于查找用户可替换的外部资源。"""
    if IS_FROZEN:
        return Path(sys.executable).resolve().parent
    return PROJECT_ROOT


def resource_dir() -> Path:
    """PyInstaller 解包后的资源目录；源码运行时为项目根目录。"""
    return Path(getattr(sys, "_MEIPASS", PROJECT_ROOT))


def load_settings() -> dict:
    """读取 settings.json；文件不存在或损坏时返回空字典。"""
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_settings(data: dict) -> None:
    """先写临时文件再原子替换，避免异常退出损坏设置文件。"""
    try:
        SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, SETTINGS_FILE)
    except Exception:
        pass
