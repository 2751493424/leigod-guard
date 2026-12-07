"""关机 / 注销 / 睡眠前抢着把雷神加速时长暂停掉。

问题背景：用户玩完游戏直接关机，加速器还挂着「加速中」，本程序被一起杀掉，
结果这段时长白烧。状态机再快也来不及，必须在**系统准备关机的那一刻**直接出手。

Windows 关机时会给本会话里每个顶层窗口依次发 WM_QUERYENDSESSION，应用返回后
才继续往下走（杀掉进程、断网）。pywebview 的窗口归 .NET 消息循环管，挂 WndProc
很容易打断 WebView2 的 COM 调用（上一版就是这么崩的），所以这里**自建一个不可见
的顶层窗口**，消息循环跑在独立线程里，只负责接三条广播消息：

    WM_QUERYENDSESSION  关机/注销开始  → 同步调暂停接口（预算 3 秒）后放行
    WM_ENDSESSION       会话即将结束   → 上一次没成功就再补一次（预算 1.5 秒）
    WM_POWERBROADCAST + PBT_APMSUSPEND  睡眠/休眠 → 同样抢一次（预算 2 秒）

必须建成**顶层**窗口：消息专用窗口（HWND_MESSAGE）收不到会话结束广播，
而隐藏（不带 WS_VISIBLE）的顶层窗口能收到。
"""

from __future__ import annotations

import ctypes
import os
import threading
from ctypes import wintypes

WM_DESTROY = 0x0002
WM_QUERYENDSESSION = 0x0011
WM_ENDSESSION = 0x0016
WM_POWERBROADCAST = 0x0218
PBT_APMSUSPEND = 0x0004

CLASS_NAME = "LeiGodGuardShutdownHook"

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", ctypes.c_void_p),
        ("hCursor", ctypes.c_void_p),
        ("hbrBackground", ctypes.c_void_p),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", ctypes.c_void_p),
    ]


# 供 Api 查询「关机保护是否真的挂上了」
_ready = threading.Event()
_hwnd_holder: dict[str, int] = {}


def is_ready() -> bool:
    return _ready.is_set()


def window_handle() -> int:
    return int(_hwnd_holder.get("hwnd", 0) or 0)


class ShutdownHook:
    """把 on_exit_event(reason, budget) / on_suspend() 挂到系统关机消息上。"""

    def __init__(self, on_exit_event, on_suspend=None, logger=None):
        self.on_exit_event = on_exit_event
        self.on_suspend = on_suspend
        self.log = logger or (lambda *a, **k: None)
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._busy = False
        self._done = False  # 已经成功暂停过一次，WM_ENDSESSION 不再重复
        self._user32 = None
        self._wndproc = None  # 必须持引用，否则回调被 GC 会直接崩进程

    # ---------- 对外 ----------
    @staticmethod
    def supported() -> bool:
        return os.name == "nt"

    def start(self) -> bool:
        if not self.supported():
            self.log("[shutdown] 非 Windows 平台，跳过关机保护")
            return False
        if self._thread and self._thread.is_alive():
            return True
        self._thread = threading.Thread(target=self._run, daemon=True, name="shutdown-hook")
        self._thread.start()
        return True

    def stop(self):
        hwnd = window_handle()
        if hwnd and self._user32:
            try:
                self._user32.PostMessageW(wintypes.HWND(hwnd), WM_DESTROY, 0, 0)
            except Exception:  # noqa: BLE001
                pass

    # ---------- 内部 ----------
    def _run(self):
        try:
            self._create_window()
        except Exception as exc:  # noqa: BLE001
            self.log(f"[shutdown] 创建钩子窗口失败：{exc}")

    def _create_window(self):
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._user32 = user32

        user32.DefWindowProcW.restype = LRESULT
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.RegisterClassExW.restype = ctypes.c_ushort
        user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]
        user32.GetMessageW.restype = wintypes.BOOL
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.DispatchMessageW.restype = LRESULT
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.PostQuitMessage.argtypes = [ctypes.c_int]
        kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]

        hinst = kernel32.GetModuleHandleW(None)
        self._wndproc = WNDPROC(self._on_message)

        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.style = 0
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = hinst
        wc.lpszClassName = CLASS_NAME

        atom = user32.RegisterClassExW(ctypes.byref(wc))
        if not atom:
            err = ctypes.get_last_error()
            if err != 1410:  # ERROR_CLASS_ALREADY_EXISTS，重复启动时可能出现
                raise OSError(f"RegisterClassExW 失败 err={err}")

        # 顶层、不可见、0 尺寸：不占资源但能收到会话结束广播
        hwnd = user32.CreateWindowExW(0, CLASS_NAME, "LeiGodGuard", 0, 0, 0, 0, 0, None, None, hinst, None)
        if not hwnd:
            raise OSError(f"CreateWindowExW 失败 err={ctypes.get_last_error()}")

        _hwnd_holder["hwnd"] = int(hwnd) if hwnd else 0
        _ready.set()
        self.log(f"[shutdown] 关机保护已挂载 hwnd={_hwnd_holder['hwnd']}")

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        _ready.clear()
        _hwnd_holder["hwnd"] = 0

    def _on_message(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_QUERYENDSESSION:
                self._fire("关机/注销", 3.0)
                return 1  # 允许结束会话（我们只是借用这段时间暂停）
            if msg == WM_ENDSESSION:
                if wparam:
                    self._fire("关机/注销", 1.5)
                return 0
            if msg == WM_POWERBROADCAST and wparam == PBT_APMSUSPEND:
                self._fire("睡眠/休眠", 2.0, suspend=True)
                return 1
            if msg == WM_DESTROY:
                self._user32.PostQuitMessage(0)
                return 0
        except Exception as exc:  # noqa: BLE001
            self.log(f"[shutdown] 处理消息 {msg:#x} 出错：{exc}")
        return self._user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _fire(self, reason: str, budget: float, suspend: bool = False):
        with self._lock:
            if self._busy:
                self.log(f"[shutdown] {reason}：上一次暂停还在进行中，跳过")
                return
            if self._done and not suspend:
                return
            self._busy = True
        try:
            self.log(f"[shutdown] 收到{reason}通知，尝试暂停（预算 {budget:.1f}s）")
            if suspend and self.on_suspend:
                ok = bool(self.on_suspend())
            else:
                ok = bool(self.on_exit_event(reason, budget))
            self.log(f"[shutdown] {reason}暂停结果：{'成功' if ok else '未成功'}")
            if ok and not suspend:
                self._done = True
        except Exception as exc:  # noqa: BLE001
            self.log(f"[shutdown] 暂停异常：{exc}")
        finally:
            with self._lock:
                self._busy = False
