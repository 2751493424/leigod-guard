# -*- coding: utf-8 -*-
"""看门狗逻辑自测（不真的启动进程）。

重点验证「按雷神会话判定」的新逻辑：
  1. 第一次看到某个会话 → 拉起一次
  2. 同一会话、用户手动关掉主程序 → 不再拉起（否则永远关不掉）
  3. 雷神重启（会话时间戳变了，且中间没观察到"退出"）→ 再拉起一次
     ← 这条就是 2026-12-07 14:18 漏拉起的回归用例
  4. 主程序已在跑 → 不拉起，但把会话记为已处理
  5. 雷神没开 → 什么都不做
  6. 同一会话连续失败 3 次 → 放弃，不再无限重试
  7. RESPAWN_GAP 内不重复 spawn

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


def run(seq, main_pid=None, launch_ok=True, start_state=None, advance=10.0):
    """按给定会话序列跑一轮。

    seq 里每项是该轮 leigod_session() 的返回值（None 表示雷神没开）。
    """
    st = {"i": 0, "spawn": 0, "logs": [], "state": dict(start_state or {})}
    clock = {"t": 1000.0}

    def fake_session():
        i = min(st["i"], len(seq) - 1)
        v = seq[i]
        st["i"] += 1
        return v

    def fake_main():
        return main_pid

    def fake_launch(minimized=True):
        st["spawn"] += 1
        st["logs"].append(("spawn", minimized))
        return launch_ok

    def fake_time():
        clock["t"] += advance
        return clock["t"]

    real = (watcher.leigod_session, watcher.main_running, watcher.launch,
            watcher.time.sleep, watcher.time.time, watcher._acquire,
            watcher._log, watcher._load_state, watcher._save_state)
    watcher.leigod_session = fake_session
    watcher.main_running = fake_main
    watcher.launch = fake_launch
    watcher.time.sleep = lambda s: None
    watcher.time.time = fake_time
    watcher._acquire = lambda: True
    watcher._log = lambda m: st["logs"].append(("log", m))
    watcher._load_state = lambda: dict(st["state"])
    watcher._save_state = lambda d: st["state"].update(d)
    try:
        watcher.watch(max_iters=len(seq))
    finally:
        (watcher.leigod_session, watcher.main_running, watcher.launch,
         watcher.time.sleep, watcher.time.time, watcher._acquire,
         watcher._log, watcher._load_state, watcher._save_state) = real
    return st


def t_first_session():
    print("[1] 第一次看到会话 -> 拉起一次")
    s = run([1000.0, 1000.0, 1000.0])
    check("只拉起一次", s["spawn"] == 1, str(s["spawn"]))
    check("带 --minimized", all(m for k, m in s["logs"] if k == "spawn"))
    check("会话已记入 state", s["state"].get("handled_session") == 1000.0, str(s["state"]))


def t_user_closed_app():
    print("[2] 同一会话、用户关掉主程序 -> 不反复拉起")
    s = run([1000.0] * 6, start_state={"handled_session": 1000.0})
    check("一次都不拉", s["spawn"] == 0, str(s["spawn"]))


def t_leigod_restart():
    print("[3] 雷神重启（会话变了、中间没观察到退出）-> 再拉一次  ← 回归用例")
    s = run([1000.0, 1000.0, 2000.0, 2000.0], start_state={"handled_session": 1000.0})
    check("新的那次会话拉起了", s["spawn"] == 1, str(s["spawn"]))
    check("state 更新到新会话", s["state"].get("handled_session") == 2000.0, str(s["state"]))


def t_restart_twice():
    print("[3b] 连续重启两次 -> 拉两次")
    s = run([1000.0, 2000.0, 3000.0], start_state={"handled_session": 1000.0})
    check("两次重启各拉一次", s["spawn"] == 2, str(s["spawn"]))


def t_main_already_running():
    print("[4] 主程序已在跑 -> 不拉，但记为已处理")
    s = run([1000.0, 1000.0], main_pid=4321)
    check("没有 spawn", s["spawn"] == 0, str(s["spawn"]))
    check("会话被标记已处理", s["state"].get("handled_session") == 1000.0, str(s["state"]))


def t_no_leigod():
    print("[5] 雷神没开 -> 什么都不做")
    s = run([None, None, None], start_state={"handled_session": 1000.0})
    check("没有 spawn", s["spawn"] == 0, str(s["spawn"]))
    check("state 未被改写", s["state"].get("handled_session") == 1000.0, str(s["state"]))


def t_give_up_after_failures():
    print("[6] 同一会话连续失败 -> 放弃，不再无限重试")
    s = run([1000.0] * 8, launch_ok=False)
    check(f"最多尝试 {watcher.MAX_LAUNCH_TRIES} 次", s["spawn"] == watcher.MAX_LAUNCH_TRIES, str(s["spawn"]))


def t_respawn_gap():
    print("[7] RESPAWN_GAP 内不重复 spawn")
    s = run([1000.0] * 6, advance=1.0)  # 每轮只推进 1 秒，远小于 8 秒
    check("只拉一次", s["spawn"] == 1, str(s["spawn"]))


if __name__ == "__main__":
    for fn in (
        t_first_session, t_user_closed_app, t_leigod_restart, t_restart_twice,
        t_main_already_running, t_no_leigod, t_give_up_after_failures, t_respawn_gap,
    ):
        fn()
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} -> {FAILS}")
        sys.exit(1)
    print("ALL PASS")
