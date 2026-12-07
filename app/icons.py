"""从游戏 exe 里提取图标，缓存成 PNG 供前端展示。

Windows 自带 `PrivateExtractIconsW`（user32.dll，未公开但长期稳定）可以按指定尺寸
取图标，比 `ExtractIconEx` 只能取 16/32 像素好得多——游戏 exe 普遍带 256×256 的大图标。

整体是「索引 + 后台线程」：
- `url_for()` 只查内存索引 + 一次 `os.path.isfile`，永远立即返回，不阻塞界面轮询；
- 索引里没有就丢进队列，由单个后台线程去递归找 exe（PUBG 那种在 `Binaries/Win64` 里的
  要遍历目录，慢）并提取图标，下次轮询前端就能拿到地址；
- 索引落盘 `data/icons/index.json`，重启后不用重新遍历目录。
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import queue
import threading
from ctypes import wintypes

# 这些目录里的同名 exe 基本是反作弊/崩溃上报，不是游戏本体，递归查找时跳过
_SKIP_DIRS = {
    "battleye", "easyanticheat", "anticheat", "crashpad", "crashreportclient",
    "_commonredist", "directx", "redist", "vcredist", "support", "docs",
}

_URL_PREFIX = "/icons/"
_INDEX_FILE = "index.json"


# ---------------- Win32 ----------------
class _ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


class _BITMAP(ctypes.Structure):
    _fields_ = [
        ("bmType", wintypes.LONG),
        ("bmWidth", wintypes.LONG),
        ("bmHeight", wintypes.LONG),
        ("bmWidthBytes", wintypes.LONG),
        ("bmPlanes", wintypes.WORD),
        ("bmBitsPixel", wintypes.WORD),
        ("bmBits", ctypes.c_void_p),
    ]


class _BITMAPINFOHEADER(ctypes.Structure):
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


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


_api_ready = False
_user32 = None
_gdi32 = None


def _load_win32() -> bool:
    """惰性加载 + 声明签名。句柄是 64 位指针，不声明会被当 int 处理，直接溢出报错。"""
    global _api_ready, _user32, _gdi32
    if _api_ready:
        return _user32 is not None
    _api_ready = True
    if os.name != "nt":
        return False

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

    user32.PrivateExtractIconsW.restype = wintypes.UINT
    user32.PrivateExtractIconsW.argtypes = [
        wintypes.LPCWSTR, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.POINTER(wintypes.HICON), ctypes.POINTER(wintypes.UINT),
        wintypes.UINT, wintypes.UINT,
    ]
    user32.GetIconInfo.argtypes = [wintypes.HICON, ctypes.POINTER(_ICONINFO)]
    user32.GetIconInfo.restype = wintypes.BOOL
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    user32.GetDC.restype = wintypes.HDC
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]

    gdi32.GetObjectW.argtypes = [wintypes.HGDIOBJ, ctypes.c_int, ctypes.c_void_p]
    gdi32.GetObjectW.restype = ctypes.c_int
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.GetDIBits.restype = ctypes.c_int
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
        ctypes.c_void_p, ctypes.POINTER(_BITMAPINFO), wintypes.UINT,
    ]

    _user32, _gdi32 = user32, gdi32
    return True


def _hicon_to_image(hicon):
    from PIL import Image

    user32, gdi32 = _user32, _gdi32
    info = _ICONINFO()
    if not user32.GetIconInfo(hicon, ctypes.byref(info)):
        return None
    try:
        bm = _BITMAP()
        if not gdi32.GetObjectW(info.hbmColor, ctypes.sizeof(_BITMAP), ctypes.byref(bm)):
            return None
        width, height = bm.bmWidth, bm.bmHeight
        if width <= 0 or height <= 0:
            return None

        hdc = user32.GetDC(None)
        memdc = gdi32.CreateCompatibleDC(hdc)
        old = gdi32.SelectObject(memdc, info.hbmColor)
        bi = _BITMAPINFO()
        bi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bi.bmiHeader.biWidth = width
        bi.bmiHeader.biHeight = -height  # 负数 = top-down，省一次翻转
        bi.bmiHeader.biPlanes = 1
        bi.bmiHeader.biBitCount = 32
        bi.bmiHeader.biCompression = 0  # BI_RGB
        buf = ctypes.create_string_buffer(width * height * 4)
        got = gdi32.GetDIBits(memdc, info.hbmColor, 0, height, buf, ctypes.byref(bi), 0)
        gdi32.SelectObject(memdc, old)
        gdi32.DeleteDC(memdc)
        user32.ReleaseDC(None, hdc)
        if got != height:
            return None

        img = Image.frombuffer("RGBA", (width, height), buf, "raw", "BGRA", 0, 1)
        if img.getextrema()[3][1] == 0:
            # 老式图标没有 alpha 通道，整张图 alpha=0；按不透明处理
            img = img.convert("RGB").convert("RGBA")
        return img
    finally:
        if info.hbmColor:
            gdi32.DeleteObject(info.hbmColor)
        if info.hbmMask:
            gdi32.DeleteObject(info.hbmMask)
        user32.DestroyIcon(hicon)


def extract_icon(exe_path: str, size: int = 256):
    """取 exe 的图标，返回 PIL.Image 或 None。取不到 256 就退到 48 / 32 再放大。"""
    if not _load_win32() or not os.path.isfile(exe_path):
        return None
    for attempt in (size, 48, 32):
        hicon = wintypes.HICON()
        icon_id = wintypes.UINT()
        try:
            count = _user32.PrivateExtractIconsW(
                exe_path, 0, attempt, attempt,
                ctypes.byref(hicon), ctypes.byref(icon_id), 1, 0,
            )
        except OSError:
            return None
        if count and hicon.value:
            image = _hicon_to_image(hicon)
            if image is not None:
                if image.size != (size, size):
                    from PIL import Image

                    image = image.resize((size, size), Image.LANCZOS)
                return image
    return None


# ---------------- 查找 exe ----------------
def find_game_exe(install_dir: str, exes) -> str:
    """在安装目录里找到实际存在的游戏 exe。

    先按 `install_dir/<exe>` 直接拼（绝大多数游戏成立），失败再递归找同名文件——
    PUBG 的 `TslGame.exe` 在 `TslGame/Binaries/Win64/` 下，Civ6 在 `Base/Binaries/Win64EOS/`，
    只拼根目录永远找不到。
    """
    candidates = [str(e).strip() for e in (exes or []) if str(e).strip()]
    if not candidates:
        return ""

    for exe in candidates:
        if os.path.isabs(exe) and os.path.isfile(exe):
            return exe
    if not (install_dir and os.path.isdir(install_dir)):
        return ""

    for exe in candidates:
        direct = os.path.join(install_dir, exe)
        if os.path.isfile(direct):
            return direct

    targets = {os.path.basename(e).lower() for e in candidates}
    base_depth = install_dir.rstrip("\\/").count(os.sep)
    best = ""
    for root, dirs, files in os.walk(install_dir):
        if root.count(os.sep) - base_depth > 6:
            dirs[:] = []
            continue
        dirs[:] = [d for d in dirs if d.lower() not in _SKIP_DIRS]
        for name in files:
            if name.lower() in targets:
                path = os.path.join(root, name)
                if not best or len(path) < len(best):
                    best = path
    return best


# ---------------- 缓存 ----------------
def _game_key(game: dict) -> str:
    raw = "{}|{}".format(
        os.path.normcase(game.get("install_dir") or ""),
        "|".join(sorted(str(e).lower() for e in (game.get("exes") or []))),
    )
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _file_name(exe: str) -> str | None:
    """按「exe 路径 + 大小 + 修改时间」算文件名；exe 更新后哈希变化，自然重新生成。"""
    try:
        stat = os.stat(exe)
    except OSError:
        return None
    return hashlib.sha1(
        f"{os.path.normcase(exe)}|{stat.st_size}|{int(stat.st_mtime)}".encode("utf-8")
    ).hexdigest()[:16] + ".png"


class IconStore:
    def __init__(self, data_dir: str):
        self.dir = os.path.join(data_dir, "icons")
        os.makedirs(self.dir, exist_ok=True)
        self._index_path = os.path.join(self.dir, _INDEX_FILE)
        self._lock = threading.Lock()
        # key -> png 文件名；空串表示「找过，没有可用图标」，避免每次轮询重复遍历目录
        self._index: dict[str, str] = {}
        self._pending: set[str] = set()
        self._queue: "queue.Queue[tuple[str, dict]]" = queue.Queue()
        self._worker: threading.Thread | None = None
        self._load_index()

    # ---- 对外 ----
    def url_for(self, game: dict) -> str:
        """返回图标 URL；还没生成时返回空串，并在后台排队生成。永远不阻塞。"""
        key = _game_key(game)
        with self._lock:
            name = self._index.get(key)
        if name:
            if os.path.isfile(os.path.join(self.dir, name)):
                return _URL_PREFIX + name
            # 索引有记录但文件被删了（手动清过图标目录），重新排队
            with self._lock:
                self._index.pop(key, None)
                self._save_index()
        elif name == "":
            # 明确记录过「没有可用图标」，不再反复遍历目录
            return ""
        self._schedule(key, game)
        return ""

    def prewarm(self, games) -> None:
        for game in games or []:
            self.url_for(game)

    def rebuild(self, games) -> int:
        """清空缓存重新提取（游戏换了 exe、或图标显示不对时用）。"""
        with self._lock:
            self._index.clear()
            self._pending.clear()
            self._save_index()
        for name in os.listdir(self.dir):
            if name.endswith(".png") or name.endswith(".tmp"):
                try:
                    os.remove(os.path.join(self.dir, name))
                except OSError:
                    pass
        for game in games or []:
            self.url_for(game)
        return len(games or [])

    # ---- 内部 ----
    def _load_index(self):
        try:
            with open(self._index_path, encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                self._index = {str(k): str(v) for k, v in raw.items()}
        except (OSError, ValueError):
            self._index = {}

    def _save_index(self):
        tmp = self._index_path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._index, f, ensure_ascii=False)
            os.replace(tmp, self._index_path)
        except OSError:
            pass

    def _schedule(self, key: str, game: dict) -> None:
        with self._lock:
            if key in self._pending:
                return
            self._pending.add(key)
        self._ensure_worker()
        self._queue.put((key, dict(game)))

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._worker and self._worker.is_alive():
                return
            self._worker = threading.Thread(target=self._run, daemon=True, name="icon-worker")
            self._worker.start()

    def _run(self) -> None:
        # 常驻线程：队列空就阻塞等，不退出——退出与入队之间有竞态，
        # 一旦漏掉一条，那张图标就再也不会生成了。
        while True:
            key, game = self._queue.get()
            try:
                self._build(key, game)
            except Exception:  # noqa: BLE001
                pass
            finally:
                with self._lock:
                    self._pending.discard(key)
                self._queue.task_done()

    def _build(self, key: str, game: dict) -> None:
        exe = find_game_exe(game.get("install_dir") or "", game.get("exes") or [])
        name = _file_name(exe) if exe else None
        if not name:
            self._remember(key, "")
            return

        target = os.path.join(self.dir, name)
        if os.path.isfile(target):
            self._remember(key, name)
            return

        image = extract_icon(exe, 256)
        if image is None:
            self._remember(key, "")
            return
        tmp = target + ".tmp"
        try:
            image.save(tmp, "PNG", optimize=True)
            os.replace(tmp, target)
        except OSError:
            try:
                os.remove(tmp)
            except OSError:
                pass
            self._remember(key, "")
            return
        self._remember(key, name)

    def _remember(self, key: str, name: str):
        with self._lock:
            self._index[key] = name
            self._save_index()
