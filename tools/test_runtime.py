# -*- coding: utf-8 -*-
"""运行形态（源码 / 打包 exe）的命令拼接与进程判定。

打包版最容易出的问题是「静默失效」：看门狗、开机自启、提权重启这三条路
都靠「拼一条能拉起自己的命令行」，拼错了不会报错，只是拉不起来。
所以这里把两种形态都钉死。
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))

import runtime  # noqa: E402

passed = 0
failed = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global passed, failed
    if cond:
        passed += 1
        print(f"  OK   {name}")
    else:
        failed += 1
        print(f"  FAIL {name}" + (f"  ({detail})" if detail else ""))


def t1_source_mode() -> None:
    print("[1] 源码运行")
    check("IS_FROZEN=False", runtime.IS_FROZEN is False)
    check("main_cmd 指向 app/main.py", runtime.main_cmd()[-1].endswith("main.py"), runtime.main_cmd())
    check("watcher_cmd 指向 app/watcher.py", runtime.watcher_cmd()[-1].endswith("watcher.py"))
    check("main_cmd 能带参数", runtime.main_cmd(["--minimized"])[-1] == "--minimized")
    check("可写目录与资源目录同源", runtime.RESOURCE_DIR == runtime.ROOT)
    check(
        "识别源码主程序",
        runtime.is_main_cmdline([runtime.main_cmd()[0], runtime.main_cmd()[1]]),
    )
    check(
        "识别源码看门狗",
        runtime.is_watcher_cmdline([runtime.watcher_cmd()[0], runtime.watcher_cmd()[1]]),
    )
    check("源码主程序不算看门狗", not runtime.is_watcher_cmdline(runtime.main_cmd()))


def t2_frozen_mode() -> None:
    print("[2] 打包后的 exe（模拟）")
    saved = (runtime.IS_FROZEN, runtime._EXE, runtime._EXE_NAME)
    try:
        exe = r"C:\somewhere\LeigodGuard\LeigodGuard.exe"
        runtime.IS_FROZEN = True
        runtime._EXE = exe
        runtime._EXE_NAME = "leigodguard.exe"

        check("main_cmd 就是 exe 本身", runtime.main_cmd() == [exe], runtime.main_cmd())
        check("main_cmd 不再带脚本路径", not any(a.endswith(".py") for a in runtime.main_cmd()))
        check("watcher_cmd 靠 --watcher 区分", runtime.watcher_cmd() == [exe, "--watcher"])
        check("提权参数不带脚本路径", runtime.main_params(["--minimized"]) == "--minimized")
        check("看门狗提权参数带 --watcher", runtime.watcher_params() == "--watcher")

        # 关键：双击/start 启动时命令行里只有文件名，没有全路径
        check("裸名主程序被认出来", runtime.is_main_cmdline(["LeigodGuard.exe", "--minimized"]))
        check("裸名主程序不算看门狗", not runtime.is_watcher_cmdline(["LeigodGuard.exe"]))
        check("裸名看门狗被认出来", runtime.is_watcher_cmdline(["LeigodGuard.exe", "--watcher"]))
        check("裸名看门狗不算主程序", not runtime.is_main_cmdline(["LeigodGuard.exe", "--watcher"]))
        check("全路径主程序被认出来", runtime.is_main_cmdline([exe]))
        check("全路径看门狗被认出来", runtime.is_watcher_cmdline([exe, "--watcher"]))
        check("别的程序不误判", not runtime.is_main_cmdline(["svchost.exe", "-k", "netsvcs"]))
        check("空命令行不误判", not runtime.is_main_cmdline([]) and not runtime.is_watcher_cmdline(None))
    finally:
        runtime.IS_FROZEN, runtime._EXE, runtime._EXE_NAME = saved


def t3_command_strings() -> None:
    print("[3] 计划任务/Run 项用的命令行字符串")
    s_main = runtime.subprocess_quote(runtime.main_cmd())
    s_watch = runtime.subprocess_quote(runtime.watcher_cmd())
    check("主程序命令含 main.py", "main.py" in s_main, s_main)
    check("看门狗命令含 watcher.py", "watcher.py" in s_watch, s_watch)
    # 解压到 Program Files 这类带空格目录时必须加引号，否则 cmd 会把路径拆成两段
    spaced = runtime.subprocess_quote([r"C:\Program Files\LeigodGuard\LeigodGuard.exe", "--watcher"])
    check("含空格路径被引号包裹", spaced == r'"C:\Program Files\LeigodGuard\LeigodGuard.exe" --watcher', spaced)
    check("不带空格的路径不加多余引号", '"' not in runtime.subprocess_quote([r"C:\x\a.exe"]))


def t4_real_autostart() -> None:
    print("[4] autostart 与 watcher 真的用了 runtime")
    import autostart
    import watcher

    check("autostart.command 命中 main_cmd", "main.py" in autostart.command(), autostart.command())
    check("autostart.watch_command 命中 watcher", "watcher.py" in autostart.watch_command())
    check("watcher.ROOT 与 runtime 一致", watcher.ROOT == runtime.ROOT)
    check(
        "watcher.launch 拼的是同一条命令",
        watcher.runtime.main_cmd(["--minimized"]) == runtime.main_cmd(["--minimized"]),
    )


def main() -> int:
    t1_source_mode()
    t2_frozen_mode()
    t3_command_strings()
    t4_real_autostart()
    print(f"\n通过 {passed} 项，失败 {failed} 项")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
