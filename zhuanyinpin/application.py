"""程序入口：解析命令行参数、保证单实例并进入 Tk 主循环。"""
from __future__ import annotations

import sys
import tkinter as tk

from .system.integration import _acquire_single_instance, enable_dpi_awareness
from .ui.main_window import MusicToMp3App


def main() -> None:
    """解析命令行参数、保证单实例运行，然后创建并进入 Tk 主循环。"""
    enable_dpi_awareness()
    if not _acquire_single_instance():
        return
    startup: list[str] = []
    preset_output: str | None = None
    auto_start = False
    args = sys.argv[1:]
    idx = 0
    while idx < len(args):
        arg = args[idx]
        if arg == "--output" and idx + 1 < len(args):
            preset_output = args[idx + 1]
            idx += 2
            continue
        if arg == "--start":
            auto_start = True
        elif arg and not arg.startswith("-"):
            startup.append(arg)
        idx += 1

    root = tk.Tk()
    app = MusicToMp3App(root, startup_paths=startup, preset_output=preset_output, auto_start=auto_start)
    root._app = app  # type: ignore[attr-defined]
    root.mainloop()


if __name__ == "__main__":
    main()
