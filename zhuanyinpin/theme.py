"""主题配色、颜色工具与主题切换。

所有界面模块通过 `expose_theme_colors(globals())` 注册自己的全局命名空间，
调用 `apply_theme()` 时会把新配色同步到所有已注册模块，并执行刷新钩子
（例如让 PillButton 重新生成按钮配色表）。
"""
from __future__ import annotations

import os

# 配色主题：默认浅色参考 DeepSeek HARNESS；同时提供深色与跟随系统
LIGHT_THEME = {
    "BG": "#F5F6F8", "SIDEBAR_BG": "#F5F6F8", "MAIN_BG": "#FFFFFF", "CARD": "#FFFFFF",
    "SURFACE": "#F8F9FB", "BORDER": "#E7E9ED", "BORDER_STRONG": "#D8DCE4", "HAIRLINE": "#EEF0F3",
    "TEXT": "#14161A", "TEXT_SOFT": "#343941", "MUTED": "#6B7280", "SUBTLE": "#9AA1AC",
    "PRIMARY": "#14161A", "PRIMARY_HOVER": "#2A2F38", "PRIMARY_DARK": "#000000",
    "PRIMARY_SOFT": "#EDF4FF", "PRIMARY_SOFT_HOVER": "#DFEBFF",
    "ACCENT": "#3B82F6", "ACCENT_SOFT": "#EAF3FF",
    "SUCCESS": "#0FA97A", "SUCCESS_BG": "#E8F8F1", "ERROR": "#E5484D", "ERROR_BG": "#FDECEC",
    "WARN": "#E08A0B", "WARN_BG": "#FEF5E1", "INK": "#1F2937",
    "ON_PRIMARY": "#FFFFFF", "FIELD_BG": "#FFFFFF", "FIELD_DISABLED_BG": "#F8FAFC",
    "HOVER_BG": "#ECEEF2", "PRESSED_BG": "#E4E7EC",
    "ACTION_BG": "#F4F5F7", "ACTION_HOVER": "#EEF0F3", "ACTION_PRESSED": "#E7EAEE",
    "ACTION_BORDER": "#E2E5EA", "ACTION_HOVER_BORDER": "#D9DDE3",
    "SOFT_FG": "#2563EB", "SOFT_BORDER": "#CFE0FF", "SOFT_PRESSED": "#D4E4FF",
    "DISABLED_BG": "#F1F3F6", "DISABLED_FG": "#A8AEB8", "DISABLED_BORDER": "#E7E9ED",
    "FOCUS_RING": "#8FA2FF", "MUTED_ICON": "#4B5361", "TEXT_BODY": "#475569",
    "SECTION_FG": "#5B6B84", "CHECK_BORDER": "#CBD5E1",
    "TREE_HEAD_BG": "#F7F8FA", "TREE_HEAD_HOVER": "#F0F2F5", "TREE_SELECT_BG": "#EAF2FF",
    "SCROLL_THUMB": "#D9DDE4", "SCROLL_THUMB_ACTIVE": "#C5CBD5", "SCROLL_THUMB_PRESSED": "#B3BAC6",
    "PROGRESS_TRACK": "#E9EDF5", "BORDER_SUBTLE": "#EBEFF6",
}
DARK_THEME = {
    "BG": "#17181B", "SIDEBAR_BG": "#17181B", "MAIN_BG": "#1E2024", "CARD": "#1E2024",
    "SURFACE": "#25272C", "BORDER": "#2E3238", "BORDER_STRONG": "#3A3F47", "HAIRLINE": "#2B2E34",
    "TEXT": "#F3F4F6", "TEXT_SOFT": "#D1D5DB", "MUTED": "#9CA3AF", "SUBTLE": "#6B7280",
    "PRIMARY": "#3B82F6", "PRIMARY_HOVER": "#2563EB", "PRIMARY_DARK": "#1D4ED8",
    "PRIMARY_SOFT": "#1B3556", "PRIMARY_SOFT_HOVER": "#214570",
    "ACCENT": "#60A5FA", "ACCENT_SOFT": "#1B3556",
    "SUCCESS": "#34D399", "SUCCESS_BG": "#123528", "ERROR": "#F87171", "ERROR_BG": "#3B1D1F",
    "WARN": "#FBBF24", "WARN_BG": "#3A2E12", "INK": "#E5E7EB",
    "ON_PRIMARY": "#FFFFFF", "FIELD_BG": "#24272D", "FIELD_DISABLED_BG": "#1C1E22",
    "HOVER_BG": "#2B2F36", "PRESSED_BG": "#343941",
    "ACTION_BG": "#24272C", "ACTION_HOVER": "#2C3037", "ACTION_PRESSED": "#353A42",
    "ACTION_BORDER": "#353A42", "ACTION_HOVER_BORDER": "#424852",
    "SOFT_FG": "#93C5FD", "SOFT_BORDER": "#2F4E76", "SOFT_PRESSED": "#27466E",
    "DISABLED_BG": "#24272C", "DISABLED_FG": "#5F6672", "DISABLED_BORDER": "#2E3238",
    "FOCUS_RING": "#60A5FA", "MUTED_ICON": "#B6BEC9", "TEXT_BODY": "#CBD5E1",
    "SECTION_FG": "#9CA3AF", "CHECK_BORDER": "#4B5563",
    "TREE_HEAD_BG": "#24272C", "TREE_HEAD_HOVER": "#2B2F36", "TREE_SELECT_BG": "#1E3A5F",
    "SCROLL_THUMB": "#3A3F48", "SCROLL_THUMB_ACTIVE": "#4B515C", "SCROLL_THUMB_PRESSED": "#59606C",
    "PROGRESS_TRACK": "#2B2F36", "BORDER_SUBTLE": "#2A2D33",
}
THEME_OPTIONS = ("跟随系统", "浅色", "深色", "自定义")
DEFAULT_THEME = "跟随系统"
DEFAULT_CUSTOM_THEME_COLOR = "#8B5CF6"
CUSTOM_THEME_PRESET_COLORS = (
    "#8B5CF6", "#3B82F6", "#6366F1", "#EC4899",
    "#EF4444", "#F59E0B", "#10B981", "#14B8A6",
)

THEME_PALETTES = {"浅色": LIGHT_THEME, "深色": DARK_THEME}
globals().update(LIGHT_THEME)

_THEME_TARGETS: list[dict] = []
_THEME_REFRESH_HOOKS: list = []


def expose_theme_colors(namespace: dict) -> None:
    """注册一个模块的 globals()，使其中的主题颜色变量跟随 apply_theme 更新。"""
    if not any(target is namespace for target in _THEME_TARGETS):
        _THEME_TARGETS.append(namespace)
        namespace.update(LIGHT_THEME)


def register_theme_refresh(callback) -> None:
    """注册主题切换后的刷新回调（如刷新控件类缓存的配色表）。"""
    if callback not in _THEME_REFRESH_HOOKS:
        _THEME_REFRESH_HOOKS.append(callback)


# ----------------------------------------------------------------------------
# 主题、颜色与字体配置
# ----------------------------------------------------------------------------

def _system_prefers_dark() -> bool:
    """读取 Windows 个性化设置，判断系统当前是否使用深色应用主题。"""
    if os.name != "nt":
        return False
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(val) == 0
    except Exception:
        return False


def _parse_hex_color(value: str) -> tuple[int, int, int] | None:
    """解析 #RGB / #RRGGBB 颜色字符串，非法输入返回 None。"""
    s = str(value or "").strip()
    if not s.startswith("#"):
        s = "#" + s
    if len(s) == 4:
        s = "#" + "".join(ch * 2 for ch in s[1:])
    if len(s) == 7 and all(ch in "0123456789abcdefABCDEF" for ch in s[1:]):
        return int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16)
    return None


def is_valid_hex_color(value: str) -> bool:
    """判断用户输入的自定义颜色是否合法。"""
    return _parse_hex_color(value) is not None


def normalize_hex_color(value: str, fallback: str = DEFAULT_CUSTOM_THEME_COLOR) -> str:
    """把任意颜色输入规范化为 #RRGGBB，非法时回退到默认主题色。"""
    rgb = _parse_hex_color(value)
    if rgb is None:
        rgb = _parse_hex_color(fallback) or _parse_hex_color(DEFAULT_CUSTOM_THEME_COLOR)
    if rgb is None:
        return DEFAULT_CUSTOM_THEME_COLOR
    return "#{:02X}{:02X}{:02X}".format(*rgb)


def _mix_colors(color_a: str, color_b: str, amount: float) -> str:
    """把 color_b 按 amount（0~1）混入 color_a。"""
    a = _parse_hex_color(color_a) or _parse_hex_color(DEFAULT_CUSTOM_THEME_COLOR)
    b = _parse_hex_color(color_b) or _parse_hex_color("#FFFFFF")
    t = max(0.0, min(1.0, float(amount)))
    return "#{:02X}{:02X}{:02X}".format(*(
        int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3)
    ))


def _relative_luminance(color: str) -> float:
    """按 WCAG 公式计算颜色相对亮度，用于自动选择高对比文字颜色。"""
    rgb = _parse_hex_color(color) or (0, 0, 0)
    channels = []
    for value in rgb:
        c = value / 255.0
        channels.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def _contrast_ratio(color_a: str, color_b: str) -> float:
    """计算两种颜色的 WCAG 对比度。"""
    l1, l2 = _relative_luminance(color_a), _relative_luminance(color_b)
    hi, lo = max(l1, l2) + 0.05, min(l1, l2) + 0.05
    return hi / lo


def _best_text_on(color: str) -> str:
    """在白色与深色文字之间选择与背景对比度更高的一种。"""
    return "#FFFFFF" if _contrast_ratio(color, "#FFFFFF") >= _contrast_ratio(color, "#111827") else "#111827"


def custom_theme_palette(base_name: str, custom_color: str | None = None) -> dict[str, str]:
    """基于浅色或深色底，生成以自定义颜色为强调色的完整配色。"""
    base = dict(THEME_PALETTES.get(base_name, LIGHT_THEME))
    raw = normalize_hex_color(custom_color or DEFAULT_CUSTOM_THEME_COLOR)
    raw_lum = _relative_luminance(raw)
    if base_name == "深色":
        accent = raw if raw_lum >= 0.18 else _mix_colors(raw, "#FFFFFF", 0.45)
        primary = accent
        primary_lum = _relative_luminance(primary)
        if primary_lum >= 0.34:
            hover = _mix_colors(primary, "#000000", 0.14)
            pressed = _mix_colors(primary, "#000000", 0.26)
        else:
            hover = _mix_colors(primary, "#FFFFFF", 0.14)
            pressed = _mix_colors(primary, "#000000", 0.10)
        soft = _mix_colors(base["CARD"], accent, 0.30)
        soft_hover = _mix_colors(base["CARD"], accent, 0.40)
        soft_pressed = _mix_colors(base["CARD"], accent, 0.50)
        soft_fg = _mix_colors(accent, "#FFFFFF", 0.35)
        soft_border = _mix_colors(base["CARD"], accent, 0.56)
        accent_soft = _mix_colors(base["CARD"], accent, 0.30)
        focus_ring = accent
        tree_select = _mix_colors(base["CARD"], accent, 0.32)
        progress_track = _mix_colors(base["CARD"], accent, 0.24)
    else:
        accent = raw
        primary = raw
        if raw_lum < 0.20:
            hover = _mix_colors(primary, "#FFFFFF", 0.14)
            pressed = _mix_colors(primary, "#000000", 0.10)
        else:
            hover = _mix_colors(primary, "#000000", 0.12)
            pressed = _mix_colors(primary, "#000000", 0.24)
        soft = _mix_colors(base["CARD"], accent, 0.12)
        soft_hover = _mix_colors(base["CARD"], accent, 0.19)
        soft_pressed = _mix_colors(base["CARD"], accent, 0.26)
        soft_fg = _mix_colors(accent, "#0F172A", 0.24)
        soft_border = _mix_colors(base["CARD"], accent, 0.36)
        accent_soft = _mix_colors(base["CARD"], accent, 0.14)
        focus_ring = _mix_colors(accent, "#FFFFFF", 0.22)
        tree_select = _mix_colors(base["CARD"], accent, 0.16)
        progress_track = _mix_colors(base["CARD"], accent, 0.16)
    palette = dict(base)
    palette.update({
        "PRIMARY": primary, "PRIMARY_HOVER": hover, "PRIMARY_DARK": pressed,
        "ON_PRIMARY": _best_text_on(primary),
        "PRIMARY_SOFT": soft, "PRIMARY_SOFT_HOVER": soft_hover, "SOFT_PRESSED": soft_pressed,
        "SOFT_FG": soft_fg, "SOFT_BORDER": soft_border,
        "ACCENT": accent, "ACCENT_SOFT": accent_soft,
        "FOCUS_RING": focus_ring, "TREE_SELECT_BG": tree_select, "PROGRESS_TRACK": progress_track,
    })
    return palette


# 内置浅色/深色主题的默认强调色与默认自定义主题色保持一致
LIGHT_THEME.update(custom_theme_palette("浅色", DEFAULT_CUSTOM_THEME_COLOR))
DARK_THEME.update(custom_theme_palette("深色", DEFAULT_CUSTOM_THEME_COLOR))
globals().update(LIGHT_THEME)


def resolve_theme(theme_label: str, custom_color: str | None = None) -> str:
    """把“跟随系统/自定义”解析成具体的“浅色”或“深色”主题名。"""
    if theme_label in ("跟随系统", "自定义"):
        return "深色" if _system_prefers_dark() else "浅色"
    return theme_label if theme_label in THEME_PALETTES else "浅色"


def apply_theme(theme_label: str, custom_color: str | None = None) -> str:
    """切换全局主题：同步所有已注册模块的颜色变量并执行刷新回调。

    返回实际生效的主题名（浅色或深色）。
    """
    resolved = resolve_theme(theme_label, custom_color)
    palette = (
        custom_theme_palette(resolved, custom_color)
        if theme_label == "自定义"
        else THEME_PALETTES[resolved]
    )
    globals().update(palette)
    for namespace in list(_THEME_TARGETS):
        try:
            namespace.update(palette)
        except Exception:
            pass
    for hook in list(_THEME_REFRESH_HOOKS):
        try:
            hook()
        except Exception:
            pass
    return resolved
