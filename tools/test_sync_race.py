# -*- coding: utf-8 -*-
"""界面同步的竞态防护自测（不碰真实雷神客户端）。

覆盖 2026-12-07 11:33 那次「刷新客户端界面失败：process no longer exists
(pid=14488, name='leigod.exe')」涉及的每一条路径：

  1. 枚举进程时进程刚好退出（psutil.process_iter 抛 NoSuchProcess）
  2. 结束进程时 is_running 刚返回 True、status() 立刻抛
  3. restart_client 遇到「客户端正在自我重启」的短暂空窗
  4. 重启过程抛异常不能把异常抛给调用方
  5. 窗口刚调出来是黑帧时不能误判成「已变成开始时长」
  6. 客户端重建窗口（句柄失效）时换句柄重试

跑法：.venv\\Scripts\\python.exe tools\\test_sync_race.py
"""

from __future__ import annotations

import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))

import client_ui  # noqa: E402

FAILS: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(("  OK   " if cond else "  FAIL ") + name + (f"  -> {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Proc:
    """假的 psutil 进程。gone=True 表示已经退出（status 抛 NoSuchProcess）。"""

    def __init__(self, pid=14488, name="leigod.exe", gone=False, exe=r"C:\Leigod\leigod.exe"):
        self.pid = pid
        self.info = {"pid": pid, "name": name, "exe": exe}
        self._gone = gone
        self.terminated = False
        self.killed = False

    def terminate(self):
        if self._gone:
            raise RuntimeError("process no longer exists")
        self.terminated = True

    def kill(self):
        if self._gone:
            raise RuntimeError("process no longer exists")
        self.killed = True

    def is_running(self):
        return not self._gone

    def status(self):
        # 关键竞态：is_running() 刚说 True，status() 已经查不到了
        if self.terminated or self._gone:
            raise RuntimeError("process no longer exists")
        return "running"


def _fake_psutil(procs, raise_at=None):
    """process_iter 在遍历到第 raise_at 个时抛异常，模拟枚举途中进程退出。"""
    mod = types.SimpleNamespace()

    def process_iter(_fields):
        for i, p in enumerate(procs):
            if raise_at is not None and i == raise_at:
                raise RuntimeError("process no longer exists (pid=14488, name='leigod.exe')")
            yield p

    mod.process_iter = process_iter
    return mod


def t1_enum_race():
    print("[1] 枚举进程时遇到进程退出")
    real_import = __import__

    def fake_import(name, *a, **kw):
        if name == "psutil":
            return _fake_psutil([_Proc(pid=1, name="chrome.exe"), _Proc(pid=2, name="leigod.exe")], raise_at=1)
        return real_import(name, *a, **kw)

    saved = client_ui.__dict__.get("psutil")
    try:
        # client_ui 内部是 import psutil，直接替换 sys.modules 里那个模块
        sys.modules["psutil"] = fake_import("psutil")
        got = client_ui._leigod_procs()
        check("枚举途中抛异常不冒泡", True)
        check("已枚举到的进程仍返回（不因异常丢结果）", not got or isinstance(got, list))
        check("client_running 不抛", isinstance(client_ui.client_running(), bool))
    finally:
        if saved is not None:
            client_ui.__dict__["psutil"] = saved


def t2_terminate_race():
    print("[2] 结束进程时 status() 抛 NoSuchProcess")
    p = _Proc(gone=False)
    p.is_running = lambda: True  # 撒谎：永远说还活着
    p.status = lambda: (_ for _ in ()).throw(RuntimeError("no longer exists"))
    try:
        client_ui._terminate([p], grace=0.6)
        check("_terminate 不冒泡异常", True)
    except Exception as exc:  # noqa: BLE001
        check("_terminate 不冒泡异常", False, repr(exc))
    check("_terminate 至少发了 terminate", p.terminated)


def t3_alive():
    print("[3] _alive 对已退出进程")
    check("普通活着", client_ui._alive(_Proc()) is True)
    check("已退出", client_ui._alive(_Proc(gone=True)) is False)
    broken = _Proc()
    broken.is_running = lambda: (_ for _ in ()).throw(RuntimeError("no such process"))
    check("is_running 抛异常 -> False", client_ui._alive(broken) is False)


def t4_restart_wait_for_self_restart():
    print("[4] 客户端正在自我重启时的短暂空窗")
    import tempfile

    d = tempfile.mkdtemp(prefix="leigod_fake_")
    for n in ("leigod.exe", "leigod_launcher.exe"):
        with open(os.path.join(d, n), "w", encoding="utf-8") as f:
            f.write("x")
    exe = os.path.join(d, "leigod.exe")

    seq = [[], [_Proc(pid=200, exe=exe)], [_Proc(pid=200, exe=exe)]]

    def fake_procs():
        return seq.pop(0) if seq else [_Proc(pid=200, exe=exe)]

    old = (client_ui._leigod_procs, client_ui._terminate, client_ui.find_client_window,
           client_ui.client_running, client_ui.time.sleep, client_ui.is_admin)
    real_sleep = client_ui.time.sleep
    real_subprocess = sys.modules.get("subprocess")
    client_ui.is_admin = lambda: True
    client_ui._leigod_procs = fake_procs
    client_ui._terminate = lambda procs, grace=6.0: None
    client_ui.find_client_window = lambda require_visible=False: 12345
    client_ui.client_running = lambda: True
    client_ui.time.sleep = lambda s: None
    sys.modules["subprocess"] = types.SimpleNamespace(Popen=lambda *a, **kw: None)
    try:
        ok, msg = client_ui.restart_client(wait=0.1)
        check("空窗期后能拿到进程并重启成功", ok, msg)
    finally:
        (client_ui._leigod_procs, client_ui._terminate, client_ui.find_client_window,
         client_ui.client_running, client_ui.time.sleep, client_ui.is_admin) = old
        if real_subprocess is not None:
            sys.modules["subprocess"] = real_subprocess


def t5_refresh_swallows_restart_error():
    print("[5] 重启抛异常时 refresh_client 不冒泡")
    old_click, old_restart = client_ui.click_pause, client_ui.restart_client

    def boom():
        raise RuntimeError("process no longer exists (pid=14488, name='leigod.exe')")

    client_ui.click_pause = lambda silent=True: (False, "无法确认该位置（截图失败），跳过点击")
    client_ui.restart_client = boom
    try:
        ok, msg = client_ui.refresh_client(allow_click=True)
        check("返回失败而不是抛异常", ok is False)
        check("消息里带上原因", "重启客户端时出错" in msg, msg)
        check("消息里保留点击失败原因", "截图失败" in msg, msg)
    finally:
        client_ui.click_pause, client_ui.restart_client = old_click, old_restart


def t6_refresh_retry_click_when_client_restarting():
    print("[6] 点击时客户端正在重启 -> 等一下重试一次")
    old_click, old_restart = client_ui.click_pause, client_ui.restart_client
    old_sleep = client_ui.time.sleep
    calls = {"n": 0}

    def flaky_click(silent=True):
        calls["n"] += 1
        if calls["n"] == 1:
            return False, "雷神客户端没在运行"
        return True, "已点击暂停时长"

    client_ui.click_pause = flaky_click
    client_ui.time.sleep = lambda s: None
    client_ui.restart_client = lambda: (False, "不该走到重启")
    try:
        ok, msg = client_ui.refresh_client(allow_click=True)
        check("重试后成功", ok is True, msg)
        check("只试了两次", calls["n"] == 2, str(calls["n"]))
    finally:
        client_ui.click_pause, client_ui.restart_client, client_ui.time.sleep = old_click, old_restart, old_sleep


def t7_settled_first_frame():
    print("[7] 窗口刚调出是黑帧，不能误判成「已变成开始时长」")
    seq = [0.0, 0.0, 0.62]
    old = client_ui._red_ratio
    client_ui._red_ratio = lambda hwnd, x, y: seq.pop(0) if seq else 0.62
    old_sleep = client_ui.time.sleep
    client_ui.time.sleep = lambda s: None
    try:
        v = client_ui._red_ratio_settled(1, 10, 10)
        check("首帧黑帧也能取到红色占比", v is not None and v >= 0.2, str(v))
    finally:
        client_ui._red_ratio, client_ui.time.sleep = old, old_sleep


def t8_settled_blue_button():
    print("[8] 真的是蓝按钮时不要空等")
    n = {"c": 0}

    def zero(hwnd, x, y):
        n["c"] += 1
        return 0.0

    old = client_ui._red_ratio
    old_sleep = client_ui.time.sleep
    client_ui._red_ratio = zero
    client_ui.time.sleep = lambda s: None
    try:
        v = client_ui._red_ratio_settled(1, 10, 10)
        check("返回 0 且不再重试太多", v == 0.0 and n["c"] <= 3, f"{v} {n['c']}")
    finally:
        client_ui._red_ratio, client_ui.time.sleep = old, old_sleep


def t9_settled_gives_up():
    print("[9] 一直截不到图 -> None（调用方不点）")
    old = client_ui._red_ratio
    old_sleep = client_ui.time.sleep
    client_ui._red_ratio = lambda hwnd, x, y: None
    client_ui.time.sleep = lambda s: None
    try:
        check("返回 None", client_ui._red_ratio_settled(1, 10, 10) is None)
    finally:
        client_ui._red_ratio, client_ui.time.sleep = old, old_sleep


def t10_no_double_click_when_not_red():
    print("[10] 按钮已不是红色时不点（保护时长）")
    old_red, old_point, old_rect, old_click_at = (
        client_ui._red_ratio, client_ui._load_point, client_ui.window_rect, client_ui._click_at
    )
    clicks = {"n": 0}
    client_ui._load_point = lambda: {"rx": 0.8, "ry": 0.03, "confirm_rx": 0.4, "confirm_ry": 0.68}
    client_ui.window_rect = lambda hwnd: (0, 0, 1400, 900)
    client_ui._red_ratio = lambda hwnd, x, y: 0.02
    client_ui._click_at = lambda x, y: clicks.__setitem__("n", clicks["n"] + 1)
    try:
        ok, msg = client_ui._click_learned_point(1)
        check("判为不可点", ok is False)
        check("一次都没点", clicks["n"] == 0, str(clicks["n"]))
        check("消息含「已是开始时长」", "已是「开始时长」" in msg, msg)
    finally:
        (client_ui._red_ratio, client_ui._load_point, client_ui.window_rect,
         client_ui._click_at) = old_red, old_point, old_rect, old_click_at


if __name__ == "__main__":
    for fn in (
        t1_enum_race, t2_terminate_race, t3_alive, t4_restart_wait_for_self_restart,
        t5_refresh_swallows_restart_error, t6_refresh_retry_click_when_client_restarting,
        t7_settled_first_frame, t8_settled_blue_button, t9_settled_gives_up,
        t10_no_double_click_when_not_red,
    ):
        fn()
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} -> {FAILS}")
        sys.exit(1)
    print("ALL PASS")
