"""运行形态：源码运行 vs PyInstaller 打包后的 exe。

打包之后没有 python.exe，也没有 .py 脚本，所有「拉起自己」的地方都不能再拼
``pythonw app/main.py`` / ``pythonw app/watcher.py``，必须换成
``LeigodGuard.exe`` 加参数。漏改的后果很隐蔽：不报错、不写日志，
表现就是「雷神启动了，但工具没跟着起来」，或者「点以管理员重启没反应」。

所以这些拼命令、判进程的地方统一收口到这里，其它模块只管调用。
"""

from __future__ import annotations

import os
import sys

# PyInstaller 打包后会在进程里设 sys.frozen = True
IS_FROZEN = bool(getattr(sys, "frozen", False))

# 源码模式：app/ 目录
_SOURCE_APP_DIR = os.path.dirname(os.path.abspath(__file__))

if IS_FROZEN:
    # 打包后 __file__ 指向解包目录（_internal），不能拿来推数据目录。
    # exe 所在目录才是「安装目录」：data/ 写在这里，用户卸载/备份都看得见。
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
    ROOT = APP_DIR
    # 只读资源（frontend/dist、assets）被 PyInstaller 放进 _internal，
    # 和可写的 data/ 不是一个地方，必须分开算。
    RESOURCE_DIR = getattr(sys, "_MEIPASS", APP_DIR)
else:
    APP_DIR = _SOURCE_APP_DIR
    ROOT = os.path.dirname(APP_DIR)
    RESOURCE_DIR = ROOT

MAIN_PY = os.path.join(APP_DIR, "main.py")
WATCHER_PY = os.path.join(APP_DIR, "watcher.py")

_EXE = os.path.abspath(sys.executable) if IS_FROZEN else ""
# 命令行里不一定有全路径：用户双击、`start "" LeigodGuard.exe` 之类只留文件名。
# 只按全路径匹配会漏掉这些情况，所以两者都认。
_EXE_NAME = os.path.basename(_EXE).lower()


def gui_exe() -> str:
    """不弹黑框的解释器。打包后就是本 exe 自己。"""
    if IS_FROZEN:
        return _EXE
    exe = sys.executable or ""
    if exe.lower().endswith("python.exe"):
        candidate = exe[: -len("python.exe")] + "pythonw.exe"
        if os.path.isfile(candidate):
            return candidate
    return exe


def main_cmd(extra: list[str] | tuple[str, ...] = ()) -> list[str]:
    """拉起主程序用的 argv。"""
    if IS_FROZEN:
        return [_EXE, *extra]
    return [gui_exe(), MAIN_PY, *extra]


def watcher_cmd(extra: list[str] | tuple[str, ...] = ()) -> list[str]:
    """拉起看门狗用的 argv（exe 版靠 --watcher 区分身份）。"""
    if IS_FROZEN:
        return [_EXE, "--watcher", *extra]
    return [gui_exe(), WATCHER_PY, *extra]


def main_params(extra: list[str] | tuple[str, ...] = ()) -> str:
    """ShellExecuteW 的 parameters：源码模式要先给脚本路径。"""
    parts = [] if IS_FROZEN else [MAIN_PY]
    return subprocess_quote([*parts, *extra])


def watcher_params(extra: list[str] | tuple[str, ...] = ()) -> str:
    parts = ["--watcher"] if IS_FROZEN else [WATCHER_PY]
    return subprocess_quote([*parts, *extra])


def subprocess_quote(args: list[str]) -> str:
    """等价于 subprocess.list2cmdline，自己实现避免顶层 import。"""
    import subprocess

    return subprocess.list2cmdline(args)


def _joined(cmdline) -> str:
    try:
        return " ".join(str(c) for c in (cmdline or []))
    except Exception:  # noqa: BLE001
        return ""


def _is_self_exe(joined: str) -> bool:
    if not joined:
        return False
    if _EXE.lower() in joined:
        return True
    return bool(_EXE_NAME) and _EXE_NAME in joined


def is_watcher_cmdline(cmdline) -> bool:
    """这条命令行是不是看门狗。"""
    joined = _joined(cmdline).lower()
    if not joined:
        return False
    if IS_FROZEN:
        return _is_self_exe(joined) and "--watcher" in joined
    return "watcher.py" in joined and ROOT.lower() in joined


def is_main_cmdline(cmdline) -> bool:
    """这条命令行是不是主程序（排除本 exe 的看门狗身份）。"""
    joined = _joined(cmdline).lower()
    if not joined:
        return False
    if IS_FROZEN:
        return _is_self_exe(joined) and "--watcher" not in joined
    return "main.py" in joined and "watcher.py" not in joined and ROOT.lower() in joined
