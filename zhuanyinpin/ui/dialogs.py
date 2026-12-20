"""帮助页面、第三方许可、打赏作者与问题反馈弹窗。"""
from __future__ import annotations

from datetime import datetime
from html import escape as html_escape
import math
import os
import platform
import sys
import tkinter as tk
from tkinter import messagebox, ttk
from urllib.parse import quote
import webbrowser

from ..core.converter import APP_NAME, APP_VERSION
from ..config import FEEDBACK_EMAIL, FEEDBACK_URL, SETTINGS_DIR, app_dir, resource_dir
from ..theme import *
from ..theme import expose_theme_colors

expose_theme_colors(globals())

from .rendering import _pill_photo, draw_icon
from ..system.integration import open_folder, open_in_explorer
from .widgets import PillButton, PillSelect, RoundedCard, RoundedEntry


HELP_GUIDE_BLOCKS: list[tuple[str, str]] = [
    ("功能与界面", "h1"),
    ("1. 左侧侧边栏可在「音乐转 MP3」与「视频转音频」之间切换；顶部左上角的侧边栏按钮可随时隐藏或显示侧边栏，侧边栏底部提供设置按钮（齿轮图标）与「帮助」菜单。", "li"),
    ("2. 未添加文件时工作区只显示居中的选择按钮；添加文件后显示详细列表、进度与开始转换按钮。", "li"),
    ("3. 点击顶部「设置」或侧边栏底部齿轮会直接打开设置窗口；设置窗口包含「常规设置」「转换设置」「字体与主题」「关于」四个章节，所有设置项在同一页面内滚动显示，滚动到对应章节时顶部分页按钮会自动选中，点击分页按钮也可快速跳转到对应位置。「关于」章节内还提供「打赏作者」与「问题反馈」入口。", "li"),
    ("4. 点击顶部或侧边栏的「帮助」会弹出菜单：「使用说明」会在默认浏览器中打开，可一边查看一边继续操作本程序；「关于」进入设置窗口的「关于」章节，「关于」页内也提供使用说明入口。", "li"),
    ("5. 在「设置 → 常规设置 → 窗口与托盘」中可设置关闭主窗口时的行为：「最小化到托盘」会隐藏主窗口并继续在后台运行，隐藏过程不弹窗提示，双击托盘图标可重新打开、右键托盘图标可显示主窗口或退出程序；「退出程序」则直接退出。常规设置中还可以开关「转换完成后自动打开输出文件夹」与「转换进行中退出前先确认」。", "li"),
    ("字体与主题", "h2"),
    ("• 在「设置 → 字体与主题」中可选择界面字体、字体缩放比例与跟随系统/浅色/深色/自定义主题。", "li"),
    ("• 选择「自定义」主题时，可输入十六进制颜色、点击常用色块或使用「选择颜色…」调色板自定义主题颜色；字体与主题设置保存后立即生效，选择「跟随系统」或「自定义」时会随 Windows 浅色/深色模式自动切换背景。", "li"),
    ("音乐转 MP3", "h2"),
    ("• 点击「选择文件夹」或「选择文件」添加音乐；选择文件夹会自动递归扫描子文件夹，再次添加相同文件会自动去重。", "li"),
    ("• 输出目录留空时为自动模式：选择文件夹会在同级生成「文件夹名_MP3」，选择单个文件会在同级生成「MP3输出」；设置中未填写时输入框会以灰色提示显示默认目录。", "li"),
    ("• 默认 320 kbps，也可选择 256 / 192 / 128 kbps 或 V0 可变码率，只对需要转码的文件生效。", "li"),
    ("• 已经是 MP3 的文件（包括解密后本身是 MP3 的加密文件）会直接复制，不二次压缩。", "li"),
    ("• 支持的加密格式：网易云 NCM；QQ 音乐 QMC / QMCFLAC / QMCOGG / TKM / TM / MFLAC / MGG 系列；酷狗 KGM / KGMA / KGG / VPR；酷我 KWM；虾米 XM / X2M / X3M；Moo 音乐 BKC 系列。", "li"),
    ("• 支持普通音频：MP3、FLAC、WAV、M4A、AAC、OGG、OPUS、WMA、APE、AIFF、ALAC、WV、MKA。", "li"),
    ("视频转音频", "h2"),
    ("• 点击侧边栏的「视频转音频」，选择视频或文件夹，将视频中的音轨提取为音频文件。", "li"),
    ("• 支持 MP4、M4V、MKV、MOV、AVI、WMV、FLV、WEBM、TS、MTS、M2TS、MPG、MPEG、3GP、RMVB、VOB、OGV、ASF、F4V 等常见视频格式。", "li"),
    ("• 输出格式可选 MP3（兼容性最好）、M4A（AAC）、WAV（无损）或 FLAC（无损）；MP3 / M4A 可在设置中调整音频码率。", "li"),
    ("• 视频输出目录留空时为自动模式：选择文件夹会在同级生成「文件夹名_音频」，选择单个视频会在同级生成「视频音频」。", "li"),
    ("• 如果视频本身没有音轨，转换会失败并提示「该视频没有可用的音轨」，不影响其他文件。", "li"),
    ("重名规则与日志", "h2"),
    ("• 两个功能默认都不覆盖已有文件，遇到重名会自动编号为「歌曲 (1).mp3」或「视频 (1).mp3」等。", "li"),
    ("• 开启覆盖后，同一批次内的重名文件仍会自动编号，避免互相覆盖。", "li"),
    ("• 开启「保留子文件夹结构」时，输出目录内会保持与来源相同的相对目录层级。", "li"),
    ("• 每次转换都会在输出目录生成「转换日志_日期_时间.txt」，记录每个文件的结果与失败原因。", "li"),
    ("常见问题", "h2"),
    ("• 为什么有文件失败？可能是文件损坏、下载不完整，或加密版本尚未被解密组件支持。选中红色条目可在列表下方查看原因，完整记录见输出目录的转换日志。", "li"),
    ("• 转换中可以取消吗？可以。已完成的文件会保留，未完成的临时文件会自动清理，不会破坏原文件。", "li"),
    ("• 为什么 Windows 提示程序未知？程序未购买商业代码签名证书，可能触发 SmartScreen 提示，确认来源后可点击「更多信息 → 仍要运行」。", "li"),
    ("• 软件会联网或上传文件吗？不会。解密与转码都在本机完成，不联网、不上传文件。", "li"),
    ("使用提醒", "h2"),
    ("本工具只做本地格式转换，不提供音视频下载服务，也不绕过付费内容的获取环节。请仅转换您本人合法购买、下载或拥有使用权的音乐与视频文件，并遵守相应软件的服务条款与当地法律。", "note"),
]


HELP_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>使用说明 · 转音频</title>
<style>
  :root {
    --bg: #F5F6F8; --card: #FFFFFF; --text: #14161A; --body: #343941;
    --muted: #6B7280; --soft: #5B6B84; --border: #E7E9ED; --hairline: #EEF0F3;
    --primary: #8B5CF6; --primary-soft: #F1EBFE; --primary-border: #D5C4FC;
    --primary-fg: #6D4BC5; --tip-bg: #F1EBFE; --shadow: 0 12px 34px rgba(20,22,26,.06);
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #17181B; --card: #1E2024; --text: #F3F4F6; --body: #D1D5DB;
      --muted: #9CA3AF; --soft: #9CA3AF; --border: #2C3037; --hairline: #2C3037;
      --primary: #A78BFA; --primary-soft: #2F2356; --primary-border: #4C3A8A;
      --primary-fg: #C4B5FD; --tip-bg: #2A2146; --shadow: 0 12px 34px rgba(0,0,0,.28);
    }
  }
  * { box-sizing: border-box; }
  html { -webkit-text-size-adjust: 100%; }
  body {
    margin: 0; padding: 34px 18px 64px; background: var(--bg); color: var(--text);
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Segoe UI", system-ui, sans-serif;
    font-size: 14px; line-height: 1.8;
  }
  .page { max-width: 880px; margin: 0 auto; }
  .hero {
    display: flex; align-items: center; gap: 18px; padding: 26px 30px;
    background: var(--card); border: 1px solid var(--border); border-radius: 20px; box-shadow: var(--shadow);
  }
  .logo {
    flex: 0 0 auto; width: 58px; height: 58px; border-radius: 17px;
    display: flex; align-items: center; justify-content: center;
    background: linear-gradient(135deg, #6366F1 0%, #8B5CF6 100%);
    box-shadow: 0 8px 20px rgba(139,92,246,.28);
  }
  .hero h1 { margin: 0; font-size: 27px; line-height: 1.3; letter-spacing: .5px; }
  .hero .subtitle { margin-top: 5px; color: var(--muted); font-size: 13.5px; }
  .badge {
    display: inline-block; margin-left: 8px; padding: 2px 10px; border-radius: 999px;
    background: var(--primary-soft); color: var(--primary-fg); font-size: 12px; font-weight: 700;
    vertical-align: 3px;
  }
  .tip {
    margin-top: 16px; padding: 12px 18px; border-radius: 14px;
    background: var(--tip-bg); border: 1px solid var(--primary-border);
    color: var(--primary-fg); font-size: 13px;
  }
  .card {
    margin-top: 18px; padding: 24px 30px 22px; background: var(--card);
    border: 1px solid var(--border); border-radius: 18px; box-shadow: var(--shadow);
  }
  .section-title {
    margin: 0 0 14px; padding-bottom: 11px; border-bottom: 1px solid var(--hairline);
    font-size: 19px; line-height: 1.4; letter-spacing: .3px;
  }
  .item { margin: 8px 0; color: var(--body); font-size: 13.5px; line-height: 1.9; }
  .note {
    margin: 12px 0 0; padding: 13px 16px; border-radius: 12px;
    background: var(--bg); color: var(--muted); font-size: 12.5px; line-height: 1.85;
  }
  .footer {
    margin-top: 22px; text-align: center; color: var(--muted); font-size: 12px; line-height: 1.8;
  }
  @media (max-width: 640px) {
    body { padding: 18px 12px 42px; }
    .hero, .card { padding: 20px 18px; border-radius: 16px; }
    .hero h1 { font-size: 23px; }
    .logo { width: 50px; height: 50px; border-radius: 14px; }
  }
  @media print {
    body { padding: 0; background: #fff; }
    .card, .hero { box-shadow: none; break-inside: avoid; }
    .tip { display: none; }
  }
</style>
</head>
<body>
<div class="page">
  <header class="hero">
    <div class="logo" aria-hidden="true">
      <svg width="34" height="34" viewBox="0 0 24 24" fill="none">
        <path d="M9 17.5V6.2l9-2v10.6" stroke="#fff" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>
        <ellipse cx="6.8" cy="17.8" rx="2.4" ry="1.9" fill="#fff"/>
        <ellipse cx="15.8" cy="15.9" rx="2.4" ry="1.9" fill="#fff"/>
      </svg>
    </div>
    <div>
      <h1>使用说明<span class="badge">v__VERSION__</span></h1>
      <div class="subtitle">转音频 · 本地音乐解密转 MP3 与视频提取音频</div>
    </div>
  </header>
  <div class="tip">使用说明已在默认浏览器中打开，可保持本页面开启，同时继续在「转音频」中操作，不会占用或阻塞主窗口。</div>
  __BODY__
  <footer class="footer">转音频 v__VERSION__ · 全程本地处理，不联网、不上传文件</footer>
</div>
</body>
</html>
"""


# ============================================================================
# 帮助、第三方许可与通用弹窗
# ============================================================================

def build_help_html_page() -> str:
    """根据 HELP_GUIDE_BLOCKS 生成自包含的使用说明 HTML 页面。"""
    cards: list[tuple[str, list[tuple[str, str]]]] = []
    current_title: str | None = None
    current_items: list[tuple[str, str]] = []
    for text, tag in HELP_GUIDE_BLOCKS:
        if tag in ("h1", "h2"):
            if current_title is not None:
                cards.append((current_title, current_items))
            current_title = text
            current_items = []
        else:
            current_items.append((text, tag))
    if current_title is not None:
        cards.append((current_title, current_items))

    parts: list[str] = []
    for title, items in cards:
        parts.append('<section class="card">')
        parts.append(f'<h2 class="section-title">{html_escape(title)}</h2>')
        for text, tag in items:
            css = "note" if tag == "note" else "item"
            parts.append(f'<p class="{css}">{html_escape(text)}</p>')
        parts.append("</section>")
    return (
        HELP_HTML_TEMPLATE
        .replace("__VERSION__", html_escape(str(APP_VERSION)))
        .replace("__BODY__", "\n  ".join(parts))
    )


class HelpDialog(tk.Toplevel):
    """独立的使用说明窗口，避免长文案占据设置主界面。"""

    def __init__(self, app: "MusicToMp3App"):
        """创建帮助窗口并展示使用说明内容。"""
        super().__init__(app.root)
        self.withdraw()
        try:
            self.attributes("-alpha", 0.0)
        except tk.TclError:
            pass
        self.app = app
        self.px = app.px
        self.font = app.font
        self._closed = False
        self.title("使用说明")
        self.configure(bg=BG)
        self.transient(app.root)
        self.resizable(True, True)
        self.minsize(self.px(560), self.px(440))
        try:
            ico = resource_dir() / "assets" / "icon.ico"
            if ico.exists() and os.name == "nt":
                self.iconbitmap(default=str(ico))
        except Exception:
            pass
        self._build()
        self._center()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", lambda _e: self._close())
        self.update_idletasks()
        self.deiconify()
        try:
            self.update_idletasks()
            self.attributes("-alpha", 1.0)
        except tk.TclError:
            pass
        self.lift()
        self.focus_set()
        self.after(80, self._activate_grab)

    def _build(self) -> None:
        px = self.px
        font = self.font
        outer = tk.Frame(self, bg=BG)
        outer.pack(fill="both", expand=True, padx=px(20), pady=(px(14), px(12)))
        tk.Label(outer, text="使用说明", bg=BG, fg=TEXT, font=font(20, "bold")).pack(anchor="w")
        tk.Label(
            outer, text="快速了解功能、格式与常见问题", bg=BG, fg=MUTED, font=font(11),
        ).pack(anchor="w", pady=(px(2), px(10)))

        card = RoundedCard(outer, inset=px(10), radius=px(14), fill=CARD, outline=BORDER, auto_height=False)
        card.pack(fill="both", expand=True, pady=(0, px(10)))
        inner = tk.Frame(card.body, bg=CARD)
        inner.pack(fill="both", expand=True, padx=px(4), pady=px(4))
        text = tk.Text(
            inner, wrap="char", bd=0, highlightthickness=0, relief="flat",
            bg=CARD, fg=TEXT_BODY, font=font(11.5),
            padx=px(10), pady=px(8), cursor="arrow",
            selectbackground=PRIMARY_SOFT, selectforeground=TEXT,
        )
        text.tag_configure("h1", font=font(15, "bold"), foreground=TEXT, spacing1=px(2), spacing3=px(6))
        text.tag_configure("h2", font=font(12, "bold"), foreground=TEXT, spacing1=px(14), spacing3=px(6))
        text.tag_configure("li", font=font(11.5), foreground=TEXT_BODY, lmargin1=px(8), lmargin2=px(22), spacing3=px(5))
        text.tag_configure("note", font=font(10.5), foreground=MUTED, spacing1=px(10), spacing3=px(8), lmargin1=px(2), lmargin2=px(2))
        for idx, (block_text, tag) in enumerate(HELP_GUIDE_BLOCKS):
            if idx:
                text.insert("end", "\n", tag)
            text.insert("end", block_text, tag)
        text.configure(state="disabled")
        scroll = ttk.Scrollbar(inner, orient="vertical", command=text.yview, style="Vertical.TScrollbar")
        text.configure(yscrollcommand=scroll.set)
        text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y", padx=(px(4), 0))
        self.text = text

        footer = tk.Frame(outer, bg=BG)
        footer.pack(fill="x")
        PillButton(
            footer, text="查看第三方许可说明", icon="file", variant="outline",
            command=self.app.open_third_party_notices, px=px, font_factory=font,
            font_size=11.5, font_weight="normal", height=36, pad_x=16,
        ).pack(side="left")
        PillButton(
            footer, text="关闭", variant="primary", command=self._close,
            px=px, font_factory=font, font_size=12, font_weight="bold", height=36, pad_x=22,
        ).pack(side="right")

    def _center(self) -> None:
        px = self.px
        left, top, right, bottom = self.app._work_area()
        work_w = (right - left) if right > left else self.winfo_screenwidth()
        work_h = (bottom - top) if bottom > top else self.winfo_screenheight()
        w = min(px(720), max(px(580), work_w - px(28)))
        h = min(px(640), max(px(500), work_h - px(80)))
        x = left + max(0, (work_w - w) // 2)
        y = top + max(0, (work_h - h - px(30)) // 2)
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _activate_grab(self) -> None:
        if self._closed:
            return
        try:
            if self.winfo_exists():
                self.grab_set()
                self.focus_set()
        except tk.TclError:
            pass

    def _close(self) -> None:
        """关闭帮助窗口。"""
        if self._closed:
            return
        self._closed = True
        try:
            self.grab_release()
        except tk.TclError:
            pass
        try:
            if getattr(self.app, "_help_dialog", None) is self:
                self.app._help_dialog = None
        except Exception:
            pass
        try:
            self.destroy()
        except tk.TclError:
            pass


class NoticesDialog(tk.Toplevel):
    """内置第三方许可说明窗口，避免依赖外部编辑器或缺失的文本文件。"""

    _FALLBACK_TEXT = """# 第三方组件与许可说明

“转音频”自身使用 Python 标准库（Tkinter）编写，并随程序分发以下两个独立的第三方可执行组件。它们均未修改，仅作为独立进程被调用。

## 1. Unlock Music CLI (um.exe)

- 版本：v0.2.20（Windows amd64）
- 用途：识别并解密受支持的加密音乐文件，输出原始音频流（必要时写入歌曲标签与封面）。
- 项目主页：https://git.um-react.app/um/cli
- 源代码：https://git.um-react.app/um/cli
- 许可：MIT License
- 许可全文：见 licenses/UNLOCK_MUSIC_LICENSE.txt
- 说明：bin/um.exe 为官方发布压缩包 um-windows-amd64-v0.2.20.zip 中的未修改文件。

## 2. FFmpeg (ffmpeg.exe)

- 版本：8.0.1 essentials build（Windows 64-bit，来自 gyan.dev）
- 用途：将解密后的 FLAC / OGG / M4A / WAV 等音频转码为 MP3，并在 NCM 元数据写入时提供支持。
- 项目主页：https://ffmpeg.org/
- 下载来源：https://www.gyan.dev/ffmpeg/builds/
- 许可：GNU General Public License v3（该构建启用了 GPL 组件，如 libx264 等；本工具仅使用其音频转码与封装功能）
- 许可全文：见 licenses/FFMPEG_LICENSE.txt
- 对应源代码获取方式：https://ffmpeg.org/download.html 或 https://github.com/FFmpeg/FFmpeg/tree/n8.0.1
- 说明：bin/ffmpeg.exe 为上述发行包中的未修改文件。

## 使用提醒

本工具只做本地格式转换，不提供任何音乐下载服务，也不绕过付费内容的获取环节。请仅转换您本人合法购买、下载或拥有使用权的音乐文件，并遵守相应音乐软件的服务条款与所在地法律；请勿传播侵权内容。
"""

    def __init__(self, app: "MusicToMp3App"):
        """创建第三方许可说明窗口。"""
        super().__init__(app.root)
        self.withdraw()
        self.app = app
        self.px = app.px
        self.font = app.font
        self._closed = False
        self.title("第三方许可说明")
        self.configure(bg=BG)
        self.transient(app.root)
        self.resizable(True, True)
        self.minsize(self.px(560), self.px(440))
        try:
            ico = resource_dir() / "assets" / "icon.ico"
            if ico.exists() and os.name == "nt":
                self.iconbitmap(default=str(ico))
        except Exception:
            pass
        self._build()
        self._center()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", lambda _e: self._close())
        self.update_idletasks()
        self.deiconify()
        self.lift()
        self.focus_set()
        self.after(80, self._activate_grab)

    @classmethod
    def _load_notice_text(cls) -> str:
        """从程序目录或资源目录读取 THIRD_PARTY_NOTICES.txt。"""
        for base in (app_dir(), resource_dir()):
            candidate = base / "THIRD_PARTY_NOTICES.txt"
            try:
                if candidate.is_file():
                    text = candidate.read_text(encoding="utf-8-sig").strip()
                    if text:
                        return text
            except Exception:
                continue
        return cls._FALLBACK_TEXT.strip()

    @staticmethod
    def _licenses_dir() -> Path | None:
        for base in (app_dir(), resource_dir()):
            folder = base / "licenses"
            try:
                if folder.is_dir():
                    return folder
            except OSError:
                continue
        return None

    def _build(self) -> None:
        px = self.px
        font = self.font
        outer = tk.Frame(self, bg=BG)
        outer.pack(fill="both", expand=True, padx=px(20), pady=(px(14), px(12)))
        tk.Label(outer, text="第三方许可说明", bg=BG, fg=TEXT, font=font(20, "bold")).pack(anchor="w")
        tk.Label(
            outer, text="随「转音频」分发的第三方组件、许可信息与使用提醒",
            bg=BG, fg=MUTED, font=font(11),
        ).pack(anchor="w", pady=(px(2), px(10)))

        card = RoundedCard(outer, inset=px(10), radius=px(14), fill=CARD, outline=BORDER, auto_height=False)
        card.pack(fill="both", expand=True, pady=(0, px(10)))
        inner = tk.Frame(card.body, bg=CARD)
        inner.pack(fill="both", expand=True, padx=px(4), pady=px(4))
        text = tk.Text(
            inner, wrap="char", bd=0, highlightthickness=0, bg=CARD, fg=TEXT_BODY,
            font=font(11), padx=px(10), pady=px(8), spacing1=px(1), spacing3=px(2),
            selectbackground=PRIMARY_SOFT, selectforeground=TEXT, cursor="arrow",
            relief="flat",
        )
        scroll = ttk.Scrollbar(inner, orient="vertical", command=text.yview, style="Vertical.TScrollbar")
        text.configure(yscrollcommand=scroll.set)
        text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y", padx=(px(4), 0))
        text.tag_configure("h1", font=font(15, "bold"), foreground=TEXT, spacing1=px(2), spacing3=px(6))
        text.tag_configure("h2", font=font(12.5, "bold"), foreground=TEXT, spacing1=px(10), spacing3=px(4))
        text.tag_configure("li", lmargin1=px(4), lmargin2=px(16), spacing3=px(2))
        raw_lines = self._load_notice_text().splitlines()
        skipped_title = False
        for raw_line in raw_lines:
            line = raw_line.replace("`", "").rstrip()
            stripped = line.strip()
            if not stripped:
                text.insert("end", "\n")
            elif stripped.startswith("# "):
                if not skipped_title:
                    skipped_title = True
                    continue
                text.insert("end", stripped[2:].strip() + "\n", "h1")
            elif stripped.startswith("## "):
                text.insert("end", stripped[3:].strip() + "\n", "h2")
            elif stripped.startswith("- "):
                text.insert("end", "• " + stripped[2:].strip() + "\n", "li")
            else:
                text.insert("end", stripped + "\n")
        text.configure(state="disabled")
        self.text = text

        footer = tk.Frame(outer, bg=BG)
        footer.pack(fill="x")
        folder = self._licenses_dir()
        btn_folder = PillButton(
            footer, text="打开 licenses 文件夹", icon="folder", variant="outline",
            command=self._open_licenses_folder, px=px, font_factory=font,
            font_size=11.5, font_weight="normal", height=36, pad_x=16,
            state="normal" if folder is not None else "disabled",
        )
        btn_folder.pack(side="left")
        PillButton(
            footer, text="关闭", variant="primary", command=self._close,
            px=px, font_factory=font, font_size=12, font_weight="bold", height=36, pad_x=22,
        ).pack(side="right")

    def _center(self) -> None:
        px = self.px
        left, top, right, bottom = self.app._work_area()
        work_w = (right - left) if right > left else self.winfo_screenwidth()
        work_h = (bottom - top) if bottom > top else self.winfo_screenheight()
        w = min(px(700), max(px(580), work_w - px(28)))
        h = min(px(620), max(px(500), work_h - px(80)))
        x = left + max(0, (work_w - w) // 2)
        y = top + max(0, (work_h - h - px(30)) // 2)
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _activate_grab(self) -> None:
        if self._closed:
            return
        try:
            if self.winfo_exists():
                self.grab_set()
                self.focus_set()
        except tk.TclError:
            pass

    def _open_licenses_folder(self) -> None:
        folder = self._licenses_dir()
        if folder is None:
            messagebox.showinfo("第三方许可", "未找到 licenses 文件夹。", parent=self)
            return
        try:
            if os.name == "nt":
                os.startfile(str(folder))  # type: ignore[attr-defined]
            else:
                open_in_explorer(folder)
        except Exception as exc:
            messagebox.showinfo("第三方许可", f"无法打开 licenses 文件夹：{exc}", parent=self)

    def _close(self) -> None:
        """关闭第三方许可窗口。"""
        if self._closed:
            return
        self._closed = True
        try:
            self.grab_release()
        except tk.TclError:
            pass
        try:
            if getattr(self.app, "_notices_dialog", None) is self:
                self.app._notices_dialog = None
        except Exception:
            pass
        try:
            self.destroy()
        except tk.TclError:
            pass


class _ThemedModalDialog(tk.Toplevel):
    """主题化模态弹窗基类：隐藏构建、相对父窗口居中，关闭后恢复父窗口输入。"""

    def __init__(
        self, app: "MusicToMp3App", parent: tk.Misc, title: str, *,
        width: float = 600, height: float = 520,
        resizable: bool = False, min_width: float = 0, min_height: float = 0,
    ):
        """创建跟随当前主题的模态对话框基类。"""
        super().__init__(parent)
        self.withdraw()
        try:
            self.attributes("-alpha", 0.0)
        except tk.TclError:
            pass
        self.app = app
        self.px = app.px
        self.font = app.font
        self._parent_window = parent
        self._closed = False
        self._default_size = (width, height)
        self.title(title)
        self.configure(bg=BG)
        try:
            self.transient(parent)
        except tk.TclError:
            pass
        self.resizable(resizable, resizable)
        if min_width and min_height:
            self.minsize(self.px(min_width), self.px(min_height))
        try:
            ico = resource_dir() / "assets" / "icon.ico"
            if ico.exists() and os.name == "nt":
                self.iconbitmap(default=str(ico))
        except Exception:
            pass
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", lambda _e: self._close())

    def _present(self) -> None:
        """居中显示对话框并接管模态抓取。"""
        self.update_idletasks()
        self._center_over_parent()
        self.deiconify()
        self.lift()
        self.focus_set()
        try:
            self.attributes("-alpha", 1.0)
        except tk.TclError:
            pass
        self.after(80, self._activate_grab)

    def _center_over_parent(self) -> None:
        px = self.px
        left, top, right, bottom = self.app._work_area()
        work_w = (right - left) if right > left else self.winfo_screenwidth()
        work_h = (bottom - top) if bottom > top else self.winfo_screenheight()
        w = min(px(self._default_size[0]), max(px(420), work_w - px(28)))
        h = min(px(self._default_size[1]), max(px(360), work_h - px(56)))
        x = y = None
        parent = self._parent_window
        try:
            if parent is not None and parent.winfo_exists() and parent.winfo_viewable():
                pw = int(parent.winfo_width())
                ph = int(parent.winfo_height())
                if pw > 1 and ph > 1:
                    x = int(parent.winfo_rootx()) + (pw - w) // 2
                    y = int(parent.winfo_rooty()) + (ph - h) // 2
        except tk.TclError:
            x = y = None
        if x is None or y is None:
            x = left + max(0, (work_w - w) // 2)
            y = top + max(0, (work_h - h - px(30)) // 2)
        x = min(max(left, int(x)), max(left, int(right) - w))
        y = min(max(top, int(y)), max(top, int(bottom) - h))
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _activate_grab(self) -> None:
        if self._closed:
            return
        try:
            if self.winfo_exists():
                self.grab_set()
                self.focus_set()
        except tk.TclError:
            pass

    def _close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.grab_release()
        except tk.TclError:
            pass
        for attr in ("_donate_dialog", "_feedback_dialog"):
            try:
                if getattr(self.app, attr, None) is self:
                    setattr(self.app, attr, None)
            except Exception:
                pass
        parent = self._parent_window
        try:
            self.destroy()
        except tk.TclError:
            pass
        try:
            if (
                parent is not None and parent is not self.app.root
                and parent.winfo_exists() and isinstance(parent, tk.Toplevel)
            ):
                parent.grab_set()
                parent.focus_set()
        except tk.TclError:
            pass


class DonateDialog(_ThemedModalDialog):
    """打赏作者窗口：自动加载微信与支付宝收款码，未配置时展示感谢与说明。"""

    _QR_GROUPS = (
        ("微信支付", (
            "assets/donate_wechat.png", "donate_wechat.png",
            "assets/微信收款码.png", "微信收款码.png",
        )),
        ("支付宝", (
            "assets/donate_alipay.png", "donate_alipay.png",
            "assets/支付宝收款码.png", "支付宝收款码.png",
        )),
    )
    _QR_CANDIDATES = (
        "assets/donate_qr.png",
        "donate_qr.png",
        "assets/打赏码.png",
        "打赏码.png",
    )

    def __init__(self, app: "MusicToMp3App", parent: tk.Misc):
        """创建打赏作者窗口并加载微信/支付宝收款码。"""
        super().__init__(
            app, parent, "打赏作者", width=560, height=455,
            resizable=True, min_width=500, min_height=410,
        )
        self._qr_photos: list[tk.PhotoImage] = []
        self._build()
        self._present()

    @classmethod
    def _find_in_bases(cls, rels: tuple[str, ...]) -> Path | None:
        for base in (app_dir(), resource_dir()):
            for rel in rels:
                try:
                    candidate = base / rel
                    if candidate.is_file():
                        return candidate
                except OSError:
                    continue
        return None

    @classmethod
    def _find_qr_codes(cls) -> list[tuple[str, Path]]:
        found: list[tuple[str, Path]] = []
        for label, rels in cls._QR_GROUPS:
            path = cls._find_in_bases(rels)
            if path is not None:
                found.append((label, path))
        if found:
            return found
        legacy = cls._find_in_bases(cls._QR_CANDIDATES)
        return [("扫码打赏", legacy)] if legacy is not None else []

    @classmethod
    def _find_qr(cls) -> Path | None:
        codes = cls._find_qr_codes()
        return codes[0][1] if codes else None

    def _build(self) -> None:
        px = self.px
        font = self.font
        outer = tk.Frame(self, bg=BG)
        outer.pack(fill="both", expand=True, padx=px(20), pady=(px(14), px(12)))
        tk.Label(outer, text="打赏作者", bg=BG, fg=TEXT, font=font(20, "bold")).pack(anchor="w")
        tk.Label(
            outer, text="感谢你使用「转音频」", bg=BG, fg=MUTED, font=font(11),
        ).pack(anchor="w", pady=(px(2), px(10)))

        card = RoundedCard(outer, inset=px(12), radius=px(14), fill=CARD, outline=BORDER, auto_height=False)
        card.pack(fill="both", expand=True, pady=(0, px(10)))
        inner = tk.Frame(card.body, bg=CARD)
        inner.pack(fill="both", expand=True, padx=px(20), pady=px(14))

        badge_side = px(66)
        badge = tk.Canvas(inner, width=badge_side, height=badge_side, bg=CARD, highlightthickness=0, bd=0)
        icon_side = px(34)
        try:
            photo = _pill_photo(
                badge, badge_side, badge_side, fill=PRIMARY_SOFT, border="", bg=CARD,
                radius=badge_side / 2.0, border_width=0.0,
                icon="heart", icon_color=SOFT_FG,
                icon_x=(badge_side - icon_side) / 2.0, icon_y=(badge_side - icon_side) / 2.0,
                icon_size=icon_side, icon_stroke=max(2.0, px(2.0)),
            )
            badge._badge_photo = photo
            badge.create_image(0, 0, anchor="nw", image=photo)
        except Exception:
            badge.create_oval(1, 1, badge_side - 1, badge_side - 1, fill=PRIMARY_SOFT, outline="")
            draw_icon(
                badge, "heart", (badge_side - icon_side) / 2.0, (badge_side - icon_side) / 2.0,
                icon_side, SOFT_FG, max(2.0, px(2.0)),
            )
        badge.pack(pady=(px(2), px(10)))
        tk.Label(inner, text="如果「转音频」帮到了你", bg=CARD, fg=TEXT, font=font(15, "bold")).pack()
        tk.Label(
            inner,
            text="欢迎请作者喝杯咖啡，你的支持会让这个小工具持续维护与更新。",
            bg=CARD, fg=TEXT_SOFT, font=font(11.5), justify="center", wraplength=px(420),
        ).pack(pady=(px(6), px(10)))

        qr_codes = self._find_qr_codes()
        loaded_qrs: list[tuple[str, tk.PhotoImage]] = []
        max_side = px(205 if len(qr_codes) > 1 else 240)
        for label, qr_path in qr_codes:
            try:
                photo = tk.PhotoImage(file=str(qr_path))
                largest = max(1, photo.width(), photo.height())
                factor = max(1, int(math.ceil(largest / max(1, max_side))))
                if factor > 1:
                    photo = photo.subsample(factor, factor)
                loaded_qrs.append((label, photo))
            except Exception:
                continue

        if loaded_qrs:
            self._qr_photos = [photo for _label, photo in loaded_qrs]
            if len(loaded_qrs) > 1:
                self._default_size = (660, 600)
                try:
                    self.minsize(px(600), px(540))
                except tk.TclError:
                    pass
            else:
                self._default_size = (560, 575)
            qr_row = tk.Frame(inner, bg=CARD)
            qr_row.pack(pady=(px(2), px(2)))
            for label, photo in loaded_qrs:
                col = tk.Frame(qr_row, bg=CARD)
                col.pack(side="left", padx=px(9))
                holder = tk.Frame(
                    col, bg=CARD, highlightthickness=1,
                    highlightbackground=BORDER, highlightcolor=BORDER, bd=0,
                )
                holder.pack()
                tk.Label(holder, image=photo, bg=CARD, bd=0).pack(padx=px(7), pady=px(7))
                fg = {"微信支付": "#07A85A", "支付宝": "#1677FF"}.get(label, TEXT_SOFT)
                tk.Label(
                    col, text=label, bg=CARD, fg=fg, font=font(11.5, "bold"),
                ).pack(pady=(px(7), 0))
            tk.Label(
                inner, text="扫码打赏，金额随意；感谢你的每一份支持。",
                bg=CARD, fg=MUTED, font=font(10.5),
            ).pack(pady=(px(8), 0))
        else:
            tip_card = RoundedCard(
                inner, inset=px(8), radius=px(12), fill=SURFACE,
                outline=BORDER_SUBTLE, auto_height=True,
            )
            tip_card.pack(fill="x", pady=(px(4), 0))
            tip_body = tk.Frame(tip_card.body, bg=SURFACE)
            tip_body.pack(fill="x", padx=px(10), pady=px(4))
            tk.Label(
                tip_body, text="赞赏心意已收到", bg=SURFACE, fg=TEXT, font=font(12, "bold"),
            ).pack(anchor="w")
            tk.Label(
                tip_body,
                text="当前版本尚未配置收款二维码。你可以把「转音频」分享给有需要的朋友，"
                     "或在「问题反馈」中提出建议——这都是对作者最好的支持。",
                bg=SURFACE, fg=TEXT_SOFT, font=font(10.5), justify="left",
                wraplength=px(410),
            ).pack(anchor="w", pady=(px(4), 0))
            tip_card.sync_height()

        footer = tk.Frame(outer, bg=BG)
        footer.pack(fill="x")
        tk.Label(
            footer, text="打赏完全自愿，不影响任何功能", bg=BG, fg=SUBTLE, font=font(10),
        ).pack(side="left")
        PillButton(
            footer, text="关闭", variant="primary", command=self._close,
            px=px, font_factory=font, font_size=12, font_weight="bold", height=36, pad_x=22,
        ).pack(side="right")


class FeedbackDialog(_ThemedModalDialog):
    """问题反馈窗口：收集反馈内容并生成带系统摘要的文本，支持复制/保存/发送。"""

    _TYPE_OPTIONS = ("其他", "转换失败", "音质或结果异常", "界面与体验", "功能建议")
    _DESC_HINT = "请描述遇到的问题或建议：使用哪个功能、什么文件、点击了什么、出现了什么提示，以及你期望的结果…"

    def __init__(self, app: "MusicToMp3App", parent: tk.Misc):
        """创建问题反馈窗口（类型、描述、联系方式与操作按钮）。"""
        super().__init__(
            app, parent, "问题反馈", width=660, height=620,
            resizable=True, min_width=580, min_height=540,
        )
        self._desc_hint_active = False
        self.tmp_type = tk.StringVar(value=self._TYPE_OPTIONS[0])
        self.tmp_contact = tk.StringVar(value="")
        self._status_after: str | None = None
        self._build()
        self._present()

    def _build(self) -> None:
        px = self.px
        font = self.font
        outer = tk.Frame(self, bg=BG)
        outer.pack(fill="both", expand=True, padx=px(20), pady=(px(14), px(12)))
        tk.Label(outer, text="问题反馈", bg=BG, fg=TEXT, font=font(20, "bold")).pack(anchor="w")
        tk.Label(
            outer, text="告诉我们遇到的问题或改进建议，帮助「转音频」变得更好",
            bg=BG, fg=MUTED, font=font(11),
        ).pack(anchor="w", pady=(px(2), px(10)))

        card = RoundedCard(outer, inset=px(12), radius=px(14), fill=CARD, outline=BORDER, auto_height=False)
        card.pack(fill="both", expand=True, pady=(0, px(8)))
        form = tk.Frame(card.body, bg=CARD)
        form.pack(fill="both", expand=True, padx=px(8), pady=px(2))

        type_row = tk.Frame(form, bg=CARD)
        type_row.pack(fill="x")
        tk.Label(
            type_row, text="问题类型", bg=CARD, fg=TEXT, font=font(11.5, "bold"), width=9, anchor="w",
        ).pack(side="left")
        PillSelect(
            type_row, variable=self.tmp_type, values=list(self._TYPE_OPTIONS),
            px=px, font_factory=font, width=190, height=34,
        ).pack(side="left", padx=(px(4), 0))

        tk.Label(
            form, text="问题描述（必填）", bg=CARD, fg=TEXT, font=font(11.5, "bold"),
        ).pack(anchor="w", pady=(px(12), px(5)))
        desc_card = RoundedCard(
            form, inset=px(8), radius=px(10), fill=FIELD_BG,
            outline=BORDER_STRONG, auto_height=False,
        )
        desc_card.configure(height=px(166))
        desc_card.pack(fill="both", expand=True)
        self.desc_text = tk.Text(
            desc_card.body, wrap="word", bd=0, highlightthickness=0, relief="flat",
            bg=FIELD_BG, fg=MUTED, font=font(11.5), padx=px(2), pady=px(2),
            insertbackground=TEXT, selectbackground=PRIMARY_SOFT, selectforeground=TEXT,
            undo=True,
        )
        self.desc_text.pack(fill="both", expand=True)
        self.desc_text.insert("1.0", self._DESC_HINT)
        self._desc_hint_active = True
        self.desc_text.bind("<FocusIn>", self._on_desc_focus_in)
        self.desc_text.bind("<FocusOut>", self._on_desc_focus_out)

        contact_row = tk.Frame(form, bg=CARD)
        contact_row.pack(fill="x", pady=(px(12), 0))
        tk.Label(
            contact_row, text="联系方式", bg=CARD, fg=TEXT, font=font(11.5, "bold"), width=9, anchor="w",
        ).pack(side="left")
        RoundedEntry(
            contact_row, textvariable=self.tmp_contact, px=px, font_factory=font,
            placeholder="邮箱 / 微信 / QQ（可选，方便作者回复你）",
        ).pack(side="left", fill="x", expand=True, padx=(px(4), 0))

        tk.Label(
            form,
            text="发送或复制时会自动附带系统版本、当前功能与设置摘要，不包含文件名、路径或文件内容。",
            bg=CARD, fg=MUTED, font=font(10), anchor="w", justify="left",
        ).pack(fill="x", pady=(px(8), 0))

        self.status_label = tk.Label(
            outer, text="", bg=BG, fg=MUTED, font=font(10.5), anchor="w", justify="left",
        )
        self.status_label.pack(fill="x", pady=(0, px(6)))
        outer.bind(
            "<Configure>",
            lambda e: self.status_label.configure(wraplength=max(px(200), int(e.width) - px(4))),
            add="+",
        )

        footer = tk.Frame(outer, bg=BG)
        footer.pack(fill="x")
        send_target = str(FEEDBACK_EMAIL or "").strip()
        feedback_url = str(FEEDBACK_URL or "").strip()
        if send_target:
            PillButton(
                footer, text="发送邮件", variant="primary", command=self._send_email,
                px=px, font_factory=font, font_size=11.5, font_weight="bold", height=36, pad_x=16,
            ).pack(side="left", padx=(0, px(8)))
        elif feedback_url:
            PillButton(
                footer, text="打开反馈页面", variant="primary", command=self._open_feedback_url,
                px=px, font_factory=font, font_size=11.5, font_weight="bold", height=36, pad_x=16,
            ).pack(side="left", padx=(0, px(8)))
        PillButton(
            footer, text="复制反馈信息", variant="primary" if not (send_target or feedback_url) else "outline",
            command=self._copy_feedback,
            px=px, font_factory=font, font_size=11.5, font_weight="normal", height=36, pad_x=16,
        ).pack(side="left", padx=(0, px(8)))
        PillButton(
            footer, text="保存为文件", icon="file", variant="outline", command=self._save_feedback,
            px=px, font_factory=font, font_size=11.5, font_weight="normal", height=36, pad_x=14,
        ).pack(side="left")
        PillButton(
            footer, text="关闭", variant="outline", command=self._close,
            px=px, font_factory=font, font_size=11.5, font_weight="normal", height=36, pad_x=16,
        ).pack(side="right")

    def _on_desc_focus_in(self, _event=None) -> None:
        if self._desc_hint_active:
            self._desc_hint_active = False
            self.desc_text.delete("1.0", "end")
            self.desc_text.configure(fg=TEXT)

    def _on_desc_focus_out(self, _event=None) -> None:
        if not self.desc_text.get("1.0", "end-1c").strip():
            self._desc_hint_active = True
            self.desc_text.delete("1.0", "end")
            self.desc_text.insert("1.0", self._DESC_HINT)
            self.desc_text.configure(fg=MUTED)

    def _description(self) -> str:
        if self._desc_hint_active:
            return ""
        return self.desc_text.get("1.0", "end-1c").strip()

    def _set_status(self, text: str, error: bool = False) -> None:
        if self._status_after is not None:
            try:
                self.after_cancel(self._status_after)
            except tk.TclError:
                pass
            self._status_after = None
        self.status_label.configure(text=text, fg=ERROR if error else SUCCESS)

    def _validate_description(self) -> str | None:
        desc = self._description()
        if not desc:
            self._set_status("请先填写问题描述，再复制或发送反馈。", error=True)
            self.desc_text.focus_set()
            return None
        return desc

    def _system_summary(self) -> str:
        app = self.app
        mode = "视频转音频" if getattr(app, "active_feature", "music") == "video" else "音乐转 MP3"
        try:
            os_name = f"{platform.system()} {platform.release()} ({platform.version()})"
        except Exception:
            os_name = sys.platform
        ffmpeg_path = getattr(app, "ffmpeg_path", None)
        if ffmpeg_path is None:
            ffmpeg_desc = "未找到"
        else:
            try:
                bundled = ffmpeg_path.resolve(strict=False) == (app_dir() / "bin" / "ffmpeg.exe").resolve(strict=False)
            except OSError:
                bundled = False
            ffmpeg_desc = "内置版本" if bundled else "自定义路径"
        if mode == "视频转音频":
            fmt = app.video_format_var.get()
            rate = app.video_bitrate_var.get()
            out_desc = "已自定义" if app.video_output_var.get().strip() else "默认（自动）"
            detail = f"输出格式：{fmt} · 音频码率：{rate}"
        else:
            rate = app.bitrate_var.get()
            out_desc = "已自定义" if app.output_var.get().strip() else "默认（自动）"
            detail = f"MP3 音质：{rate}"
        return "\n".join([
            f"软件版本：{APP_NAME} v{APP_VERSION}",
            f"操作系统：{os_name}",
            f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"当前功能：{mode}",
            detail,
            f"输出目录：{out_desc}",
            f"FFmpeg：{ffmpeg_desc}",
            f"界面主题：{app.theme}",
        ])

    def _build_feedback_text(self, desc: str) -> str:
        contact = self.tmp_contact.get().strip() or "未填写"
        return (
            f"【{APP_NAME} 问题反馈】\n"
            f"问题类型：{self.tmp_type.get()}\n"
            f"问题描述：\n{desc}\n\n"
            f"联系方式：{contact}\n\n"
            f"—— 系统信息（自动生成）——\n"
            f"{self._system_summary()}\n"
        )

    def _copy_feedback(self) -> None:
        """把整理好的反馈文本复制到剪贴板。"""
        desc = self._validate_description()
        if desc is None:
            return
        text = self._build_feedback_text(desc)
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.update_idletasks()
            self._set_status("已复制反馈信息，可直接粘贴发送给作者。")
        except tk.TclError as exc:
            self._set_status(f"复制失败：{exc}", error=True)

    def _save_feedback(self) -> None:
        """把反馈文本保存到用户选择的文件。"""
        desc = self._validate_description()
        if desc is None:
            return
        text = self._build_feedback_text(desc)
        try:
            folder = SETTINGS_DIR / "问题反馈"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"反馈_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
            path.write_text(text, encoding="utf-8")
        except Exception as exc:
            self._set_status(f"保存失败：{exc}", error=True)
            return
        self._set_status(f"已保存为：{path}")
        try:
            if messagebox.askyesno("问题反馈", f"反馈信息已保存到：\n{path}\n\n是否打开所在文件夹？", parent=self):
                open_folder(path.parent)
        except tk.TclError:
            pass

    def _send_email(self) -> None:
        """调用系统默认邮件客户端发送反馈邮件。"""
        desc = self._validate_description()
        if desc is None:
            return
        target = str(FEEDBACK_EMAIL or "").strip()
        if not target:
            return
        text = self._build_feedback_text(desc)
        subject = f"{APP_NAME} v{APP_VERSION} 问题反馈 - {self.tmp_type.get()}"
        url = f"mailto:{target}?subject={quote(subject)}&body={quote(text)}"
        try:
            ok = bool(webbrowser.open(url))
            if ok:
                self._set_status("已尝试打开邮件客户端，请在邮件中确认并发送。")
            else:
                self._set_status("未能打开邮件客户端，请改用「复制反馈信息」。", error=True)
        except Exception as exc:
            self._set_status(f"打开邮件客户端失败：{exc}", error=True)

    def _open_feedback_url(self) -> None:
        desc = self._validate_description()
        if desc is None:
            return
        base = str(FEEDBACK_URL or "").strip()
        if not base:
            return
        text = self._build_feedback_text(desc)
        subject = f"{APP_NAME} v{APP_VERSION} 问题反馈 - {self.tmp_type.get()}"
        sep = "&" if "?" in base else "?"
        url = f"{base}{sep}subject={quote(subject)}&body={quote(text)}"
        try:
            ok = webbrowser.open(url, new=2)
            if not ok:
                self._set_status("未能打开反馈页面，请改用「复制反馈信息」。", error=True)
        except Exception as exc:
            self._set_status(f"打开反馈页面失败：{exc}", error=True)

    def _close(self) -> None:
        """关闭问题反馈窗口。"""
        if self._status_after is not None:
            try:
                self.after_cancel(self._status_after)
            except tk.TclError:
                pass
            self._status_after = None
        super()._close()
