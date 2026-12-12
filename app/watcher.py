# -*- coding: utf-8 -*-
"""看门狗：雷神一启动，就把「雷神守护」拉起来（最小化在后台）。

为什么要单独一个进程：
  本工具得靠"自己已经在跑"才能监控游戏。可它没跑的时候，没人知道雷神开了。
  所以登录时先起这个极轻的看门狗——它只做一件事：盯着雷神。

为什么用「会话时间戳」而不是「从无到有」的跳变：
  早先版本靠 rising edge（上一轮没跑、这一轮跑了）判断，实测会漏：
  `leishensdk.exe` 这类助手进程常驻，雷神 UI 退了它还在，于是看门狗看到的
  "在跑"状态从不断开——用户重开雷神时它认为根本没过"从无到有"，直接跳过。
  现在改成取 `leigod.exe` 里最早的启动时间当"本次会话 id"：
    · 雷神重启 → 时间戳变化 → 拉起（漏几次轮询、1 秒内起落都不影响）
    · 用户手动关掉本工具、雷神没重启 → 时间戳没变 → 不拉起（否则关不掉）
  已处理过的会话写进 data/watcher_state.json，看门狗自己重启也不会重复拉。

设计取舍：
  • 轮询 2 秒 × 一次进程枚举（几毫秒），CPU 基本为 0，比 WMI 永久订阅好装好卸。
  • 用计划任务以最高权限启动（见 autostart.set_watch_enabled）：子进程继承管理员，
    主程序不用再弹 UAC，界面同步才能用。
  • 日志只记状态变化（会话变化 / 雷神退出 / 拉起结果），不刷屏。

手动跑：.venv\\Scripts\\python.exe app\\watcher.py --once   （只检查一次）
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
LOG_PATH = os.path.join(DATA_DIR, "watcher.log")
STATE_PATH = os.path.join(DATA_DIR, "watcher_state.json")
MAIN_PY = os.path.join(ROOT, "app", "main.py")

# 判定"雷神在跑"用的进程名（宽口径，给 --once 之类用）
LEIGOD_NAMES = {"leigod.exe", "leigod_launcher.exe", "leishensdk.exe"}
# 只有它才代表"用户真的开了雷神"；leishensdk.exe 会常驻，不能用来判会话
LEIGOD_UI = "leigod.exe"

# 枚举不到雷神时多久看一次（秒）。2 秒足够快，又不至于老唤醒 CPU。
POLL_INTERVAL = 2.0
# 两次拉起之间至少隔这么久（秒）：防"主程序还在启动、雷神又闪一下"时重复 spawn。
RESPAWN_GAP = 8.0
# 同一会话连续失败这么多次就放弃，避免无限重试刷日志
MAX_LAUNCH_TRIES = 3

_mutex = None


def _log(msg: str) -> None:
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        try:
            if os.path.isfile(LOG_PATH) and os.path.getsize(LOG_PATH) > 256 * 1024:
                os.replace(LOG_PATH, LOG_PATH + ".1")
        except OSError:
            pass
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except Exception:  # noqa: BLE001
        pass


def _pythonw() -> str:
    exe = sys.executable or ""
    if exe.lower().endswith("python.exe"):
        cand = exe[: -len("python.exe")] + "pythonw.exe"
        if os.path.isfile(cand):
            return cand
    return exe


def _is_admin() -> bool:
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


def _relaunch_as_admin() -> bool:
    """看门狗必须跑在管理员权限下。

    它拉起的主程序会继承自己的权限：看门狗是普通权限时，主程序也就点不动
    雷神客户端（UIPI 会拦掉跨完整性级别的模拟点击），界面同步直接失效。
    所以非管理员时静默提权重启自己；返回 True 表示已把提权实例拉起来。
    """
    try:
        import ctypes

        exe = _pythonw()
        script = os.path.join(ROOT, "app", "watcher.py")
        extra = " ".join(a for a in sys.argv[1:] if a.startswith("--"))
        args = f'"{script}"' + (f" {extra}" if extra else "")
        # nCmdShow=0：新实例没有窗口，避免闪一下
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, args, ROOT, 0)
        return rc > 32  # >32 表示成功发起
    except Exception:  # noqa: BLE001
        return False


def _acquire() -> bool:
    """只跑一个看门狗（否则雷神一启动会被拉起两个主程序）。"""
    global _mutex
    try:
        import ctypes

        _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\LeiGodGuardWatcher")
        if not _mutex:
            return True
        if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            return False
        return True
    except Exception:  # noqa: BLE001
        return True


def _iter_procs():
    """安全地遍历进程：枚举途中进程退出不要炸。"""
    import psutil

    try:
        it = psutil.process_iter(["pid", "name", "create_time", "cmdline"])
    except Exception:  # noqa: BLE001
        return
    while True:
        try:
            p = next(it)
        except StopIteration:
            return
        except Exception:  # noqa: BLE001
            continue
        yield p


def leigod_session() -> float | None:
    """本次雷神运行的会话标识 = 所有 leigod.exe 里最早的启动时间。

    雷神重启 → 值变化；助手进程常驻也不影响判定（只看 leigod.exe）。
    没开雷神时返回 None。
    """
    earliest = None
    for p in _iter_procs():
        try:
            if (p.info["name"] or "").lower() != LEIGOD_UI:
                continue
            t = p.info.get("create_time") or 0.0
        except Exception:  # noqa: BLE001
            continue
        if t and (earliest is None or t < earliest):
            earliest = t
    return earliest


def leigod_running() -> bool:
    """雷神任意一个进程在不在（宽口径）。"""
    for p in _iter_procs():
        try:
            if (p.info["name"] or "").lower() in LEIGOD_NAMES:
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


MUTEX_NAME = "Global\\LeiGodGuard_SingleInstance"


def _mutex_exists() -> bool:
    """主程序自己的单实例互斥体在不在。

    这是最可靠的"主程序是否在跑"的判据：看门狗如果以**普通权限**运行，
    psutil 读管理员进程的 cmdline 会 AccessDenied，按命令行判断会得出
    "没启动"的错误结论，于是每次雷神启动都多拉一个实例。
    """
    try:
        import ctypes

        SYNCHRONIZE = 0x00100000
        h = ctypes.windll.kernel32.OpenMutexW(SYNCHRONIZE, False, MUTEX_NAME)
        if h:
            ctypes.windll.kernel32.CloseHandle(h)
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


def main_running() -> int | None:
    """本工具（app/main.py）是不是已经在跑。

    返回 pid；-1 表示"确认在跑，但拿不到 pid"（互斥体在、命令行读不到）。
    """
    if _mutex_exists():
        return -1
    return _pid_by_cmdline()


def _pid_by_cmdline() -> int | None:
    root_tag = ROOT.lower()
    for p in _iter_procs():
        try:
            cl = p.info.get("cmdline") or []
        except Exception:  # noqa: BLE001
            continue
        if not cl:
            continue
        joined = " ".join(str(c) for c in cl).lower()
        if "main.py" in joined and root_tag in joined:
            try:
                return int(p.info["pid"])
            except Exception:  # noqa: BLE001
                return None
    return None


# ---------- 状态：哪些雷神会话已经处理过 ----------

def _load_state() -> dict:
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            return d
    except Exception:  # noqa: BLE001
        pass
    return {}


def _save_state(state: dict) -> None:
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
        os.replace(tmp, STATE_PATH)
    except Exception:  # noqa: BLE001
        pass


def launch(minimized: bool = True) -> bool:
    """把主程序拉起来（最小化）。"""
    args = [_pythonw(), MAIN_PY]
    if minimized:
        args.append("--minimized")
    # DETACHED_PROCESS：看门狗被结束/注销时不连带杀掉主程序
    # CREATE_NEW_PROCESS_GROUP：不受同一控制台的 Ctrl+C 影响
    flags = 0x00000008 | 0x00000200
    try:
        subprocess.Popen(args, cwd=ROOT, close_fds=True, creationflags=flags)
        return True
    except Exception as exc:  # noqa: BLE001
        _log(f"拉起主程序失败：{exc}")
        # 退路：ShellExecuteW 直接起（不会走 UAC，主程序自己会提权）
        try:
            import ctypes

            rc = ctypes.windll.shell32.ShellExecuteW(None, "open", _pythonw(), f'"{MAIN_PY}"', ROOT, 0)
            if rc > 32:
                return True
            _log(f"ShellExecuteW 也失败：{rc}")
        except Exception as exc2:  # noqa: BLE001
            _log(f"ShellExecuteW 异常：{exc2}")
        return False


def once() -> int:
    """单次检查（调试 / 手动补一次）。"""
    sess = leigod_session()
    if not sess:
        _log("--once：雷神没在跑，什么都不做")
        return 0
    pid = main_running()
    if pid:
        where = f"pid={pid}" if pid > 0 else "互斥体已存在"
        _log(f"--once：雷神在跑，守护已在运行（{where}）")
        return 0
    ok = launch()
    _log(f"--once：雷神在跑，已拉起守护（{'成功' if ok else '失败'}）")
    return 0 if ok else 1


def watch(max_iters: int | None = None) -> int:
    if not _acquire():
        _log("已有看门狗在运行，本实例退出")
        return 0

    state = _load_state()
    handled = state.get("handled_session") or 0.0
    gave_up = 0.0
    tries = 0
    last_spawn = 0.0
    was_alive = False

    _log(f"看门狗已启动（上次已处理的雷神会话={handled or '无'}）")

    iters = 0
    while True:
        if max_iters is not None:
            iters += 1
            if iters > max_iters:
                return 0
        time.sleep(POLL_INTERVAL)
        try:
            sess = leigod_session()
        except Exception as exc:  # noqa: BLE001
            _log(f"检查雷神进程出错：{exc}")
            continue

        if not sess:
            if was_alive:
                _log("雷神已退出，等待下次启动")
                was_alive = False
            continue

        if not was_alive:
            was_alive = True
            _log("检测到雷神在运行")

        # 这次会话已经处理过（拉过主程序，或主程序本来就在跑）→ 什么都不做
        if sess == handled or sess == gave_up:
            continue

        try:
            pid = main_running()
        except Exception:  # noqa: BLE001
            pid = None
        if pid:
            handled = sess
            _save_state({"handled_session": handled})
            _log(f"雷神这次会话守护已在运行（pid={pid}），不重复拉起")
            continue

        if time.time() - last_spawn < RESPAWN_GAP:
            continue

        last_spawn = time.time()
        ok = launch()
        if ok:
            handled = sess
            _save_state({"handled_session": handled})
            tries = 0
            _log("检测到雷神启动，已拉起守护（最小化，成功）")
        else:
            tries += 1
            _log(f"拉起守护失败（第 {tries}/{MAX_LAUNCH_TRIES} 次）")
            if tries >= MAX_LAUNCH_TRIES:
                gave_up = sess
                _log("同一会话连续失败，先放弃；下次雷神重启再试")


if __name__ == "__main__":
    # 提权必须发生在拿互斥体之前：否则原进程握着锁不放，提权实例一启动
    # 就因 ERROR_ALREADY_EXISTS 自行退出，等于什么都没做。
    # --once 是调试模式，不提权，方便在控制台看输出。
    if "--once" not in sys.argv and "--no-elevate" not in sys.argv and not _is_admin():
        if _relaunch_as_admin():
            # ShellExecuteW 在部分机器上会阻塞到子进程起好才返回，
            # 派个看门线程兜底，保证原进程一定退干净。
            import threading

            threading.Timer(3.0, lambda: os._exit(0)).start()
            sys.exit(0)

    if "--once" in sys.argv:
        sys.exit(once())
    try:
        sys.exit(watch())
    except KeyboardInterrupt:
        sys.exit(0)
