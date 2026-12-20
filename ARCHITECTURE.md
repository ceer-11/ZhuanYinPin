# 转音频 · 代码架构与阅读指南

本文档面向第一次阅读源码或准备二次开发的人，说明包目录结构、模块职责、依赖关系、关键数据流和推荐阅读顺序。程序当前版本为 **v1.0.3**。

## 一、目录结构

根目录的 `app.py` 只保留约 20 行的启动入口；全部应用代码按功能集中在 `zhuanyinpin/` 包中：

```text
转音频/
├─ app.py                         # 极简入口 + 兼容符号导出
├─ zhuanyinpin/
│  ├─ __init__.py                 # 包统一导出（旧脚本 import app 仍可用）
│  ├─ application.py              # main()：命令行参数、单实例、启动主窗口
│  ├─ config.py                   # 运行环境常量、路径、反馈邮箱、设置读写
│  ├─ theme.py                    # 主题配色、颜色工具、跨模块主题同步
│  ├─ core/
│  │  ├─ converter.py             # 音乐转 MP3 核心（不依赖 Tkinter）
│  │  └─ video_converter.py       # 视频转音频核心（不依赖 Tkinter）
│  ├─ system/
│  │  ├─ integration.py           # 单实例互斥体、唤醒事件、DPI、资源管理器
│  │  └─ tray.py                  # SystemTray 系统托盘
│  └─ ui/
│     ├─ rendering.py             # 矢量绘制、抗锯齿位图、PNG 编码与缓存
│     ├─ widgets.py               # 圆角卡片、按钮、下拉框、输入框等基础控件
│     ├─ settings_dialog.py       # SettingsDialog 设置窗口
│     ├─ dialogs.py               # 帮助页、第三方许可、打赏与反馈弹窗
│     ├─ video_panel.py           # VideoPanel 视频转音频页面
│     └─ main_window.py           # MusicToMp3App 主窗口控制器
├─ build.ps1                      # PyInstaller 单文件 EXE 打包脚本
├─ installer/                     # Inno Setup 安装包脚本
├─ assets/                        # 应用图标与界面 Logo
├─ bin/                           # ffmpeg.exe / um.exe
└─ .vscode/                       # VS Code 调试、任务与环境初始化配置
```

## 二、模块依赖关系

```text
zhuanyinpin/core/converter.py / video_converter.py      （纯逻辑，不依赖界面）
        ↑
config.py        →  theme.py
        ↑              ↑
system/integration.py   ui/rendering.py
        ↑              ↑
        └────── ui/widgets.py ──────┐
                  ↑                │
        ui/settings_dialog.py      │
        ui/dialogs.py              │
        ui/video_panel.py          │
                  ↑                │
        ui/main_window.py  ←───────┘
                  ↑
        application.py  ←  app.py（根目录极简入口）
        system/tray.py（独立）
```

- 依赖单向，没有循环导入。
- 主题同步：`theme.expose_theme_colors(globals())` 会把各界面模块的全局字典登记到主题模块；`apply_theme()` 切换配色后，会同时更新 `main_window`、`widgets`、`settings_dialog`、`dialogs`、`video_panel` 以及包命名空间中的颜色变量，并执行 `PillButton.refresh_palettes` 等刷新钩子。
- 主题相关默认参数（如 `fill: str = CARD`）与拆分前行为一致，在模块导入时绑定初始浅色主题；需要随主题变化的控件均由运行时传参或重绘逻辑读取当前颜色。
- 兼容性：根目录 `app.py` 通过 `from zhuanyinpin import *` 重新导出常用符号，`zhuanyinpin/__init__.py` 也从各子模块统一导出，因此 `import app` 或 `import zhuanyinpin` 的旧脚本仍可正常使用。

## 三、推荐阅读顺序

1. **两个核心模块**（不涉及界面，逻辑最清晰）
   - `zhuanyinpin/core/converter.py` 模块头部的流程图 → `TaskItem` / `ConvertOptions` / `ConvertResult` → `ConverterEngine.convert_batch()` → `_do_process()` → `_decrypt()` / `_transcode()`。
   - `zhuanyinpin/core/video_converter.py` 模块头部流程图 → `VideoConvertOptions` → `VideoConverterEngine.convert_batch()` → `_ffmpeg_args()`。
2. **底层支撑**
   - `config.py`：环境常量与设置文件读写。
   - `theme.py`：主题配色表、颜色计算与 `apply_theme()`。
   - `system/integration.py`：单实例、DPI 感知与文件管理器。
   - `ui/rendering.py`：`_render_pill_pixels()`、`_icon_alpha_mask()`、`_pill_photo()` 等抗锯齿渲染工具。
3. **界面组件**
   - `ui/widgets.py`：基础控件。
   - `ui/settings_dialog.py` 与 `ui/dialogs.py`：设置窗口与各类弹窗。
   - `system/tray.py`：系统托盘。
4. **页面与控制层**
   - `ui/video_panel.py`：视频转音频页面。
   - `ui/main_window.py`：`MusicToMp3App`（`__init__` → `_build_ui` → `add_paths` → `start_conversion` → `_poll_events` → `_on_done`）。
   - `application.py`：`main()` 入口；根目录 `app.py` 只调用 `main()`。

## 四、启动流程

```text
app.py
 └─ zhuanyinpin.application.main()
      ├─ enable_dpi_awareness()                system/integration.py
      ├─ _acquire_single_instance()            Windows 命名互斥体；已有实例则唤醒后退出
      ├─ 解析命令行参数                         [路径...] [--output 目录] [--start]
      └─ MusicToMp3App(root)                   ui/main_window.py
           ├─ load_settings()                  读取 %APPDATA%\MusicToMP3\settings.json
           ├─ apply_theme()                    解析主题并同步到所有已注册模块
           ├─ _configure_styles() / _build_ui() / _bind_events()
           ├─ _poll_events()                   每 60ms 消费后台线程事件队列
           ├─ _poll_tray_events()              每 120ms 处理托盘事件与单实例唤醒事件
           └─ root.mainloop()
```

## 五、音乐转 MP3 数据流

```text
用户选择文件/文件夹或拖拽
        ↓
MusicToMp3App.add_paths()                        （ui/main_window.py）
        ↓ 调用 converter.scan_paths() 去重、过滤
self.items: dict[index, TaskItem]  →  列表表格显示
        ↓ 点击开始
_validate_before_start() 检查列表、输出目录、ffmpeg.exe、um.exe
        ↓
start_conversion()
 ├─ 后台线程 ConverterEngine.convert_batch()      （core/converter.py）
 │    ├─ 线程池并行 convert_one()
 │    │    ├─ mp3       直接复制
 │    │    ├─ encrypted  _decrypt() → um.exe → 必要时 _transcode()
 │    │    └─ audio     _transcode() → ffmpeg.exe
 │    └─ 回调写入 self._event_queue
 └─ 主线程 _poll_events() 消费队列
      ├─ item     更新单行状态
      ├─ progress 更新进度条与统计
      ├─ log      追加转换日志
      └─ done     写日志文件、显示摘要
```

- 线程安全约定：后台线程**只**调用回调把消息放进 `queue.Queue`，所有 Tk 控件更新都在主线程 `_poll_events()` 中完成。
- 失败保护：`ConverterEngine._publish()` 先把结果写入临时 `.part` 文件，成功后 `os.replace` 替换目标文件。

## 六、视频转音频数据流

与音乐流程结构一致，独立封装在 `zhuanyinpin/ui/video_panel.py` 的 `VideoPanel` 中：

```text
VideoPanel.add_paths() → core.video_converter.scan_video_paths()
VideoPanel.start_conversion() → VideoConverterEngine.convert_batch()
VideoPanel.poll_events()（由主应用 _poll_events 统一驱动）
```

视频页面与音乐页面共享 `MusicToMp3App` 持有的设置、主题、FFmpeg 路径与关闭/托盘逻辑。

## 七、设置存储

- 位置：`%APPDATA%\MusicToMP3\settings.json`
- 读写：`zhuanyinpin/config.py` 中的 `load_settings()` / `save_settings()`，采用“临时文件 + `os.replace`”防止写坏。
- 主要字段：输出目录、码率、目录结构、覆盖策略、视频格式、主题与自定义颜色、字体与字号、托盘关闭行为、退出确认、侧边栏状态与宽度、外部工具路径等。
- 旧配置迁移：`close_action_default_exit_v1`（默认退出程序）、`theme_follow_default_v2`（旧默认浅色迁移为跟随系统）。

## 八、界面渲染要点

- 不使用 Pillow 或第三方 UI 库；圆角、描边、图标全部由标准库 `zlib`/`struct` 生成 PNG 位图后交给 `tk.PhotoImage`。
- `ui/rendering.py` 的 `_render_pill_pixels()` 使用解析距离场实现胶囊/圆角矩形抗锯齿，并缓存到 `_PILL_PHOTO_CACHE`。
- `ui/rendering.py` 的 `_icon_alpha_mask()` 把线性图标栅格化为覆盖率蒙版；对勾 `check` 使用解析距离场，心形 `heart` 与气泡 `message` 使用 8× 超采样。
- 侧边栏拖动调宽时先抓取位图快照再逐帧重绘，避免实时重排 Tk 控件造成卡顿。

## 九、构建与安装包

```powershell
# 1) 语法检查（包内全部模块 + 根目录入口）
python -m compileall -q zhuanyinpin app.py

# 2) 打包单文件 EXE
.\build.ps1

# 3) 打包安装包（需要 Inno Setup 6 的 ISCC.exe）
.\installer\build_installer.ps1
```

PyInstaller 以根目录 `app.py` 为入口，构建脚本通过 `--collect-submodules zhuanyinpin` 收集整个包。版本号需要同步修改：`zhuanyinpin/core/converter.py` 的 `APP_VERSION`、`build/version_info.txt`、`installer/转音频.iss`、`README.md`。

## 十、二次开发建议

- 修改转换逻辑时只改 `zhuanyinpin/core/converter.py` 与 `video_converter.py`，它们不依赖 Tkinter，便于单独写脚本验证。
- 修改配色只改 `zhuanyinpin/theme.py`；新增界面模块时在导入主题后调用 `expose_theme_colors(globals())`，即可自动跟随主题切换。
- 新增界面控件时遵循现有模式：Canvas 绘制 + `ui/rendering._pill_photo()` 抗锯齿位图 + 主题全局颜色变量，确保浅色/深色/自定义主题都正确。
- 修改 `ui/main_window.py` 的 `_save_settings()` 时同步检查 `__init__` 中的读取与校验逻辑，以及 `config.py` 中的默认值。
- 任何后台线程不要直接触碰 Tk 控件，统一通过事件队列交回主线程。
- 根目录 `app.py` 保持极简，只做启动入口和兼容导出；新功能请放入 `zhuanyinpin/` 对应子包。