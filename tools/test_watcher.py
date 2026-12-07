# -*- coding: utf-8 -*-
"""看门狗逻辑自测（不真的启动进程）。

重点验证：
  1. 雷神一直开着时不会反复拉起（否则用户关不掉主程序）
  2. 只在"雷神刚出现"的上升沿拉起一次
  3. 主程序已经在跑时不重复拉起
  4. 启动时雷神已在跑 → 补一次
  5. 拉起失败不崩，下一轮还能再试
  6. py_compile 之外的真机识别（--once 已单独跑）

跑法：.venv\\Scripts\\python.exe tools\\test_watcher.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))

import watcher  # noqa: E402

FAILS: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(("  OK   " if cond else "  FAIL ") + name + (f"  -> {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def run(seq, main_pid=None, launch_ok=True):
    """按给定序列跑一轮，返回每次 launch 的调用情况。"""
    state = {"i": 0, "spawn": 0, "log": []}

    def fake_leigod():
        i = min(state["i"], len(seq) - 1)
        v = seq[i]
        state["i"] += 1
        return v

    def fake_main():
        return main_pid

    def fake_launch(minimized=True):
        state["spawn"] += 1
        state["log"].append(("spawn", minimized))
        return launch_ok

    real = (watcher.leigod_running, watcher.main_running, watcher.launch,
            watcher.time.sleep, watcher._acquire, watcher._log)
    watcher.leigod_running = fake_leigod
    watcher.main_running = fake_main
    watcher.launch = fake_launch
    watcher.time.sleep = lambda s: None
    watcher._acquire = lambda: True
    watcher._log = lambda m: state["log"].append(("log", m))
    try:
        watcher.watch(max_iters=len(seq) - 1)
    finally:
        (watcher.leigod_running, watcher.main_running, watcher.launch,
         watcher.time.sleep, watcher._acquire, watcher._log) = real
    return state


def t_rising_edge():
    print("[1] 雷神从无到有 -> 拉起一次")
    # watch() 先取一次 was=False，之后每轮取一次
    s = run([False, False, True, True, True])
    check("只拉起一次", s["spawn"] == 1, str(s["spawn"]))
    check("带 --minimized", all(m for k, m in s["log"] if k == "spawn"))


def t_stays_open():
    print("[2] 雷神一直开着 -> 不反复拉起（保证能关掉程序）")
    s = run([True, True, True, True, True])
    # 启动时 was=True 且 main 没跑 -> 补一次；之后不再拉起
    check("只补一次", s["spawn"] == 1, str(s["spawn"]))


def t_main_already_running():
    print("[3] 主程序已在跑 -> 一次都不拉")
    s = run([False, False, True, True], main_pid=4321)
    check("没有 spawn", s["spawn"] == 0, str(s["spawn"]))


def t_startup_catchup():
    print("[4] 启动时雷神已在跑且主程序没跑 -> 立即补一次")
    s = run([True, True, True], main_pid=None)
    check("补了一次", s["spawn"] == 1, str(s["spawn"]))


def t_off_again_on_again():
    print("[5] 雷神关掉再开（间隔足够）-> 再拉一次")
    real_time = watcher.time.time
    fake = {"t": 1000.0}

    def tick():
        fake["t"] += 10.0
        return fake["t"]

    watcher.time.time = tick
    try:
        s = run([False, True, False, True])
    finally:
        watcher.time.time = real_time
    check("两次上升沿拉两次", s["spawn"] == 2, str(s["spawn"]))


def t_launch_fail_no_crash():
    print("[6] 拉起失败不崩")
    s = run([False, True, True], launch_ok=False)
    check("尝试过且没异常", s["spawn"] >= 1)


def t_respawn_gap():
    print("[7] 20 秒内不重复 spawn（频繁开关雷神时）")
    real_time = watcher.time.time
    fake = {"t": 1000.0}
    watcher.time.time = lambda: fake["t"]
    try:
        s = run([False, True, False, True, False, True])
    finally:
        watcher.time.time = real_time
    check("同一时刻只拉一次", s["spawn"] == 1, str(s["spawn"]))


if __name__ == "__main__":
    for fn in (
        t_rising_edge, t_stays_open, t_main_already_running, t_startup_catchup,
        t_off_again_on_again, t_launch_fail_no_crash, t_respawn_gap,
    ):
        fn()
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} -> {FAILS}")
        sys.exit(1)
    print("ALL PASS")
