"""Windows 系统托盘图标与消息循环。"""
from __future__ import annotations

import ctypes
import os
from pathlib import Path
import threading


# ============================================================================
# 系统托盘
# ============================================================================

class SystemTray:
    """Windows 系统托盘图标：左键显示主窗口，右键菜单可显示或退出程序。"""

    WM_TRAY = 0x8000 + 21
    WM_TRAY_BALLOON = 0x8000 + 22

    def __init__(self, title: str, icon_path: Path | None, events: "queue.Queue[str]"):
        """初始化托盘图标名称、图标路径与事件队列。"""
        self.title = title
        self.icon_path = icon_path
        self._events = events
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._hwnd = None
        self._post_message = None
        self._balloon: tuple[str, str] | None = None
        self.error: Exception | None = None
        self._wndproc = None

    @property
    def running(self) -> bool:
        return bool(self._thread is not None and self._thread.is_alive())

    def start(self) -> bool:
        """启动独立线程创建托盘图标与消息循环。"""
        if os.name != "nt":
            self.error = OSError("系统托盘仅支持 Windows")
            return False
        if self.running:
            return True
        self._ready.clear()
        self.error = None
        self._thread = threading.Thread(target=self._run_win32, name="ZhuanAudioTray", daemon=True)
        self._thread.start()
        self._ready.wait(4.0)
        if self.error is not None or self._hwnd is None:
            self._thread = None
            return False
        return True

    def notify(self, title: str, message: str) -> None:
        """通过托盘气泡显示通知。"""
        hwnd = self._hwnd
        post = self._post_message
        if not hwnd or post is None:
            return
        self._balloon = (str(title), str(message))
        try:
            post(hwnd, self.WM_TRAY_BALLOON, 0, 0)
        except Exception:
            pass

    def stop(self) -> None:
        """结束托盘消息循环并移除托盘图标。"""
        hwnd = self._hwnd
        post = self._post_message
        thread = self._thread
        if hwnd and post is not None:
            try:
                post(hwnd, 0x0010, 0, 0)  # WM_CLOSE
            except Exception:
                pass
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        self._thread = None
        self._hwnd = None
        self._post_message = None

    def _run_win32(self) -> None:
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8),
            ]

        class NOTIFYICONDATAW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("hWnd", wintypes.HWND),
                ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT),
                ("uCallbackMessage", wintypes.UINT),
                ("hIcon", wintypes.HANDLE),
                ("szTip", wintypes.WCHAR * 128),
                ("dwState", wintypes.DWORD),
                ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256),
                ("uVersion", wintypes.UINT),
                ("szInfoTitle", wintypes.WCHAR * 64),
                ("dwInfoFlags", wintypes.DWORD),
                ("guidItem", GUID),
                ("hBalloonIcon", wintypes.HANDLE),
            ]

        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(
            LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
        )

        class WNDCLASSEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.UINT),
                ("style", wintypes.UINT),
                ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HANDLE),
                ("hIcon", wintypes.HANDLE),
                ("hCursor", wintypes.HANDLE),
                ("hbrBackground", wintypes.HANDLE),
                ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR),
                ("hIconSm", wintypes.HANDLE),
            ]

        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = LRESULT
        user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
        user32.RegisterClassExW.restype = ctypes.c_ushort
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HANDLE, wintypes.HANDLE, wintypes.LPVOID,
        ]
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        user32.DestroyWindow.restype = wintypes.BOOL
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.GetMessageW.restype = wintypes.BOOL
        user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.TranslateMessage.restype = wintypes.BOOL
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.DispatchMessageW.restype = LRESULT
        user32.PostQuitMessage.argtypes = [ctypes.c_int]
        user32.PostQuitMessage.restype = None
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.PostMessageW.restype = wintypes.BOOL
        user32.LoadImageW.argtypes = [
            wintypes.HANDLE, wintypes.LPCWSTR, wintypes.UINT,
            ctypes.c_int, ctypes.c_int, wintypes.UINT,
        ]
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.LoadIconW.argtypes = [wintypes.HANDLE, wintypes.LPVOID]
        user32.LoadIconW.restype = wintypes.HANDLE
        user32.DestroyIcon.argtypes = [wintypes.HANDLE]
        user32.DestroyIcon.restype = wintypes.BOOL
        user32.CreatePopupMenu.argtypes = []
        user32.CreatePopupMenu.restype = wintypes.HANDLE
        user32.AppendMenuW.argtypes = [wintypes.HANDLE, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
        user32.AppendMenuW.restype = wintypes.BOOL
        user32.TrackPopupMenu.argtypes = [
            wintypes.HANDLE, wintypes.UINT, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, wintypes.HWND, wintypes.LPVOID,
        ]
        user32.TrackPopupMenu.restype = ctypes.c_int
        user32.DestroyMenu.argtypes = [wintypes.HANDLE]
        user32.DestroyMenu.restype = wintypes.BOOL
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.restype = wintypes.BOOL
        user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        user32.GetCursorPos.restype = wintypes.BOOL
        user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
        user32.RegisterWindowMessageW.restype = wintypes.UINT
        shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
        shell32.Shell_NotifyIconW.restype = wintypes.BOOL
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HANDLE

        self._post_message = user32.PostMessageW
        hicon = None
        nid = NOTIFYICONDATAW()
        hwnd = None
        try:
            hinst = kernel32.GetModuleHandleW(None)
            if self.icon_path is not None:
                try:
                    if self.icon_path.is_file():
                        hicon = user32.LoadImageW(
                            None, str(self.icon_path), 1, 0, 0, 0x0010 | 0x0040,
                        )
                except OSError:
                    hicon = None
            if not hicon:
                hicon = user32.LoadIconW(None, ctypes.c_void_p(32512))

            WM_TRAY = self.WM_TRAY
            WM_TRAY_BALLOON = self.WM_TRAY_BALLOON
            NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
            NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 0x1, 0x2, 0x4, 0x10
            taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")

            def _add_icon() -> bool:
                nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
                nid.hWnd = hwnd
                nid.uID = 1
                nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
                nid.uCallbackMessage = WM_TRAY
                nid.hIcon = hicon
                nid.szTip = self.title[:127]
                return bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))

            def _show_menu() -> None:
                pt = wintypes.POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                menu = user32.CreatePopupMenu()
                if not menu:
                    return
                try:
                    user32.AppendMenuW(menu, 0x0000, 1, "显示主窗口")
                    user32.AppendMenuW(menu, 0x0800, 0, None)  # MF_SEPARATOR
                    user32.AppendMenuW(menu, 0x0000, 2, "退出程序")
                    user32.SetForegroundWindow(hwnd)
                    cmd = user32.TrackPopupMenu(
                        menu, 0x0100 | 0x0002 | 0x0080, pt.x, pt.y, 0, hwnd, None,
                    )
                    if cmd == 1:
                        self._events.put("show")
                    elif cmd == 2:
                        self._events.put("exit")
                    user32.PostMessageW(hwnd, 0, 0, 0)
                finally:
                    user32.DestroyMenu(menu)

            def wnd_proc(h, msg, wparam, lparam):
                try:
                    if msg == WM_TRAY:
                        event = int(lparam) & 0xFFFF
                        if event in (0x0202, 0x0203):  # WM_LBUTTONUP / WM_LBUTTONDBLCLK
                            self._events.put("show")
                        elif event in (0x0205, 0x007B):  # WM_RBUTTONUP / WM_CONTEXTMENU
                            _show_menu()
                        return 0
                    if msg == WM_TRAY_BALLOON:
                        data = self._balloon
                        if data:
                            title, info = data
                            nid.uFlags = NIF_INFO
                            nid.szInfoTitle = title[:63]
                            nid.szInfo = info[:255]
                            nid.dwInfoFlags = 0x1  # NIIF_INFO
                            shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
                        return 0
                    if taskbar_created and msg == taskbar_created and hwnd:
                        _add_icon()
                        return 0
                    if msg == 0x0010:  # WM_CLOSE
                        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
                        user32.DestroyWindow(h)
                        return 0
                    if msg == 0x0002:  # WM_DESTROY
                        user32.PostQuitMessage(0)
                        return 0
                except Exception:
                    pass
                return user32.DefWindowProcW(h, msg, wparam, lparam)

            wndproc_ref = WNDPROC(wnd_proc)
            self._wndproc = wndproc_ref
            class_name = f"ZhuanAudioTrayWindow_{os.getpid()}_{id(self)}"
            wc = WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
            wc.lpfnWndProc = wndproc_ref
            wc.hInstance = hinst
            wc.lpszClassName = class_name
            atom = user32.RegisterClassExW(ctypes.byref(wc))
            if not atom:
                raise OSError("RegisterClassExW 失败")
            hwnd = user32.CreateWindowExW(
                0, class_name, self.title, 0, 0, 0, 0, 0, None, None, hinst, None,
            )
            if not hwnd:
                raise OSError("CreateWindowExW 失败")
            self._hwnd = int(hwnd)
            if not _add_icon():
                raise OSError("无法添加系统托盘图标")
            self._ready.set()

            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:
            self.error = exc
        finally:
            self._ready.set()
            if hicon:
                try:
                    user32.DestroyIcon(hicon)
                except Exception:
                    pass
            self._hwnd = None
            self._post_message = None
