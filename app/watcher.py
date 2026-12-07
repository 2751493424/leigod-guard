# -*- coding: utf-8 -*-
"""看门狗：雷神一启动，就把「雷神守护」拉起来（最小化在后台）。

为什么要单独一个进程：
  本工具得靠"自己已经在跑"才能监控游戏。可它没跑的时候，没人知道雷神开了。
  所以登录时先起这个极轻的看门狗——它只做一件事：盯着 leigod.exe。

为什么只在"雷神刚出现"那一下拉一次：
  如果雷神一直开着、而用户手动把守护关了，还不停拉起，用户就永远关不掉程序。
  所以只在 leigod.exe 由无到有的上升沿动作一次；之后不管。

设计取舍：
  • 轮询 2 秒 × 一次进程枚举（几毫秒），CPU 基本为 0，比 WMI 永久订阅好装好卸。
  • 用计划任务以最高权限启动（见 autostart.set_watch_enabled）：子进程继承管理员，
    主程序不用再弹 UAC，界面同步才能用。
  • 日志很小，超过 256KB 轮转一份，不会长胖。

手动跑：.venv\\Scripts\\python.exe app\\watcher.py --once   （只检查一次）
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
LOG_PATH = os.path.join(DATA_DIR, "watcher.log")
MAIN_PY = os.path.join(ROOT, "app", "main.py")

LEIGOD_NAMES = {"leigod.exe", "leigod_launcher.exe", "leishensdk.exe"}
# 枚举不到雷神时多久看一次（秒）。2 秒足够快，又不至于老唤醒 CPU。
POLL_INTERVAL = 2.0
# 两次拉起之间至少隔这么久（秒）：防"主程序还在启动、雷神又闪一下"时重复 spawn。
# 不用太长——真的关掉雷神再打开，用户等不了半分钟才看到守护起来。
RESPAWN_GAP = 8.0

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


def leigod_running() -> bool:
    """雷神任意一个进程在不在。psutil 枚举途中遇到进程退出要能扛住。"""
    import psutil

    try:
        it = psutil.process_iter(["pid", "name"])
    except Exception:  # noqa: BLE001
        return False
    while True:
        try:
            p = next(it)
        except StopIteration:
            break
        except Exception:  # noqa: BLE001
            continue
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
    import psutil

    root_tag = ROOT.lower()
    try:
        it = psutil.process_iter(["pid", "name", "cmdline"])
    except Exception:  # noqa: BLE001
        return None
    while True:
        try:
            p = next(it)
        except StopIteration:
            break
        except Exception:  # noqa: BLE001
            continue
        try:
            cl = p.info.get("cmdline") or []
        except Exception:  # noqa: BLE001
            continue
        if not cl:
            continue
        joined = " ".join(str(c) for c in cl).lower()
        if "main.py" in joined and root_tag in joined:
            return int(p.info["pid"])
    return None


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
    if leigod_running():
        pid = main_running()
        if pid:
            where = f"pid={pid}" if pid > 0 else "互斥体已存在"
            _log(f"--once：雷神在跑，守护已在运行（{where}）")
            return 0
        ok = launch()
        _log(f"--once：雷神在跑，已拉起守护（{'成功' if ok else '失败'}）")
        return 0 if ok else 1
    _log("--once：雷神没在跑，什么都不做")
    return 0


def watch(max_iters: int | None = None) -> int:
    if not _acquire():
        _log("已有看门狗在运行，本实例退出")
        return 0

    _log("看门狗已启动")
    was = leigod_running()
    if was and not main_running():
        # 开机时雷神已经在跑（比如它自己就是自启的）：直接补一次
        _log("启动时雷神已在运行，拉起守护")
        launch()

    last_spawn = 0.0
    iters = 0
    while True:
        if max_iters is not None:
            iters += 1
            if iters > max_iters:
                return 0
        time.sleep(POLL_INTERVAL)
        try:
            now = leigod_running()
        except Exception as exc:  # noqa: BLE001
            _log(f"检查雷神进程出错：{exc}")
            continue
        if now and not was:
            pid = main_running()
            if pid:
                _log(f"雷神启动了，守护已在运行（pid={pid}），不重复拉起")
            elif time.time() - last_spawn > RESPAWN_GAP:
                last_spawn = time.time()
                ok = launch()
                _log(f"检测到雷神启动，已拉起守护（最小化，{'成功' if ok else '失败'}）")
            else:
                _log("雷神启动了，但刚拉起过，跳过")
        was = now


if __name__ == "__main__":
    if "--once" in sys.argv:
        sys.exit(once())
    try:
        sys.exit(watch())
    except KeyboardInterrupt:
        sys.exit(0)
