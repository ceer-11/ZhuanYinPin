"""Windows 原生文件拖放：把窗口注册为拖放目标，并把拖入的路径交给 Tk 主循环处理。

Tk 本身不提供文件拖放，这里用 Win32 的 DragAcceptFiles + WM_DROPFILES 实现：
- 给窗口（Tk 窗口与其外层框架窗口）开启 WS_EX_ACCEPTFILES，资源管理器才允许拖入；
- 用两个线程级钩子捕获 WM_DROPFILES：WH_GETMESSAGE 负责投递（PostMessage）方式，
  WH_CALLWNDPROC 负责发送（SendMessage）方式，资源管理器两种都可能使用；
- 路径先放入队列，再由 Tk 定时器在主循环中取走并回调业务代码。

不子类化窗口过程：Tk 的窗口过程在回调内部被调用时会与 ctypes 的线程状态冲突而终止进程，
钩子方式既能拿到拖放消息，又不会影响 Tk 自身的消息处理。
不引入第三方依赖，PyInstaller 打包无需额外处理。
"""
from __future__ import annotations

import atexit
import ctypes
import time
from ctypes import wintypes
import tkinter as tk

WM_DROPFILES = 0x0233
WH_GETMESSAGE = 3
WH_CALLWNDPROC = 4
_INVALID_INDEX = 0xFFFFFFFF

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_shell32 = ctypes.WinDLL("shell32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_user32.GetParent.restype = wintypes.HWND
_user32.GetParent.argtypes = [wintypes.HWND]
_user32.IsWindow.restype = wintypes.BOOL
_user32.IsWindow.argtypes = [wintypes.HWND]
_user32.SetWindowsHookExW.restype = wintypes.HHOOK
_user32.SetWindowsHookExW.argtypes = [ctypes.c_int, ctypes.c_void_p, wintypes.HINSTANCE, wintypes.DWORD]
_user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
_user32.CallNextHookEx.restype = ctypes.c_ssize_t
_user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]

_kernel32.GetCurrentThreadId.restype = wintypes.DWORD
_kernel32.GetCurrentThreadId.argtypes = []

_shell32.DragAcceptFiles.restype = None
_shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
_shell32.DragQueryFileW.restype = wintypes.UINT
_shell32.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
_shell32.DragFinish.restype = None
_shell32.DragFinish.argtypes = [wintypes.HANDLE]


class _MSG(ctypes.Structure):
    """WH_GETMESSAGE 钩子参数：本次取到的消息。"""

    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", wintypes.POINT),
    ]


class _CWPSTRUCT(ctypes.Structure):
    """WH_CALLWNDPROC 钩子参数：本次窗口过程调用的消息信息。"""

    _fields_ = [
        ("lParam", wintypes.LPARAM),
        ("wParam", wintypes.WPARAM),
        ("message", wintypes.UINT),
        ("hwnd", wintypes.HWND),
    ]


_HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

# 模块级状态：钩子只装一次，窗口与回调可随时更新
_TARGETS: set[int] = set()
_PENDING: list[tuple[int, list[str]]] = []  # (HDROP 句柄, 路径列表)，在主循环中统一释放
_HANDLED: dict[int, float] = {}  # 已读取但尚未释放的句柄，用于同一次拖放去重
_STATE: dict = {
    "get_hook": None, "get_proc": None,
    "call_hook": None, "call_proc": None,
    "widget": None, "on_files": None, "drain_after": None,
}


def _warmup_gil_state() -> None:
    """让当前线程登记一次 GIL 状态。

    钩子回调发生在 Tk 事件循环内部（此时 _tkinter 已释放 GIL），提前登记可避免 ctypes
    回调时新建线程状态，减少与 Tk 内部回调互相干扰的风险。
    """
    try:
        ensure = ctypes.pythonapi.PyGILState_Ensure
        ensure.restype = ctypes.c_int
        ensure.argtypes = []
        release = ctypes.pythonapi.PyGILState_Release
        release.restype = None
        release.argtypes = [ctypes.c_int]
        release(ensure())
    except Exception:
        pass


def _query_dropped_paths(hdrop: int) -> list[str]:
    """从 HDROP 句柄中读取本次拖入的全部路径。"""
    paths: list[str] = []
    count = int(_shell32.DragQueryFileW(hdrop, _INVALID_INDEX, None, 0))
    for index in range(count):
        size = int(_shell32.DragQueryFileW(hdrop, index, None, 0))
        buffer = ctypes.create_unicode_buffer(size + 1)
        _shell32.DragQueryFileW(hdrop, index, buffer, size + 1)
        if buffer.value:
            paths.append(buffer.value)
    return paths


def _is_target_window(hwnd: int) -> bool:
    """判断窗口是否属于已注册拖放的主窗口（含其子控件）。"""
    if not hwnd:
        return False
    current = hwnd
    for _ in range(24):
        if current in _TARGETS:
            return True
        parent = _user32.GetParent(current)
        if not parent or parent == current:
            return False
        current = int(parent)
    return False


def _handle_drop(hwnd: int, hdrop: int) -> list[str] | None:
    """读取一次拖放；同一次拖放可能被多个钩子重复看到，已读过的句柄直接跳过。

    这里只读取不释放：句柄在主循环里统一 DragFinish，去重期间句柄始终有效，
    也不会因为句柄值被系统复用而误判成重复拖放。
    """
    if not hdrop or not _is_target_window(hwnd):
        return None
    if hdrop in _HANDLED:
        return None
    _HANDLED[hdrop] = time.monotonic()
    try:
        paths = _query_dropped_paths(hdrop)
    except Exception:
        paths = []
    _PENDING.append((hdrop, paths))
    return paths or None


def _get_hook_proc(code: int, wparam: int, lparam: int) -> int:
    """WH_GETMESSAGE 钩子：捕获投递方式的拖放消息，其余消息直接放行。"""
    if code >= 0 and lparam:
        try:
            msg = ctypes.cast(lparam, ctypes.POINTER(_MSG)).contents
            if msg.message == WM_DROPFILES:
                _handle_drop(int(msg.hwnd), int(msg.wParam))
        except Exception:
            pass
    return _user32.CallNextHookEx(_STATE["get_hook"], code, wparam, lparam)


def _call_hook_proc(code: int, wparam: int, lparam: int) -> int:
    """WH_CALLWNDPROC 钩子：捕获发送方式的拖放消息，其余消息直接放行。"""
    if code >= 0 and lparam:
        try:
            info = ctypes.cast(lparam, ctypes.POINTER(_CWPSTRUCT)).contents
            if info.message == WM_DROPFILES:
                _handle_drop(int(info.hwnd), int(info.wParam))
        except Exception:
            pass
    return _user32.CallNextHookEx(_STATE["call_hook"], code, wparam, lparam)


def _drain() -> None:
    """在 Tk 主循环中取走拖放队列、回调业务代码并释放 HDROP 句柄。"""
    _STATE["drain_after"] = None
    callback = _STATE["on_files"]
    if _PENDING:
        batches = list(_PENDING)
        _PENDING.clear()
        for hdrop, paths in batches:
            if paths and callback is not None:
                try:
                    callback(paths)
                except Exception:
                    pass
            try:
                _shell32.DragFinish(hdrop)
            except Exception:
                pass
            _HANDLED.pop(hdrop, None)
    widget = _STATE["widget"]
    if widget is not None:
        try:
            _STATE["drain_after"] = widget.after(120, _drain)
        except tk.TclError:
            pass


def _target_hwnds(widget: tk.Misc) -> list[int]:
    """返回需要接收拖放的窗口句柄：Tk 窗口本身与它的外层框架窗口。"""
    try:
        hwnd = widget.winfo_id()
    except tk.TclError:
        return []
    targets: list[int] = []
    for candidate in (hwnd, _user32.GetParent(hwnd)):
        if candidate and candidate not in targets and _user32.IsWindow(candidate):
            targets.append(int(candidate))
    return targets


def _install_hooks() -> bool:
    """安装两个线程级钩子（只装一次）。"""
    if _STATE["get_hook"] and _STATE["call_hook"]:
        return True
    thread_id = _kernel32.GetCurrentThreadId()
    if not _STATE["get_hook"]:
        try:
            proc = _HOOKPROC(_get_hook_proc)
            hook = _user32.SetWindowsHookExW(
                WH_GETMESSAGE, ctypes.cast(proc, ctypes.c_void_p), None, thread_id,
            )
        except Exception:
            hook = None
        if hook:
            _STATE["get_proc"] = proc  # 保持引用，避免钩子过程被回收
            _STATE["get_hook"] = hook
    if not _STATE["call_hook"]:
        try:
            proc = _HOOKPROC(_call_hook_proc)
            hook = _user32.SetWindowsHookExW(
                WH_CALLWNDPROC, ctypes.cast(proc, ctypes.c_void_p), None, thread_id,
            )
        except Exception:
            hook = None
        if hook:
            _STATE["call_proc"] = proc
            _STATE["call_hook"] = hook
    return bool(_STATE["get_hook"] or _STATE["call_hook"])


def install_file_drop(widget: tk.Misc, on_files) -> bool:
    """把窗口注册为文件拖放目标，拖入时在 Tk 主循环中回调 on_files(paths)。

    可重复调用：窗口映射后框架窗口可能变化，会自动补充注册；回调也会更新为最新的 on_files。
    返回是否成功安装钩子；非 Windows 环境或窗口不可用时返回 False，不影响程序运行。
    """
    _warmup_gil_state()
    targets = _target_hwnds(widget)
    if not targets:
        return False

    _STATE["widget"] = widget
    _STATE["on_files"] = on_files
    for hwnd in targets:
        _TARGETS.add(hwnd)
        try:
            _shell32.DragAcceptFiles(hwnd, True)
        except Exception:
            pass

    if not _install_hooks():
        return False
    try:
        atexit.register(uninstall_file_drop)
    except Exception:
        pass

    if _STATE["drain_after"] is None:
        try:
            _STATE["drain_after"] = widget.after(120, _drain)
        except tk.TclError:
            pass
    return True


def uninstall_file_drop() -> None:
    """卸载拖放钩子并清空状态（一般只在程序退出或测试时使用）。"""
    for key_hook, key_proc in (("get_hook", "get_proc"), ("call_hook", "call_proc")):
        hook = _STATE[key_hook]
        if hook:
            try:
                _user32.UnhookWindowsHookEx(hook)
            except Exception:
                pass
        _STATE[key_hook] = None
        _STATE[key_proc] = None
    widget = _STATE["widget"]
    after_id = _STATE["drain_after"]
    if widget is not None and after_id is not None:
        try:
            widget.after_cancel(after_id)
        except tk.TclError:
            pass
    _STATE["drain_after"] = None
    _STATE["widget"] = None
    _STATE["on_files"] = None
    _TARGETS.clear()
    _PENDING.clear()
    _HANDLED.clear()
