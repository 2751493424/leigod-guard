# -*- coding: utf-8 -*-
"""让雷神客户端界面跟上「已暂停」状态。

为什么要动客户端：
  账号状态和客户端界面是两套东西。我们调 /api/user/pause 只改账号，客户端
  仍显示「加速中」，用户会以为没生效。

三条路子：
  1. UI 自动化（首选，零配置）：雷神是 Electron 应用，Chromium 在检测到
     UI Automation 客户端时会打开无障碍树，于是能读到「暂停时长」按钮的
     位置并点它。点界面最干净——账号和界面一起变，不用重启客户端。
  2. 示教坐标（UIA 认不出时的主力方案）：让用户对着客户端上方亲手点一次
     「暂停时长」按钮，程序记下位置。注意下方的「暂停加速」只停游戏不停计时，
     绝不能点。位置来自用户真实操作，比任何颜色/固定坐标猜测都可靠。
  3. 重启客户端（最后兜底）：账号已经是暂停状态，重启后界面自己就显示出来。

  绝不按颜色盲点：实测按红色块找按钮会点到「黑五狂欢节」的活动横幅；更糟
  的是可能点到「开始加速」，反而白扣时长。所以只认 UIA 里名字明确匹配的
  控件，或者用户亲自示教过的位置；两者都没有就不点。

为什么必须提权：
  雷神客户端（leigod.exe）和 SDK 都以管理员权限运行。普通权限下 Windows 的
  UIPI 会拦掉跨权限的模拟输入，点了也没反应；结束并重启它同样需要同级权限。
"""

from __future__ import annotations

import ctypes
import json
import os
import threading
import time
from ctypes import wintypes

user32 = ctypes.windll.user32

WINDOW_TITLE = "雷神加速器"
WINDOW_CLASS = "Chrome_WidgetWin_1"

LEIGOD_NAMES = ("leigod.exe", "leigod_launcher.exe", "leishensdk.exe")
LAUNCHER = "leigod_launcher.exe"
MAIN_EXE = "leigod.exe"

import runtime

ROOT = runtime.ROOT
DATA_DIR = os.path.join(ROOT, "data")
UIA_DUMP_PATH = os.path.join(DATA_DIR, "uia_dump.json")
PAUSE_POINT_PATH = os.path.join(DATA_DIR, "pause_point.json")
# 随软件分发的默认位置：别人装好后不用再示教一次；用户自己示教过的数据优先。
# 打包后它在 _internal 里，是只读资源，所以要问 runtime 要资源目录。
DEFAULT_POINT_PATH = os.path.join(runtime.RESOURCE_DIR, "assets", "default_pause_point.json")


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


class _Win:
    __slots__ = ("hwnd", "left", "top", "width", "height", "iconic", "visible", "title")

    def __init__(self, hwnd, rect, iconic, visible, title=""):
        self.hwnd = hwnd
        self.left, self.top = rect.left, rect.top
        self.width = rect.right - rect.left
        self.height = rect.bottom - rect.top
        self.iconic = iconic
        self.visible = visible
        self.title = title

    def on_screen(self) -> bool:
        """窗口真的摆在桌面上。

        三种情况都不算：最小化（坐标 -21333、尺寸只剩 158x26）、
        用 win.hide() 收进托盘（IsWindowVisible=0，但坐标和尺寸还留着，
        所以只看坐标会误判成可见）。
        """
        return (
            self.visible
            and not self.iconic
            and self.left > -10000
            and self.width >= 800
            and self.height >= 500
        )


def _list_windows() -> list[_Win]:
    found: list[_Win] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _lp):
        n = user32.GetWindowTextLengthW(hwnd)
        if n == 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        if buf.value.strip() != WINDOW_TITLE:
            return True
        cls = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hwnd, cls, 128)
        if cls.value != WINDOW_CLASS:
            return True
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        found.append(
            _Win(
                hwnd,
                rect,
                bool(user32.IsIconic(hwnd)),
                bool(user32.IsWindowVisible(hwnd)),
                buf.value.strip(),
            )
        )
        return True

    user32.EnumWindows(cb, 0)
    return found


def find_client_window(require_visible: bool = False) -> int | None:
    """找雷神主窗口。默认也接受「最小化/收进托盘」的窗口。"""
    wins = _list_windows()
    if not wins:
        return None
    if require_visible:
        for w in wins:
            if w.on_screen():
                return w.hwnd
    return max(wins, key=lambda w: w.width * w.height).hwnd


def client_window_visible() -> bool:
    """客户端窗口是不是真的摆在桌面上（不是收在托盘 / 最小化）。"""
    return find_client_window(require_visible=True) is not None


def _client_window_state() -> tuple[int | None, str]:
    """当前雷神窗口的显示状态：shown / minimized / hidden / offscreen。

    找不到窗口时 state 为空。
    """
    wins = _list_windows()
    if not wins:
        return None, ""
    w = max(wins, key=lambda x: x.width * x.height)
    if w.on_screen():
        return w.hwnd, "shown"
    if w.iconic:
        return w.hwnd, "minimized"
    if not w.visible:
        return w.hwnd, "hidden"
    # 可见但坐标在屏幕外（有些客户端这样"藏"窗口）/ 尺寸没铺开
    return w.hwnd, "offscreen"


def show_client_window(state: str, hwnd: int | None = None, wait: float = 0.45) -> bool:
    """把收在托盘 / 最小化的雷神窗口调出来，等它真的可见再返回。

    为什么要主动调出来：暂停往往发生在刚打完游戏的时候，客户端早收进托盘了。
    如果一直等用户自己把它打开，界面就会长时间停在「加速中」，看着像没暂停。
    """
    if not hwnd:
        hwnd = find_client_window()
    if not hwnd:
        return False
    try:
        if state == "minimized":
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        elif state == "offscreen":
            # 客户端把窗口挪到屏幕外"藏"起来（坐标 -32000）：拉回主屏中央，
            # 否则点上去落在屏幕外，等于没点
            user32.ShowWindow(hwnd, 5)  # SW_SHOW
            sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
            w, h = max(1020, sw // 3), max(640, sh // 3)
            user32.SetWindowPos(
                hwnd, 0, (sw - w) // 2, (sh - h) // 2, w, h, 0x0040  # SWP_SHOWWINDOW
            )
        else:
            user32.ShowWindow(hwnd, 5)  # SW_SHOW
    except Exception:  # noqa: BLE001
        return False

    deadline = time.time() + 2.0
    while time.time() < deadline:
        if user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
            time.sleep(wait)
            return True
        time.sleep(0.03)
    return bool(user32.IsWindowVisible(hwnd))


def restore_window_state(state: str, hwnd: int | None = None) -> None:
    """同步完把窗口放回原样：原来收在托盘就再收回去，原来最小化就再最小化。

    用户没打开客户端的时候，程序临时弹出来点完就收回去，不留在桌面上。
    """
    if state == "shown":
        return
    if not hwnd:
        hwnd = find_client_window()
    if not hwnd:
        return
    try:
        if state == "minimized":
            user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
        elif state == "hidden":
            user32.ShowWindow(hwnd, 0)  # SW_HIDE
        elif state == "offscreen":
            # 原来就是"藏"在屏幕外的，恢复时也挪回去，别留在桌面中央
            user32.ShowWindow(hwnd, 0)  # SW_HIDE
            user32.SetWindowPos(hwnd, 0, -32000, -32000, 0, 0, 0x0010)  # SWP_NOSIZE
    except Exception:  # noqa: BLE001
        pass


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return int(r.left), int(r.top), int(r.right), int(r.bottom)


def bring_to_front(hwnd: int, wait: float = 0.5) -> bool:
    """把窗口摆到最前，否则鼠标点击会落到遮挡它的窗口上。"""
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        else:
            user32.ShowWindow(hwnd, 5)  # SW_SHOW
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        # SetForegroundWindow 常被前台锁挡住，SwitchToThisWindow 更霸道
        user32.SwitchToThisWindow(hwnd, True)
    except Exception:  # noqa: BLE001
        return False
    time.sleep(wait)
    return True


# ---------------------------------------------------------------- 进程与重启
def _leigod_procs():
    """枚举雷神相关进程。

    psutil 的枚举是"边遍历边读进程信息"的：如果进程恰好在这一瞬间退出，
    process_iter 内部会抛 NoSuchProcess（`process no longer exists
    (pid=..., name='leigod.exe')`）。雷神客户端在暂停/断开会话时确实会重启
    自己，所以这个竞态不是小概率事件——以前它会一路冒泡出去，把一次正常的
    界面同步整个记成"失败"。这里逐条吞掉，枚举继续。
    """
    import psutil

    out = []
    try:
        it = psutil.process_iter(["pid", "name", "exe"])
    except Exception:  # noqa: BLE001
        return out
    while True:
        try:
            p = next(it)
        except StopIteration:
            break
        except Exception:  # noqa: BLE001
            continue  # 这个进程刚好退出，跳过，接着看下一个
        try:
            name = (p.info["name"] or "").lower()
        except Exception:  # noqa: BLE001
            continue
        if name in LEIGOD_NAMES:
            out.append(p)
    return out


def client_running() -> bool:
    try:
        return bool(_leigod_procs())
    except Exception:  # noqa: BLE001
        return False


def _alive(p) -> bool:
    """进程是否还活着。psutil 在进程刚退出的瞬间会抛 NoSuchProcess。"""
    try:
        return p.is_running() and p.status() != "zombie"
    except Exception:  # noqa: BLE001
        return False


def _terminate(procs, grace: float = 6.0) -> None:
    """先温和 terminate，超时再 kill。

    每个状态检查都必须异常安全：雷神退出得很快，`is_running()` 刚返回 True、
    紧接着 `status()` 就可能抛 NoSuchProcess，把"已经关成功"记成失败。
    """
    for p in procs:
        try:
            p.terminate()
        except Exception:  # noqa: BLE001
            pass
    deadline = time.time() + grace
    while time.time() < deadline:
        if not any(_alive(p) for p in procs):
            return
        time.sleep(0.25)
    for p in procs:
        try:
            if _alive(p):
                p.kill()
        except Exception:  # noqa: BLE001
            pass


def restart_client(wait: float = 35.0) -> tuple[bool, str]:
    """重启雷神客户端，让界面重新读一次账号状态（显示「已暂停」）。"""
    if not is_admin():
        return False, "需要管理员权限才能重启雷神客户端"

    import subprocess

    procs = _leigod_procs()
    if not procs:
        # 客户端可能正好在自我重启（暂停会话后它会重拉进程）：等一小会儿再看，
        # 这时候直接报"没在运行"会让界面同步白失败一次。
        for _ in range(3):
            time.sleep(0.6)
            procs = _leigod_procs()
            if procs:
                break
    if not procs:
        return False, "雷神客户端没在运行"

    launcher = ""
    for p in procs:
        try:
            exe = p.info.get("exe") or ""
        except Exception:  # noqa: BLE001
            exe = ""
        if exe.lower().endswith(MAIN_EXE):
            cand = os.path.join(os.path.dirname(exe), LAUNCHER)
            if os.path.isfile(cand):
                launcher = cand
                break

    if not launcher:
        return False, "找不到雷神启动器 leigod_launcher.exe"

    try:
        _terminate(procs)
    except Exception as exc:  # noqa: BLE001
        # 关进程途中出错不算致命：进程多半已经退了，照样把客户端拉起来
        print(f"[restart] 结束旧进程时出错（继续启动）：{exc}")

    try:
        subprocess.Popen([launcher], cwd=os.path.dirname(launcher), close_fds=True)
    except Exception as exc:  # noqa: BLE001
        # 直接拉起失败时退回 ShellExecuteW（会走 UAC）
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", launcher, None, os.path.dirname(launcher), 1)
        if rc <= 32:
            return False, f"启动雷神失败：{exc}"

    # 等窗口重新出现（客户端冷启动一般 6~15 秒）
    deadline = time.time() + wait
    while time.time() < deadline:
        if find_client_window(require_visible=True):
            time.sleep(1.2)  # 让界面把账号状态拉完
            return True, "已重启雷神客户端，界面应显示已暂停"
        time.sleep(0.6)
    if client_running():
        # 客户端直接缩在托盘里、没有可见窗口，也算重启成功
        return True, "已重启雷神客户端（窗口收在托盘里）"
    return False, "雷神已重启，但进程没起来（可能被安全软件拦住了）"


# ------------------------------------------------------------ UI 自动化点击
# 目标只有一个：上方的「暂停时长」按钮——它会真的停掉账号计时。
# 下方的「暂停加速」只是停掉当前加速游戏，账号时长照扣，绝对不能点。
_PAUSE_HINTS = ("暂停时长", "暂停计时", "停止时长", "停止计时")
_WRONG_HINTS = ("暂停加速", "停止加速", "结束加速", "暂停游戏", "停止游戏")
# 反向按钮：点了会恢复计时 / 白扣时长
_RESUME_HINTS = (
    "开始加速", "继续加速", "恢复加速", "立即加速", "一键加速", "启动加速",
    "立即恢复", "恢复时长", "继续时长", "开始时长",
)
# 确认弹窗里的按钮
_CONFIRM_HINTS = ("确定", "确认", "是", "暂停")
_CONFIRM_EXCLUDE = ("取消", "否", "关闭", "返回")


def _norm(text: str) -> str:
    return "".join((text or "").split()).replace("\u3000", "")


def _pause_score(name: str) -> int:
    """名字像不像「暂停时长」按钮。0 表示不是，负数是明确的错误/反向按钮。"""
    n = _norm(name)
    if not n:
        return 0
    if any(h in n for h in _RESUME_HINTS) or any(h in n for h in _WRONG_HINTS):
        return -100
    for i, h in enumerate(_PAUSE_HINTS):
        if n == h:
            return 100 - i
    for i, h in enumerate(_PAUSE_HINTS):
        if h in n and len(n) <= len(h) + 6:
            return 70 - i
    return 0


def _uia():
    """延迟导入 uiautomation，没装时给一句人话。"""
    import uiautomation as auto  # noqa: PLC0415

    auto.SetGlobalSearchTimeout(0.4)
    return auto


def _ctrl_info(ctrl) -> tuple[str, str, tuple[int, int, int, int]]:
    try:
        name = ctrl.Name or ""
    except Exception:  # noqa: BLE001
        name = ""
    try:
        ctype = ctrl.ControlTypeName or ""
    except Exception:  # noqa: BLE001
        ctype = ""
    try:
        r = ctrl.BoundingRectangle
        rect = (int(r.left), int(r.top), int(r.right), int(r.bottom))
    except Exception:  # noqa: BLE001
        rect = (0, 0, 0, 0)
    return name, ctype, rect


def _walk(root, deadline: float, limit: int = 2500, max_depth: int = 20):
    """深度优先遍历控件树。限制深度/数量/时间：Electron 树可能又深又大，
    个别节点上的跨进程调用还可能卡住，所以外层一律带线程超时。"""
    stack = [(root, 0)]
    seen = 0
    while stack:
        if time.time() > deadline:
            return
        ctrl, depth = stack.pop()
        if depth > max_depth:
            continue
        try:
            children = ctrl.GetChildren()
        except Exception:  # noqa: BLE001
            children = []
        for ch in children:
            seen += 1
            if seen > limit:
                return
            yield ch
            stack.append((ch, depth + 1))


def _scan_inner(hwnd: int, timeout: float, want: str):
    auto = _uia()
    root = auto.ControlFromHandle(hwnd)
    if root is None:
        return None, "", None, "UI Automation 读不到窗口（无障碍树没打开）", []
    deadline = time.time() + timeout
    best = None
    best_score = 0
    samples: list[str] = []
    for ctrl in _walk(root, deadline):
        name, ctype, rect = _ctrl_info(ctrl)
        if not name:
            continue
        if len(samples) < 80:
            samples.append(f"{ctype}|{name}")
        if want == "pause":
            score = _pause_score(name)
        else:
            n = _norm(name)
            if any(x in n for x in _CONFIRM_EXCLUDE):
                score = 0
            elif n in _CONFIRM_HINTS or (len(n) <= 3 and any(h in n for h in _CONFIRM_HINTS)):
                score = 50
            else:
                score = 0
        if score <= 0 or score <= best_score:
            continue
        w, h = rect[2] - rect[0], rect[3] - rect[1]
        if w < 12 or h < 12:
            continue  # 不可点（尺寸为零 / 离屏）
        best, best_score = (name, rect), score
    if best:
        return best[0], best[1], None, "", samples
    return None, "", None, "", samples


def _scan(hwnd: int, timeout: float = 4.0, want: str = "pause"):
    """在独立线程里扫控件，带硬超时。跨进程 UIA 调用可能卡住，不能拖死请求。

    返回 (name, rect, 诊断, 控件名样本)。
    """
    box: dict = {}

    def work():
        try:
            box["r"] = _scan_inner(hwnd, timeout, want)
        except Exception as exc:  # noqa: BLE001
            box["r"] = (None, "", f"UIA 异常：{exc}", "", [])

    t = threading.Thread(target=work, name="uia-scan", daemon=True)
    t.start()
    t.join(timeout + 3.5)
    if "r" not in box:
        return None, "", "UIA 扫描超时（客户端无障碍树没响应）", []
    name, rect, diag, _unused, samples = box["r"]
    return name, rect, diag or "", samples


def _click_at(x: int, y: int) -> None:
    """真实鼠标点击（已提权，UIPI 不会拦）。"""
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.06)
    user32.mouse_event(0x0002, 0, 0, 0, 0)  # LEFTDOWN
    time.sleep(0.05)
    user32.mouse_event(0x0004, 0, 0, 0, 0)  # LEFTUP


def _top_windows() -> set[int]:
    ids: set[int] = set()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _lp):
        n = user32.GetWindowTextLengthW(hwnd)
        if n:
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            if "雷神" in buf.value:
                ids.add(hwnd)
        return True

    user32.EnumWindows(cb, 0)
    return ids


def _confirm_dialog(before: set[int], wait: float = 2.6) -> str:
    """点了暂停后可能弹确认框，在新出现的雷神窗口里点「确定」。"""
    deadline = time.time() + wait
    while time.time() < deadline:
        time.sleep(0.6)
        new_wins = _top_windows() - before
        if not new_wins:
            return ""
        for w in new_wins:
            name, rect, _diag, _s = _scan(w, timeout=1.5, want="confirm")
            if not name or not rect:
                continue
            _click_at((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2)
            return name
    return ""


def _restore_app_front() -> None:
    """示教时会把雷神窗口顶到最前，学完再把本程序窗口叫回来，否则用户看不到提示。"""
    app_hint = "雷神守护"
    target = {"hwnd": None}

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _lp):
        n = user32.GetWindowTextLengthW(hwnd)
        if n:
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            if app_hint in buf.value:
                target["hwnd"] = hwnd
        return True

    user32.EnumWindows(cb, 0)
    if target["hwnd"]:
        bring_to_front(target["hwnd"], wait=0.2)


def _input_snapshot() -> dict:
    """记下点击前的焦点窗口和鼠标位置，点完还原，避免抢走用户正在用的窗口。"""
    fg = int(user32.GetForegroundWindow() or 0)
    pt = wintypes.POINT()
    cursor = None
    try:
        if user32.GetCursorPos(ctypes.byref(pt)):
            cursor = (int(pt.x), int(pt.y))
    except Exception:  # noqa: BLE001
        pass
    return {"foreground": fg, "cursor": cursor}


def _restore_input(snap: dict) -> None:
    """把焦点和光标还给点击前的窗口。"""
    if snap.get("cursor"):
        try:
            user32.SetCursorPos(*snap["cursor"])
        except Exception:  # noqa: BLE001
            pass
    fg = int(snap.get("foreground") or 0)
    if not fg or not user32.IsWindow(fg):
        return
    if fg == int(user32.GetForegroundWindow() or 0):
        return
    try:
        user32.BringWindowToTop(fg)
        user32.SetForegroundWindow(fg)
        # SetForegroundWindow 有前台锁时不一定生效，兜底再切一次
        if fg != int(user32.GetForegroundWindow() or 0):
            user32.SwitchToThisWindow(fg, True)
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- 示教坐标
def _load_point() -> dict | None:
    # 用户示教过的优先；否则用随包分发的默认位置，别人拿到软件不用重新示教。
    for path in (PAUSE_POINT_PATH, DEFAULT_POINT_PATH):
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict) and "rx" in d and "ry" in d:
                return d
        except (OSError, ValueError):
            continue
    return None


def has_learned_point() -> bool:
    return _load_point() is not None


def clear_learned_point() -> dict:
    try:
        os.remove(PAUSE_POINT_PATH)
    except OSError:
        pass
    return {"ok": True, "msg": "已清除示教的按钮位置"}


def _save_point(payload: dict) -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(PAUSE_POINT_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)


def learn_pause_point(timeout: float = 25.0) -> dict:
    """示教**两次点击**：先上方「暂停时长」，再弹窗里的「确定」。

    下方那个「暂停加速」只停游戏不停计时，点它没用。示教会真的暂停一次，正常。
    两处都按窗口比例记下来，窗口大小变了也能换算；只接受落在雷神窗口内的点击。
    """
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限"}
    hwnd = find_client_window(require_visible=True) or find_client_window()
    if not hwnd:
        return {"ok": False, "msg": "找不到雷神客户端窗口，请先把客户端打开"}
    bring_to_front(hwnd, wait=0.8)
    left, top, right, bottom = window_rect(hwnd)
    if right - left < 200 or bottom - top < 200:
        return {"ok": False, "msg": "雷神窗口不可见（可能收在托盘里），请先打开它"}

    points: dict = {}
    deadline = time.time() + timeout
    prev_down = bool(user32.GetAsyncKeyState(0x01) & 0x8000)
    last_click = 0.0
    pt = wintypes.POINT()
    try:
        while time.time() < deadline:
            down = bool(user32.GetAsyncKeyState(0x01) & 0x8000)
            if down and not prev_down and time.time() - last_click > 0.7:
                user32.GetCursorPos(ctypes.byref(pt))
                if left <= pt.x <= right and top <= pt.y <= bottom:
                    rx = round((pt.x - left) / float(right - left), 5)
                    ry = round((pt.y - top) / float(bottom - top), 5)
                    last_click = time.time()
                    if "rx" not in points:
                        points.update({"rx": rx, "ry": ry, "w": right - left, "h": bottom - top})
                        # 记下按钮颜色签名：以后按钮变成「开始时长」就不会误点
                        patch = _sample_patch(hwnd, pt.x, pt.y)
                        if patch:
                            points["patch"] = patch
                        _save_point(points)
                    else:
                        points.update({"confirm_rx": rx, "confirm_ry": ry})
                        _save_point(points)
                        return {
                            "ok": True,
                            "msg": "已记住「暂停时长」和弹窗「确定」两处位置",
                            "point": points,
                        }
            prev_down = down
            time.sleep(0.03)
    finally:
        _restore_app_front()
    if "rx" in points:
        return {
            "ok": False,
            "msg": "只记到了「暂停时长」，没等到「确定」的点击；请重新示教，并在弹窗出现后再点一次确定",
        }
    return {"ok": False, "msg": "等太久没等到点击，请重试并在雷神窗口里依次点「暂停时长」和「确定」"}


def _dpi_scale(hwnd: int) -> float:
    """DPI-unaware 进程拿到的是逻辑坐标，截图要换算成物理像素。"""
    try:
        aware = ctypes.c_int()
        shcore = ctypes.windll.shcore
        if shcore.GetProcessDpiAwareness(None, ctypes.byref(aware)) == 0 and aware.value == 0:
            dpi = user32.GetDpiForWindow(hwnd)
            return (dpi / 96.0) if dpi else 1.0
    except Exception:  # noqa: BLE001
        pass
    return 1.0


def _window_brightness(hwnd: int) -> float | None:
    """窗口截图的平均亮度。弹窗遮罩会让整块区域明显变暗，用它判断弹窗是否出现。"""
    try:
        from PIL import ImageGrab, ImageStat  # noqa: PLC0415

        rect = window_rect(hwnd)
        scale = _dpi_scale(hwnd)
        bbox = tuple(int(v * scale) for v in rect)
        if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
            return None
        img = ImageGrab.grab(bbox=bbox)
        return float(ImageStat.Stat(img.convert("L")).mean[0])
    except Exception:  # noqa: BLE001
        return None


def _sample_patch(hwnd: int, x: int, y: int, half_w: int = 26, half_h: int = 10) -> list[float] | None:
    """取按钮中心小块区域的平均颜色，作为「这还是不是暂停按钮」的签名。"""
    try:
        from PIL import ImageGrab, ImageStat  # noqa: PLC0415

        scale = _dpi_scale(hwnd)
        bbox = (
            int((x - half_w) * scale), int((y - half_h) * scale),
            int((x + half_w) * scale), int((y + half_h) * scale),
        )
        if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
            return None
        img = ImageGrab.grab(bbox=bbox)
        return [round(v, 1) for v in ImageStat.Stat(img.convert("RGB")).mean]
    except Exception:  # noqa: BLE001
        return None


def _red_ratio(hwnd: int, x: int, y: int, half_w: int = 26, half_h: int = 10) -> float | None:
    """按钮中心小块里「红色像素」的占比。

    「暂停时长」是红底按钮；账号已暂停后同一位置会变成蓝色的「开始时长」，
    点下去就是把时长恢复。所以点击前必须确认这块还是红的。
    **不依赖示教时记下的颜色签名**（内置默认位置没有签名），对谁都有效。
    返回 None 表示截图失败（调用方按"不能确认"处理，宁可不点）。
    """
    try:
        from PIL import ImageGrab  # noqa: PLC0415

        scale = _dpi_scale(hwnd)
        bbox = (
            int((x - half_w) * scale), int((y - half_h) * scale),
            int((x + half_w) * scale), int((y + half_h) * scale),
        )
        if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
            return None
        img = ImageGrab.grab(bbox=bbox).convert("RGB")
        raw = img.tobytes()
        if not raw:
            return None
        red = 0
        for i in range(0, len(raw) - 2, 3):
            r, g, b = raw[i], raw[i + 1], raw[i + 2]
            if r > 90 and r - g > 30 and r - b > 30:
                red += 1
        return red / (len(raw) / 3)
    except Exception:  # noqa: BLE001
        return None


def _red_ratio_settled(hwnd: int, x: int, y: int, tries: int = 3, gap: float = 0.35) -> float | None:
    """等窗口画出首帧再取红色占比。

    窗口刚被 ShowWindow 调出来时（或者客户端刚重建过窗口），截图常拿到
    黑帧/白帧，红占比是 0，会被误判成"这个位置已经变成开始时长"。
    多采几次取最大值，稳住了再判断。返回 None 表示一直截不到。
    """
    best: float | None = None
    for i in range(tries):
        cur = _red_ratio(hwnd, x, y)
        if cur is not None:
            best = cur if best is None else max(best, cur)
            if best >= 0.20:
                break
        if i < tries - 1:
            time.sleep(gap)
    return best


def _patch_matches(hwnd: int, p: dict, x: int, y: int) -> bool:
    """示教时记下的颜色签名与当前对比。按钮变成「开始时长」时颜色差很大，就不点。"""
    saved = p.get("patch")
    if not saved:
        return True  # 老示教数据没有签名，不拦
    cur = _sample_patch(hwnd, x, y)
    if not cur:
        return True  # 截图失败时不拦，交给后面的复核兜底
    diff = max(abs(a - b) for a, b in zip(saved, cur))
    return diff < 55


def _click_learned_point(hwnd: int, settle: bool = False) -> tuple[bool, str]:
    p = _load_point()
    if not p:
        return False, "还没示教过暂停按钮位置"
    left, top, right, bottom = window_rect(hwnd)
    w, h = right - left, bottom - top
    x = int(left + p["rx"] * w)
    y = int(top + p["ry"] * h)
    if not (left < x < right and top < y < bottom):
        return False, "示教位置不在窗口内"
    if not _patch_matches(hwnd, p, x, y):
        return False, "那个位置已不是「暂停时长」按钮（颜色变了），跳过点击以免误触恢复"

    # 硬性护栏：只有这块确实是红底「暂停时长」才点。
    # 账号已暂停、界面同步完成之后，同一位置会变成蓝色「开始时长」，
    # 再点一下就是把时长重新开始计费——这是绝对不能发生的事。
    red_before = _red_ratio_settled(hwnd, x, y) if settle else _red_ratio(hwnd, x, y)
    if red_before is None:
        return False, "无法确认该位置是否为「暂停时长」按钮（截图失败），跳过点击"
    if red_before < 0.20:
        return False, "该位置已不是红色「暂停时长」，多半已是「开始时长」，跳过点击以免恢复时长"

    before = _top_windows()
    bright_before = _window_brightness(hwnd)
    _click_at(x, y)

    if "confirm_rx" not in p:
        confirmed = _confirm_dialog(before)
        return True, f"已按示教位置点击暂停时长{f'（UIA 确认弹窗「{confirmed}」）' if confirmed else '（还没示教确定按钮位置）'}"

    # 弹窗是 Electron 页面内的模态层，不是新顶层窗口，UIA 也读不到。
    # 用截图亮度判断遮罩是否出现：出现了才点示教过的「确定」位置。
    # 轮询而不是固定等 1.1 秒：弹窗一出来就点，尽量缩短雷神浮在前台的时间
    dialog = False
    deadline = time.time() + 2.2
    while time.time() < deadline:
        time.sleep(0.22)
        bright_after = _window_brightness(hwnd)
        if (
            bright_before is not None
            and bright_after is not None
            and bright_before - bright_after > 6
        ):
            dialog = True
            break
    if not dialog:
        if _wait_red_gone(hwnd, x, y, red_before):
            return True, "已点击暂停时长（界面已切换为「开始时长」）"
        return False, "已点击暂停时长，但界面没有变化（可能没点中），不再重复点击"
    cx = int(left + p["confirm_rx"] * w)
    cy = int(top + p["confirm_ry"] * h)
    if not (left < cx < right and top < cy < bottom):
        return True, f"已点击暂停时长，但示教的确定位置不在窗口内（{cx},{cy}）"
    _click_at(cx, cy)
    if _wait_red_gone(hwnd, x, y, red_before):
        return True, "已点击暂停时长，并点了弹窗的「确定」"
    return False, "已点击暂停时长并确认弹窗，但按钮仍是红色（可能未生效），不再重复点击"


def _wait_red_gone(hwnd: int, x: int, y: int, before: float, timeout: float = 1.8) -> bool:
    """点完后等那块红色消失（红「暂停时长」→ 蓝「开始时长」），确认真的生效了。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(0.25)
        cur = _red_ratio(hwnd, x, y)
        if cur is not None and cur < max(0.20, before - 0.15):
            return True
    return False


# ---------------------------------------------------------------- 对外
def click_pause(timeout: float = 4.0, silent: bool = True) -> tuple[bool, str]:
    """点客户端的「暂停时长」按钮。

    silent=True（默认）——静默同步：窗口收在托盘 / 最小化时**主动调出来**，
    点完立刻把焦点、鼠标位置和窗口状态一起还原：不把用户正在用的程序挤掉，
    也不把客户端留在桌面上。不等用户自己去打开客户端。

    Electron 不处理后台发来的合成鼠标消息，所以"鼠标完全不碰窗口"做不到；
    这种"短暂调出、马上还原"是实际能做到的最不打扰的方式。
    """
    if not client_running():
        return False, "雷神客户端没在运行"
    hwnd, state = _client_window_state()
    if not hwnd:
        return False, "找不到雷神客户端窗口"
    if not is_admin():
        return False, "需要管理员权限才能点击雷神客户端"

    snap = _input_snapshot() if silent else None
    before = _top_windows()
    note = ""
    try:
        if state != "shown":
            # 收在托盘 / 最小化 / 藏在屏幕外：主动调出来点，点完再放回去。
            # 之前是等用户自己打开客户端才同步，结果界面长时间停在「加速中」。
            if not show_client_window(state, hwnd):
                return False, "雷神窗口在后台且调不出来，界面未同步"
            where = {"hidden": "在托盘里", "minimized": "最小化", "offscreen": "在屏幕外"}.get(
                state, "隐藏"
            )
            note = f"（窗口原本{where}，已临时调出并收回）"
        bring_to_front(hwnd, wait=0.35 if silent else 0.6)

        # 有示教位置就直接点：UIA 扫描在不暴露无障碍树的客户端上最长要卡
        # 7 秒多，静默同步时不能让雷神在前台停这么久。
        name, rect, diag, _samples = "", None, "", []
        if not (silent and has_learned_point()):
            name, rect, diag, _samples = _scan(hwnd, timeout=timeout)
        if name and rect:
            _click_at((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2)
            confirmed = _confirm_dialog(before)
            tail = f"，并确认了弹窗「{confirmed}」" if confirmed else ""
            return True, f"已点击客户端按钮「{name}」{tail}{note}"

        ok, msg = _click_learned_point(hwnd, settle=state != "shown")
        if not ok and "截图失败" in msg:
            # 客户端可能刚重建过窗口（暂停会话时它会重拉进程）：旧句柄已经抓
            # 不到画面了。换一个句柄、把新窗口调出来再试一次，别急着判失败。
            hwnd2, state2 = _client_window_state()
            if hwnd2 and hwnd2 != hwnd:
                if state2 != "shown":
                    show_client_window(state2, hwnd2)
                bring_to_front(hwnd2, wait=0.3)
                # finally 里要用新句柄还原窗口，别去动已经失效的旧窗口
                hwnd, state = hwnd2, state2
                ok, msg2 = _click_learned_point(hwnd2, settle=True)
                if ok:
                    return True, msg2 + note
                msg = msg2
        if ok:
            return True, msg + note
        reason = diag or "界面上没找到「暂停时长」按钮"
        if has_learned_point():
            reason += f"；{msg}"
        else:
            reason += "；可到设置里点「学习暂停按钮位置」教它一次"
        return False, reason + note
    finally:
        if state != "shown":
            # 先放回原样（该收回去就收回去），再把焦点还给用户原来的窗口
            restore_window_state(state, hwnd)
        if snap:
            _restore_input(snap)


def refresh_client(
    restart_if_failed: bool = True,
    allow_click: bool = True,
    silent: bool = True,
) -> tuple[bool, str]:
    """让客户端界面别停在「加速中」：先点按钮，点不了再重启。

    allow_click=False 用于**账号已经暂停**的场景：此时那个位置上的按钮很可能
    已经变成「恢复时长」，点下去会把时长恢复，绝对不能点。
    silent=True（默认）点击时不抢焦点，点完把窗口和鼠标还给原程序。
    """
    if allow_click:
        try:
            ok, msg = click_pause(silent=silent)
            if not ok and ("没在运行" in msg or "找不到雷神客户端窗口" in msg):
                # 客户端正在自我重启的 1~2 秒里，会短暂地既没有进程也没有窗口。
                # 等一下再试一次，别为了这个去重启一个已经在自己重启的客户端。
                time.sleep(1.5)
                ok, msg = click_pause(silent=silent)
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"点击同步时出错：{exc}"
        if ok:
            return True, msg
        if "颜色变了" in msg or "已是「开始时长」" in msg:
            # 那个位置已经变成蓝色的「开始时长」= 界面本来就显示已暂停，
            # 这时再重启客户端纯属白打扰（窗口会被弹出来一次）
            return True, f"界面已显示暂停状态，无需操作（{msg}）"
    else:
        msg = "账号已暂停，跳过点击（避免误触恢复时长）"
    if not restart_if_failed:
        return False, msg
    try:
        ok2, msg2 = restart_client()
    except Exception as exc:  # noqa: BLE001
        # 重启是最激进的兜底，任何意外都只报出来，绝不把异常抛给调用方
        ok2, msg2 = False, f"重启客户端时出错：{exc}"
    if ok2:
        return True, f"{msg2}（{msg}）"
    return False, f"{msg}；重启也失败：{msg2}"


def probe_pause_button(timeout: float = 4.0) -> dict:
    """自检：UIA 能不能认出按钮 / 有没有示教位置（不点击）。"""
    hwnd = find_client_window()
    if not hwnd:
        return {"ok": False, "msg": "雷神客户端没在运行", "uia": False, "learned": has_learned_point()}
    bring_to_front(hwnd, wait=0.5)
    name, rect, diag, samples = _scan(hwnd, timeout=timeout)
    if name and rect:
        return {
            "ok": True,
            "uia": True,
            "learned": has_learned_point(),
            "msg": f"UIA 识别到「{name}」，位置 {rect}",
            "button": name,
            "rect": list(rect),
            "buttons": samples,
        }
    learned = has_learned_point()
    return {
        "ok": learned,
        "uia": False,
        "learned": learned,
        "msg": (diag or "UIA 没识别到「暂停时长」按钮") + ("；但已有示教位置，会按位置点" if learned else ""),
        "buttons": samples,
    }


def dump_uia() -> dict:
    """把当前窗口的控件名全导出到 data/uia_dump.json，方便排查按钮叫什么。"""
    hwnd = find_client_window()
    if not hwnd:
        return {"ok": False, "msg": "雷神客户端没在运行", "count": 0}
    bring_to_front(hwnd, wait=0.6)
    rows: list[dict] = []
    box: dict = {}

    def work():
        try:
            auto = _uia()
            root = auto.ControlFromHandle(hwnd)
            if root is None:
                box["r"] = []
                return
            out = []
            for ctrl in _walk(root, time.time() + 12.0, limit=6000):
                nm, ct, rc = _ctrl_info(ctrl)
                if nm:
                    out.append({"type": ct, "name": nm, "rect": list(rc)})
            box["r"] = out
        except Exception:  # noqa: BLE001
            box["r"] = []

    t = threading.Thread(target=work, name="uia-dump", daemon=True)
    t.start()
    t.join(16.0)
    rows = box.get("r") or []
    os.makedirs(DATA_DIR, exist_ok=True)
    try:
        with open(UIA_DUMP_PATH, "w", encoding="utf-8") as f:
            json.dump({"hwnd": hwnd, "count": len(rows), "controls": rows}, f, ensure_ascii=False, indent=1)
    except OSError as exc:
        return {"ok": False, "msg": f"写文件失败：{exc}", "count": len(rows)}
    return {
        "ok": bool(rows),
        "count": len(rows),
        "path": UIA_DUMP_PATH,
        "msg": f"已导出 {len(rows)} 个控件到 data/uia_dump.json" if rows else "没读到任何控件（无障碍树未开启）",
    }
