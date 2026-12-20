#!/usr/bin/env python3
"""转音频 —— 程序入口。

应用代码集中在 zhuanyinpin 包中：
    zhuanyinpin/core     音乐 / 视频转换核心
    zhuanyinpin/system   单实例、DPI 与系统托盘
    zhuanyinpin/ui       主题、渲染、控件、窗口与弹窗
    zhuanyinpin/application.py   main() 启动入口

本文件同时导出常用符号，兼容旧脚本的 `import app` 用法。
"""
from zhuanyinpin import *  # noqa: F401,F403
from zhuanyinpin import expose_theme_colors
from zhuanyinpin.application import main

expose_theme_colors(globals())

if __name__ == "__main__":
    main()
