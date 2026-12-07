"""抓取指定窗口的截图（PrintWindow 优先，失败退化为屏幕 BitBlt），用于核对雷神客户端界面状态。

用法: python tools/shot_window.py <输出png> [hwnd]
"""
import ctypes
import sys
from ctypes import wintypes

from PIL import Image

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32


def find_window(title_keyword: str = "雷神加速器"):
    found = []
    EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, lp):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n == 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        if title_keyword in buf.value and "守护" not in buf.value:
            found.append((hwnd, cls.value, buf.value))
        return True

    user32.EnumWindows(EnumProc(cb), 0)
    return found


def capture(hwnd: int, out_path: str) -> str:
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    w, h = rect.right - rect.left, rect.bottom - rect.top
    if w <= 0 or h <= 0:
        raise RuntimeError("窗口尺寸异常")
    hdc_screen = user32.GetDC(0)
    hdc = gdi32.CreateCompatibleDC(hdc_screen)
    bmp = gdi32.CreateCompatibleBitmap(hdc_screen, w, h)
    gdi32.SelectObject(hdc, bmp)

    # PW_RENDERFULLCONTENT = 0x2，Chromium/Electron 走这条能拿到合成结果
    ok = user32.PrintWindow(hwnd, hdc, 2)
    if not ok:
        gdi32.BitBlt(hdc, 0, 0, w, h, hdc_screen, rect.left, rect.top, 0x00CC0020)

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    bi = BITMAPINFOHEADER()
    bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.biWidth = w
    bi.biHeight = -h  # 负数 = 自上而下
    bi.biPlanes = 1
    bi.biBitCount = 32
    bi.biCompression = 0
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(hdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    img = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")
    img.save(out_path)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(hdc)
    user32.ReleaseDC(0, hdc_screen)
    return f"{out_path} ({w}x{h}, printwindow={bool(ok)})"


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "data/_shot.png"
    if len(sys.argv) > 2:
        hwnd = int(sys.argv[2])
    else:
        wins = find_window()
        if not wins:
            print("没找到雷神客户端窗口")
            sys.exit(1)
        hwnd = wins[0][0]
        print("窗口:", wins)
    print(capture(hwnd, out))
