"""视频转音频页面（VideoPanel）。"""
from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from ..core.converter import APP_NAME, APP_VERSION, _path_key, format_size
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
from ..theme import *
from ..theme import expose_theme_colors

expose_theme_colors(globals())

from .rendering import draw_icon, draw_round_rect
from ..system.integration import open_folder, open_in_explorer
from .widgets import PillButton, RoundedCard, RoundedProgress


# ============================================================================
# 视频转音频页面
# ============================================================================

class VideoPanel(tk.Frame):
    """视频转音频页面：选择视频/文件夹、批量提取音轨为 MP3 / M4A / WAV / FLAC。"""

    HINT_TEXT = "提示：双击列表中的文件可打开所在位置；右键可移除文件；按 Delete 也可移除所选。"

    def __init__(self, parent: tk.Widget, app: "MusicToMp3App"):
        """初始化视频转音频页面：状态、任务表并构建界面。"""
        super().__init__(parent, bg=MAIN_BG)
        self.app = app
        self.px = app.px
        self.font = app.font
        self.items: dict[int, TaskItem] = {}
        self._seen: set[str] = set()
        self._next_index = 0
        self.running = False
        self._cancel_event = threading.Event()
        self._engine: VideoConverterEngine | None = None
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
        self._empty_state = True
        self._build_ui()

    # ------------------------------------------------------------------ 界面构建

    def _build_ui(self) -> None:
        """组装视频转音频页面的来源、列表与操作卡片。"""
        px = self.px
        font = self.font
        self.empty_view = tk.Frame(self, bg=MAIN_BG)
        empty_center = tk.Frame(self.empty_view, bg=MAIN_BG)
        empty_center.place(relx=0.5, rely=0.5, anchor="center")
        tk.Label(
            empty_center, text="视频转音频", bg=MAIN_BG, fg=TEXT, font=font(24, "bold"),
        ).pack()
        tk.Label(
            empty_center, text="提取视频中的音轨，保存为 MP3 / M4A / WAV / FLAC",
            bg=MAIN_BG, fg=MUTED, font=font(11.5),
        ).pack(pady=(px(8), 0))
        empty_btn_row = tk.Frame(empty_center, bg=MAIN_BG)
        empty_btn_row.pack(pady=(px(26), 0))
        self.empty_btn_dir = PillButton(
            empty_btn_row, text="选择文件夹", icon="folder", variant="primary", command=self.choose_folder,
            px=px, font_factory=font, font_size=14, font_weight="bold", height=48, pad_x=28, min_width=172,
        )
        self.empty_btn_dir.pack(side="left")
        self.empty_btn_files = PillButton(
            empty_btn_row, text="选择视频", icon="file", variant="outline", command=self.choose_files,
            px=px, font_factory=font, font_size=14, font_weight="normal", height=48, pad_x=28, min_width=164,
        )
        self.empty_btn_files.pack(side="left", padx=(px(14), 0))

        self.workspace_host = tk.Frame(self, bg=MAIN_BG)
        self.workspace = tk.Frame(self.workspace_host, bg=MAIN_BG)
        self.workspace.grid_columnconfigure(0, weight=1)
        self.workspace.grid_rowconfigure(2, weight=1)
        self.workspace_host.bind(
            "<Configure>",
            lambda e: self.app._layout_centered_workspace(e.widget, self.workspace),
            add="+",
        )
        self.video_heading = tk.Frame(self.workspace, bg=MAIN_BG)
        self.video_heading.grid(row=0, column=0, sticky="ew", pady=(0, px(2)))
        tk.Label(
            self.video_heading, text="视频转音频", bg=MAIN_BG, fg=TEXT,
            font=font(22, "bold"), anchor="w",
        ).pack(fill="x")
        tk.Label(
            self.video_heading, text="提取视频中的音轨，保存为 MP3 / M4A / WAV / FLAC",
            bg=MAIN_BG, fg=MUTED, font=font(11), anchor="w",
        ).pack(fill="x", pady=(px(3), 0))
        self._build_source_card(self.workspace)
        self._build_list_card(self.workspace)
        self._build_action_card(self.workspace)
        self._show_empty_state(True)

    def _show_empty_state(self, empty: bool) -> None:
        self._empty_state = empty
        if empty:
            self.workspace_host.pack_forget()
            if not self.empty_view.winfo_manager():
                self.empty_view.pack(fill="both", expand=True)
        else:
            self.empty_view.pack_forget()
            if not self.workspace_host.winfo_manager():
                self.workspace_host.pack(fill="both", expand=True)
            self.app._layout_centered_workspace(self.workspace_host, self.workspace)

    def _make_card(self, parent: tk.Widget) -> RoundedCard:
        px = self.px
        return RoundedCard(parent, inset=px(11), radius=px(14), fill=CARD, outline=BORDER)

    def _build_source_card(self, parent: tk.Widget) -> None:
        px = self.px
        font = self.font
        card = self._make_card(parent)
        self.source_card = card
        card.grid(row=1, column=0, sticky="ew", pady=(px(8), px(12)))
        inner = tk.Frame(card.body, bg=CARD)
        inner.pack(fill="x", padx=px(8), pady=px(3))

        head = tk.Frame(inner, bg=CARD)
        head.pack(fill="x")
        tk.Label(head, text="添加视频", bg=CARD, fg=TEXT, font=font(14, "bold")).pack(side="left")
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
            btn_row, text="选择视频", icon="file", variant="outline", command=self.choose_files,
            px=px, font_factory=font, font_size=12, font_weight="normal", height=36,
        )
        self.btn_add_files.pack(side="left", padx=(px(8), 0))
        self.btn_clear = PillButton(
            btn_row, text="清空列表", variant="outline", command=self.clear_all,
            px=px, font_factory=font, font_size=11.5, font_weight="normal", height=36, pad_x=13,
        )
        self.btn_clear.pack(side="left", padx=(px(8), 0))
        tk.Label(
            btn_row, text="支持 MP4 / MKV / MOV / AVI / FLV / WEBM 等",
            bg=CARD, fg=SUBTLE, font=font(10.5),
        ).pack(side="right")
        card.sync_height()

    def _build_list_card(self, parent: tk.Widget) -> None:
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

        detail_row = tk.Frame(inner, bg=CARD)
        detail_row.pack(side="bottom", fill="x", pady=(px(6), 0), padx=px(4))
        self.detail_label = tk.Label(
            detail_row, text=self.HINT_TEXT,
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

        empty = tk.Frame(tree_wrap, bg=CARD)
        self.empty_label = empty
        icon_size = px(56)
        icon = tk.Canvas(empty, width=icon_size, height=icon_size, bg=CARD, highlightthickness=0, bd=0)
        icon.pack()
        draw_round_rect(icon, 0, 0, icon_size, icon_size, icon_size / 2.0, fill=PRIMARY_SOFT, outline="")
        note_size = px(26)
        draw_icon(icon, "video", (icon_size - note_size) / 2.0, (icon_size - note_size) / 2.0,
                  note_size, PRIMARY, max(1.6, px(1.7)))
        tk.Label(empty, text="列表还是空的", bg=CARD, fg=TEXT_BODY, font=font(13, "bold")).pack(pady=(px(10), 0))
        tk.Label(
            empty, text="点击上方「选择文件夹」或「选择视频」开始，支持一次添加多个文件",
            bg=CARD, fg=SUBTLE, font=font(10.5),
        ).pack(pady=(px(3), 0))
        empty.place(relx=0.5, rely=0.47, anchor="center")
        empty.lift()

        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Double-1>", self._on_tree_double_click)
        self.tree.bind("<Button-3>", self._on_tree_right_click)
        self.tree.bind("<Delete>", lambda _e: self.remove_selected())

    def _build_action_card(self, parent: tk.Widget) -> None:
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
            left, text="请选择要转换的视频文件或文件夹", bg=CARD, fg=MUTED, font=font(11), anchor="w",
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

    # ------------------------------------------------------------------ 输出目录

    def _suggest_output(self, first_path: Path) -> Path | None:
        try:
            p = first_path.resolve(strict=False)
            if p.is_dir():
                suggestion = (p.parent / f"{p.name}_音频") if p.name else (p / "视频音频")
            else:
                suggestion = p.parent / "视频音频"
            return suggestion
        except Exception:
            return None

    def _set_auto_output(self, first_path: Path) -> None:
        self._auto_output = self._suggest_output(first_path)
        self._update_open_button()

    def _current_output_dir(self) -> Path | None:
        text = self.app.video_output_var.get().strip().strip('"')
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

    def _update_open_button(self) -> None:
        if self.running:
            self.btn_open.configure(state="disabled")
            return
        out = self._current_output_dir()
        try:
            ok = bool(out and out.is_dir())
        except OSError:
            ok = False
        self.btn_open.configure(state="normal" if ok else "disabled")

    def on_settings_changed(self) -> None:
        if not self.app.video_output_var.get().strip():
            if self._auto_source is not None:
                self._auto_output = self._suggest_output(self._auto_source)
            elif self._auto_output is None and self.items:
                first = next(iter(self.items.values()))
                self._auto_output = self._suggest_output(first.path)
        self._update_open_button()

    def open_output_dir(self) -> None:
        out = self._current_output_dir()
        if out and out.is_dir():
            open_folder(out)
        else:
            messagebox.showinfo("提示", "输出目录还不存在，完成转换后会自动创建。", parent=self.app.root)

    def _on_output_changed(self) -> None:
        if not self.app.video_output_var.get().strip():
            if self._auto_source is not None:
                self._auto_output = self._suggest_output(self._auto_source)
            elif self._auto_output is None and self.items:
                first = next(iter(self.items.values()))
                self._auto_output = self._suggest_output(first.path)
        self._update_open_button()

    # ------------------------------------------------------------------ 选择输入

    def choose_folder(self) -> None:
        """选择视频文件夹并加入视频任务列表。"""
        if self.running:
            return
        folder = filedialog.askdirectory(
            parent=self.app.root, title="选择视频文件夹", initialdir=self.app._initial_input_dir(), mustexist=True,
        )
        if folder:
            self.app.settings["last_input_dir"] = folder
            self.add_paths([folder])

    def choose_files(self) -> None:
        """选择视频文件并加入视频任务列表。"""
        if self.running:
            return
        patterns = " ".join(f"*{s}" for s in VIDEO_SUFFIXES)
        files = filedialog.askopenfilenames(
            parent=self.app.root, title="选择视频文件", initialdir=self.app._initial_input_dir(),
            filetypes=[("支持的视频格式", patterns), ("所有文件", "*.*")],
        )
        if files:
            self.app.settings["last_input_dir"] = str(Path(files[0]).parent)
            self.add_paths(list(files))

    def add_paths(self, paths: list[str]) -> None:
        """扫描拖入/选择的路径，去重后把支持的视频加入列表。"""
        if self.running or not paths:
            return
        output_text = self.app.video_output_var.get().strip().strip('"')
        exclude: list[str] = []
        if output_text:
            exclude.append(os.path.expandvars(os.path.expanduser(output_text)))
        self.app.root.configure(cursor="watch")
        self.app.root.update_idletasks()
        try:
            candidates, stats = scan_video_paths(paths, exclude_dirs=exclude)
        finally:
            self.app.root.configure(cursor="")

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
            if not self.app.video_output_var.get().strip():
                self._set_auto_output(self._auto_source)
            self._update_counts()
            msg = f"已添加 {len(added_items)} 个视频"
            if duplicates:
                msg += f" · 忽略 {duplicates} 个重复项"
            if stats.get("unsupported"):
                msg += f" · 忽略 {stats['unsupported']} 个不支持的文件"
            if stats.get("missing"):
                msg += f" · {stats['missing']} 个路径不存在"
            self.toast(msg)
        else:
            self._update_counts()
            if duplicates and not stats.get("unsupported") and not stats.get("missing"):
                messagebox.showinfo("提示", "所选视频已经在待转换列表中。", parent=self.app.root)
            else:
                detail = []
                if stats.get("unsupported"):
                    detail.append(f"{stats['unsupported']} 个文件格式不受支持")
                if stats.get("missing"):
                    detail.append(f"{stats['missing']} 个路径不存在")
                if stats.get("errors"):
                    detail.append(f"{stats['errors']} 个子文件夹无法读取")
                tip = "；".join(detail) if detail else "没有发现可转换的视频文件"
                messagebox.showinfo(
                    "未添加视频",
                    f"{tip}。\n\n支持：MP4、M4V、MKV、MOV、AVI、WMV、FLV、WEBM、TS、MPG、3GP、RMVB 等常见视频格式。",
                    parent=self.app.root,
                )

    def _insert_row(self, item: TaskItem) -> None:
        self.tree.insert(
            "", "end", iid=str(item.index),
            values=self._row_values(item), tags=(self._status_tag(item.status),),
        )

    def _row_values(self, item: TaskItem) -> tuple[str, ...]:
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
        return {
            "等待": "waiting", "处理中": "processing", "已完成": "completed",
            "失败": "failed", "已跳过": "skipped", "已取消": "cancelled",
        }.get(status, "waiting")

    def _update_row(self, item: TaskItem) -> None:
        iid = str(item.index)
        if self.tree.exists(iid):
            self.tree.item(iid, values=self._row_values(item), tags=(self._status_tag(item.status),))

    def _update_counts(self) -> None:
        total = len(self.items)
        if total == 0:
            self.count_label.configure(text="尚未添加文件")
            self.summary_label.configure(text="暂无任务")
            return
        self.count_label.configure(text=f"共 {total} 个视频")
        done = sum(1 for it in self.items.values() if it.status == "已完成")
        self.summary_label.configure(text=f"已完成 {done} / {total}")
        if self.items:
            self._update_open_button()

    def clear_all(self) -> None:
        if self.running:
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
        self.substatus_label.configure(text="请选择要转换的视频文件或文件夹", fg=MUTED)
        self._set_detail(self.HINT_TEXT, MUTED)
        self._update_counts()
        self._update_open_button()
        self._show_empty_state(True)

    def remove_selected(self) -> None:
        if self.running:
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
            self.substatus_label.configure(text="请选择要转换的视频文件或文件夹", fg=MUTED)
            self._show_empty_state(True)
        self._update_counts()
        self._set_detail("已移除所选文件。", MUTED)

    # ------------------------------------------------------------------ 列表事件

    def _on_tree_select(self, _event: tk.Event | None = None) -> None:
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
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        self._on_tree_select()
        menu = tk.Menu(
            self.app.root, tearoff=0, font=self.font(11), bg=FIELD_BG, fg=TEXT_SOFT,
            activebackground=PRIMARY_SOFT, activeforeground=PRIMARY_DARK,
            bd=0, relief="flat", activeborderwidth=0,
        )
        menu.add_command(label="打开源文件所在位置", command=self._open_selected_in_explorer)
        menu.add_command(label="复制源文件路径", command=self._copy_selected_path)
        if not self.running:
            menu.add_separator()
            menu.add_command(label="从列表中移除", command=self.remove_selected)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _selected_item(self) -> TaskItem | None:
        selection = self.tree.selection()
        if not selection:
            return None
        try:
            return self.items.get(int(selection[0]))
        except ValueError:
            return None

    def _open_selected_in_explorer(self) -> None:
        item = self._selected_item()
        if item and item.path.exists():
            open_in_explorer(item.path)

    def _copy_selected_path(self) -> None:
        item = self._selected_item()
        if item:
            self.app.root.clipboard_clear()
            self.app.root.clipboard_append(str(item.path))
            self.toast("已复制源文件路径。")

    # ------------------------------------------------------------------ 提示与详情

    def _set_detail(self, text: str, color: str = MUTED) -> None:
        self.detail_label.configure(text=text, fg=color)

    def toast(self, message: str, color: str = MUTED, timeout_ms: int = 4500) -> None:
        if self.running:
            return
        self.substatus_label.configure(text=message, fg=color)
        if self._toast_after is not None:
            try:
                self.after_cancel(self._toast_after)
            except Exception:
                pass
        self._toast_after = self.after(timeout_ms, self._reset_substatus)

    def _reset_substatus(self) -> None:
        self._toast_after = None
        if self.running:
            return
        if self.items:
            self.substatus_label.configure(text="准备就绪，点击右侧「开始转换」", fg=MUTED)
        else:
            self.substatus_label.configure(text="请选择要转换的视频文件或文件夹", fg=MUTED)

    # ------------------------------------------------------------------ 转换流程

    def _validate_before_start(self) -> tuple[Path, VideoConverterEngine, list[TaskItem]] | None:
        app = self.app
        if not self.items:
            messagebox.showwarning("还没有文件", "请先选择要转换的视频文件或文件夹。", parent=app.root)
            return None

        out_dir = self._current_output_dir()
        if out_dir is None:
            messagebox.showwarning(
                "无法确定输出目录",
                "请打开右上角「设置 → 视频转音频」，检查输出目录设置；\n也可以留空输出目录，让程序自动保存到视频旁边的「视频音频」文件夹。",
                parent=app.root,
            )
            return None
        try:
            out_dir = out_dir.resolve(strict=False)
            if out_dir.exists() and not out_dir.is_dir():
                messagebox.showerror("输出目录无效", f"输出路径不是文件夹：\n{out_dir}", parent=app.root)
                return None
            out_dir.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            messagebox.showerror("无法创建输出目录", f"无法创建输出目录：\n{out_dir}\n\n{exc}", parent=app.root)
            return None

        if app.ffmpeg_path is None or not app.ffmpeg_path.is_file():
            messagebox.showinfo("需要 FFmpeg", "未找到 FFmpeg，请先选择 ffmpeg.exe 的位置。", parent=app.root)
            app.choose_ffmpeg()
            if app.ffmpeg_path is None or not app.ffmpeg_path.is_file():
                return None

        pending = [it for it in self.items.values() if it.status in ("等待", "失败", "已取消", "已跳过")]
        if not pending:
            messagebox.showinfo("已全部完成", "列表中的视频已全部处理完成。\n如需重新转换，可清空列表后重新添加文件。", parent=app.root)
            return None

        engine = VideoConverterEngine(app.ffmpeg_path)
        return out_dir, engine, pending

    def start_conversion(self) -> None:
        """校验参数并在后台线程启动视频音轨提取任务。"""
        if self.running:
            return
        plan = self._validate_before_start()
        if plan is None:
            return
        out_dir, engine, pending = plan
        app = self.app
        if self._toast_after is not None:
            try:
                self.after_cancel(self._toast_after)
            except Exception:
                pass
            self._toast_after = None

        fmt = app.video_format_var.get()
        if fmt not in VIDEO_FORMAT_OPTIONS:
            fmt = DEFAULT_VIDEO_FORMAT
        rate = app.video_bitrate_var.get()
        if rate not in VIDEO_BITRATE_OPTIONS:
            rate = DEFAULT_VIDEO_BITRATE

        self._engine = engine
        self._cancel_event = threading.Event()
        self.running = True
        self._run_counts = {"已完成": 0, "失败": 0, "已跳过": 0, "已取消": 0}
        self._run_total = len(pending)
        self._run_done = 0
        self._run_start_time = time.time()
        self._last_log_path = None
        self._run_log_lines = [
            f"{APP_NAME} v{APP_VERSION} 视频转音频日志",
            f"开始时间：{datetime.now():%Y-%m-%d %H:%M:%S}",
            f"输出目录：{out_dir}",
            f"输出格式：{fmt}",
            f"音频码率：{rate}",
            f"保留子文件夹结构：{'是' if app.video_preserve_var.get() else '否'}",
            f"覆盖同名文件：{'是' if app.video_overwrite_var.get() else '否'}",
            f"本次任务：{len(pending)} 个视频",
            "-" * 60,
        ]

        for item in pending:
            item.status = "等待"
            item.message = ""
            item.detail = ""
            item.output_path = None
            self._update_row(item)

        app._set_inputs_enabled(False)
        self.btn_start.configure(state="disabled")
        self.btn_cancel.configure(state="normal")
        self.btn_open.configure(state="disabled")
        self.progress.configure(maximum=max(1, len(pending)), value=0, fill_color=PRIMARY)
        self.status_label.configure(text=f"正在转换 0/{len(pending)}", fg=TEXT)
        self.substatus_label.configure(text="正在准备转换任务…", fg=MUTED)
        self._set_detail("转换进行中：可随时点击「取消」停止。完成后会在此显示结果与日志位置。", MUTED)
        self._update_counts()
        app._save_settings()

        options = VideoConvertOptions(
            format_label=fmt,
            bitrate_label=rate,
            preserve_structure=bool(app.video_preserve_var.get()),
            overwrite=bool(app.video_overwrite_var.get()),
        )

        def runner() -> None:
            try:
                counts = engine.convert_batch(
                    pending, out_dir, options, self._cancel_event,
                    on_item_update=lambda *args: self._event_queue.put(("item", args)),
                    on_progress=lambda *args: self._event_queue.put(("progress", args)),
                    on_log=lambda text: self._event_queue.put(("log", text)),
                )
            except Exception as exc:
                self._event_queue.put(("fatal", str(exc)))
            else:
                self._event_queue.put(("done", (counts, out_dir)))

        threading.Thread(target=runner, daemon=True, name="v2a-coordinator").start()

    def cancel_conversion(self) -> None:
        """请求取消当前视频转换并终止外部进程。"""
        if not self.running or self._cancel_event.is_set():
            return
        self._cancel_event.set()
        self.btn_cancel.configure(state="disabled")
        self.status_label.configure(text="正在取消…", fg=WARN)
        self.substatus_label.configure(text="正在停止当前任务并清理临时文件，请稍候…", fg=WARN)
        if self._engine is not None:
            self._engine.cancel_running()

    def poll_events(self) -> None:
        """主线程定时消费视频转换事件队列并刷新界面。"""
        processed = 0
        while processed < 500:
            try:
                kind, payload = self._event_queue.get_nowait()
            except queue.Empty:
                break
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
                self.app._log_ui_error()

    def _on_item_event(self, idx: int, status: str, message: str, output_path: Path | None, detail: str) -> None:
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
        self._run_log_lines.append(f"[{datetime.now():%H:%M:%S}] {text}")

    def _write_log(self, out_dir: Path, summary_line: str) -> Path | None:
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            log_path = out_dir / f"视频转音频日志_{datetime.now():%Y%m%d_%H%M%S}.txt"
            lines = list(self._run_log_lines)
            lines += ["-" * 60, summary_line]
            log_path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
            return log_path
        except Exception:
            return None

    def _on_done(self, counts: dict[str, int], out_dir: Path) -> None:
        """视频转换结束后的收尾：恢复控件、写日志并显示摘要。"""
        self.running = False
        self._run_counts = dict(counts)
        elapsed = max(0.0, time.time() - self._run_start_time)
        success = counts.get("已完成", 0)
        failed = counts.get("失败", 0)
        skipped = counts.get("已跳过", 0)
        cancelled = counts.get("已取消", 0)
        total = success + failed + skipped + cancelled
        was_cancelled = self._cancel_event.is_set() and cancelled > 0

        self.app._set_inputs_enabled(True)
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
                detail = f"有 {failed} 个视频转换失败。选中列表中红色条目可查看失败原因。"
                if log_path:
                    detail += f"  日志：{log_path}"
                self._set_detail(detail, ERROR)
                if not self.app._hidden_to_tray:
                    extra = f"\n\n完整日志：{log_path}" if log_path else ""
                    messagebox.showwarning(
                        "部分视频转换失败",
                        f"转换结束：成功 {success} 个，失败 {failed} 个。\n\n选中列表中标红的条目可查看失败原因。{extra}",
                        parent=self.app.root,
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
        self.app._save_settings()
        self.app._after_conversion_finished("视频", counts, out_dir, was_cancelled)

    def _on_fatal(self, message: str) -> None:
        self.running = False
        self._engine = None
        self.app._set_inputs_enabled(True)
        self.btn_start.configure(state="normal")
        self.btn_cancel.configure(state="disabled")
        self.status_label.configure(text="转换任务异常终止", fg=ERROR)
        self.substatus_label.configure(text="请查看错误提示后重试", fg=ERROR)
        self.progress.configure(fill_color=ERROR)
        self._on_output_changed()
        if not self.app._hidden_to_tray:
            messagebox.showerror("转换任务异常", f"转换任务意外终止：\n\n{message}", parent=self.app.root)
