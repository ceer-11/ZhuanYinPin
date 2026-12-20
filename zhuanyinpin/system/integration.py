"""单实例控制、DPI 感知与系统文件管理器集成。"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import subprocess
import sys
from pathlib import Path

from ..core.converter import APP_NAME

# 单实例控制：同一用户会话内只允许运行一个「转音频」进程。
SINGLE_INSTANCE_MUTEX = "Local\\ZhuanYinPin_SingleInstance_v1"
SINGLE_INSTANCE_SHOW_EVENT = "Local\\ZhuanYinPin_ShowMainWindow_v1"
_SINGLE_INSTANCE_MUTEX_HANDLE = None


# ----------------------------------------------------------------------------
# 单实例与系统集成（互斥体、唤醒事件、资源管理器、DPI）
# ----------------------------------------------------------------------------

def _bring_existing_window_to_front() -> None:
    """在已有实例窗口被隐藏时，尝试把它恢复到前台。"""
    if os.name != "nt":
        return
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        find_window = user32.FindWindowW
        find_window.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        find_window.restype = wintypes.HWND
        show_window = user32.ShowWindow
        show_window.argtypes = [wintypes.HWND, ctypes.c_int]
        show_window.restype = wintypes.BOOL
        set_foreground = user32.SetForegroundWindow
        set_foreground.argtypes = [wintypes.HWND]
        set_foreground.restype = wintypes.BOOL
        hwnd = find_window(None, APP_NAME)
        if hwnd:
            show_window(hwnd, 9)  # SW_RESTORE
            set_foreground(hwnd)
    except Exception:
        pass


def _acquire_single_instance() -> bool:
    """获取单实例互斥体；已有实例时通知其显示主窗口并返回 False。"""
    global _SINGLE_INSTANCE_MUTEX_HANDLE
    if os.name != "nt":
        return True
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create_mutex = kernel32.CreateMutexW
        create_mutex.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        create_mutex.restype = wintypes.HANDLE
        handle = create_mutex(None, False, SINGLE_INSTANCE_MUTEX)
        if not handle:
            return True  # 互斥体创建失败时不阻止正常启动
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            close_handle = kernel32.CloseHandle
            close_handle.argtypes = [wintypes.HANDLE]
            close_handle.restype = wintypes.BOOL
            close_handle(handle)
            open_event = kernel32.OpenEventW
            open_event.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
            open_event.restype = wintypes.HANDLE
            set_event = kernel32.SetEvent
            set_event.argtypes = [wintypes.HANDLE]
            set_event.restype = wintypes.BOOL
            event = open_event(0x0002, False, SINGLE_INSTANCE_SHOW_EVENT)  # EVENT_MODIFY_STATE
            if event:
                set_event(event)
                close_handle(event)
            _bring_existing_window_to_front()
            return False
        _SINGLE_INSTANCE_MUTEX_HANDLE = handle
        return True
    except Exception:
        return True


def _create_show_event_handle():
    """创建命名事件，供第二实例通知本实例从托盘恢复窗口。"""
    if os.name != "nt":
        return None
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create_event = kernel32.CreateEventW
        create_event.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        create_event.restype = wintypes.HANDLE
        handle = create_event(None, False, False, SINGLE_INSTANCE_SHOW_EVENT)
        return handle or None
    except Exception:
        return None


def _consume_show_event(handle) -> bool:
    """非阻塞检查事件是否被触发；触发后清除信号。"""
    if os.name != "nt" or not handle:
        return False
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        wait = kernel32.WaitForSingleObject
        wait.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        wait.restype = wintypes.DWORD
        return wait(handle, 0) == 0
    except Exception:
        return False


def _close_win_handle(handle) -> None:
    """安全关闭 Windows 内核对象句柄。"""
    if os.name != "nt" or not handle:
        return
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        close_handle = kernel32.CloseHandle
        close_handle.argtypes = [wintypes.HANDLE]
        close_handle.restype = wintypes.BOOL
        close_handle(handle)
    except Exception:
        pass


def enable_dpi_awareness() -> None:
    """在 Windows 上声明每显示器 DPI 感知，避免高分屏界面模糊。"""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PER_MONITOR_DPI_AWARE
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def open_in_explorer(path: Path) -> None:
    """在系统文件管理器中定位并选中指定文件或文件夹。"""
    try:
        if os.name == "nt":
            subprocess.Popen(["explorer", "/select,", os.path.normpath(str(path))])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path.parent)])
    except Exception:
        pass


def open_folder(path: Path) -> None:
    """用系统默认方式打开文件夹。"""
    try:
        if os.name == "nt":
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:
        pass
