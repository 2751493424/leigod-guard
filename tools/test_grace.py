"""宽限期遇到「新开游戏」时的分流逻辑测试。

用户报的场景：
  退出游戏 A -> 进入宽限期 -> 期间打开了游戏 B。
  B 没被雷神加速  -> 暂停意图不变，宽限期走完照常暂停；
  B 被雷神加速了  -> 取消暂停，切到 B 继续检测。
"""

import sys
import threading
import time

sys.path.insert(0, "app")

import monitor
from monitor import Monitor

OK = 0
FAIL = 0


def check(name, cond, extra=""):
    global OK, FAIL
    if cond:
        OK += 1
        print(f"  OK   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {extra}")


class FakeCfg:
    def __init__(self):
        self.events = []

    def get(self, key, default=None):
        if key == "auto_recover":
            return True
        if key == "grace_seconds":
            return 120
        return default

    def add_event(self, kind, msg=""):
        self.events.append((kind, msg))

    def kinds(self):
        return [k for k, _ in self.events]


def make(state, deadline, paused=None, procs=None, local=None):
    """造一个只跑 tick 状态机的 Monitor（外部依赖全 mock）。"""
    m = Monitor.__new__(Monitor)
    m._lock = threading.RLock()
    m.cfg = FakeCfg()
    m.state = state
    m.grace_deadline = deadline
    m.running_games = []
    m._grace_ignored = []
    m._paused_accel_game = ""
    m._catchup_pending = False
    m._last_auto_try = time.time()
    m.leigod_status = {"paused": paused, "last_error": ""}
    m.accel_status = {}
    m._blind_reported = ""
    m.calls = {"pause": 0, "recover": 0}

    m._ensure_watcher = lambda: None
    m._refresh_info_if_due = lambda: None
    m._maybe_sync_ui = lambda: None
    m._poll_local = lambda: local or {}
    m._snapshot_processes = lambda: procs or {}
    m._match_games = lambda p: [{"name": k.split(".")[0].upper()} for k in (p or {})]
    m._ensure_accelerated_game = lambda *a, **k: None
    m._report_blind = lambda *a: None
    m._try_pause = lambda force=False: m.calls.__setitem__("pause", m.calls["pause"] + 1)
    m._maybe_recover = lambda: m.calls.__setitem__("recover", m.calls["recover"] + 1)
    return m


def accel(name, exes):
    return {"accelerating": True, "game_name": name, "game_processes": exes, "game_id": "id-" + name}


def not_accel():
    return {"accelerating": False, "game_name": "", "game_processes": [], "game_id": ""}


def t1_grace_ignores_unaccelerated():
    print("[1] 宽限期内开未加速游戏 -> 保持宽限期，不暂停也不恢复")
    m = make("grace", time.time() + 60, paused=False,
             procs={"cs2.exe": ""}, local=accel("PUBG", ["tslgame.exe"]))
    m.tick()
    check("状态仍是 grace", m.state == "grace", m.state)
    check("宽限期没被清掉", m.grace_deadline is not None)
    check("没有调暂停", m.calls["pause"] == 0, m.calls)
    check("没有调恢复", m.calls["recover"] == 0, m.calls)
    check("记了 grace_ignored 事件", "grace_ignored" in m.cfg.kinds(), m.cfg.kinds())
    check("running_games 如实显示在跑的 CS2", m.running_games == ["CS2"], m.running_games)


def t2_grace_ignored_dedup():
    print("[2] 同一批未加速游戏连续两轮 -> 事件只记一次")
    m = make("grace", time.time() + 60, paused=False,
             procs={"cs2.exe": ""}, local=accel("PUBG", ["tslgame.exe"]))
    m.tick()
    m.tick()
    n = m.cfg.kinds().count("grace_ignored")
    check("只报一次", n == 1, n)


def t3_grace_deadline_still_fires():
    print("[3] 宽限期已到 + 还在玩未加速游戏 -> 照常暂停")
    m = make("grace", time.time() - 1, paused=False,
             procs={"cs2.exe": ""}, local=accel("PUBG", ["tslgame.exe"]))
    m.tick()
    check("调了一次暂停", m.calls["pause"] == 1, m.calls)


def t4_accelerated_new_game_cancels_grace():
    print("[4] 宽限期内雷神加速了新游戏 -> 取消暂停，切到新游戏")
    m = make("grace", time.time() + 60, paused=False,
             procs={"cs2.exe": ""}, local=accel("CS2", ["cs2.exe"]))
    m.tick()
    check("状态切到 playing", m.state == "playing", m.state)
    check("宽限期被清掉", m.grace_deadline is None)
    check("running_games 是新游戏", m.running_games == ["CS2"], m.running_games)
    check("没有调暂停", m.calls["pause"] == 0, m.calls)
    check("记了 grace_cancelled 事件", "grace_cancelled" in m.cfg.kinds(), m.cfg.kinds())


def t5_paused_playing_unaccelerated_stays_paused():
    print("[5] 已暂停 + 玩未加速游戏 -> 不进 playing、不恢复")
    m = make("idle", None, paused=True,
             procs={"cs2.exe": ""}, local=accel("PUBG", ["tslgame.exe"]))
    m.tick()
    check("状态还是 idle", m.state == "idle", m.state)
    check("没有调恢复", m.calls["recover"] == 0, m.calls)
    check("没有调暂停", m.calls["pause"] == 0, m.calls)


def t6_paused_playing_accelerated_recovers():
    print("[6] 已暂停 + 雷神加速了在跑的游戏 -> 恢复")
    m = make("idle", None, paused=True,
             procs={"cs2.exe": ""}, local=accel("CS2", ["cs2.exe"]))
    m.tick()
    check("状态切到 playing", m.state == "playing", m.state)
    check("调了恢复", m.calls["recover"] == 1, m.calls)


def t7_no_accel_keeps_grace():
    print("[7] 雷神压根没加速任何东西 -> 宽限期照走")
    m = make("grace", time.time() + 60, paused=False,
             procs={"cs2.exe": ""}, local=not_accel())
    m.tick()
    check("状态仍是 grace", m.state == "grace", m.state)
    check("没有调暂停", m.calls["pause"] == 0, m.calls)


def t8_normal_start_regression():
    print("[8] 普通情况：空闲时开游戏 -> 进 playing 并尝试恢复")
    m = make("idle", None, paused=False,
             procs={"cs2.exe": ""}, local=not_accel())
    m.tick()
    check("状态切到 playing", m.state == "playing", m.state)
    check("记了 game_start", "game_start" in m.cfg.kinds(), m.cfg.kinds())
    check("running_games 正确", m.running_games == ["CS2"], m.running_games)


def t9_blind_accel_counts_as_playing():
    print("[9] 客户端没给进程名（blind）-> 保守当成「在玩」，取消宽限期")
    m = make("grace", time.time() + 60, paused=False,
             procs={"cs2.exe": ""}, local=accel("某个游戏", []))
    m.tick()
    check("状态切到 playing", m.state == "playing", m.state)
    check("没有调暂停", m.calls["pause"] == 0, m.calls)


def t10_exit_still_enters_grace():
    print("[10] 回归：游戏全部退出 -> 进宽限期")
    m = make("playing", None, paused=False, procs={}, local=not_accel())
    m.tick()
    check("状态切到 grace", m.state == "grace", m.state)
    check("宽限期开始", m.grace_deadline is not None)
    check("记了 game_exit", "game_exit" in m.cfg.kinds(), m.cfg.kinds())


def t11_stale_accel_no_longer_sticks_in_playing():
    print("[11] 雷神还在加速一个已退出的游戏 + 在玩未加速的游戏 -> 转入宽限期")
    # 用户现场：左侧显示「无畏契约 / CS2 运行中」，右侧一直「游戏运行中」，
    # 而雷神实际在加速的是早就退掉的绝地求生 —— 旧逻辑卡在 PLAYING，永远不暂停。
    m = make("playing", None, paused=False,
             procs={"cs2.exe": ""}, local=accel("绝地求生", ["tslgame.exe"]))
    m.tick()
    check("不再卡在 playing", m.state == "grace", m.state)
    check("宽限期已排上", m.grace_deadline is not None)
    check("没有立刻暂停", m.calls["pause"] == 0, m.calls)
    check("记了 accel_stale", "accel_stale" in m.cfg.kinds(), m.cfg.kinds())
    check("如实显示在跑的游戏", m.running_games == ["CS2"], m.running_games)


def t12_stale_accel_pauses_after_grace():
    print("[12] 上述情形宽限期一到 -> 照常暂停")
    m = make("grace", time.time() - 1, paused=False,
             procs={"cs2.exe": ""}, local=accel("绝地求生", ["tslgame.exe"]))
    m.tick()
    check("调了一次暂停", m.calls["pause"] == 1, m.calls)


def t13_stale_accel_cancelled_when_accelerated():
    print("[13] 上述情形在宽限期内把当前游戏加入雷神加速 -> 取消暂停")
    m = make("grace", time.time() + 60, paused=False,
             procs={"cs2.exe": ""}, local=accel("CS2", ["cs2.exe"]))
    m.tick()
    check("切回 playing", m.state == "playing", m.state)
    check("没有暂停", m.calls["pause"] == 0, m.calls)
    check("记了 grace_cancelled", "grace_cancelled" in m.cfg.kinds(), m.cfg.kinds())


def main():
    for fn in (t1_grace_ignores_unaccelerated, t2_grace_ignored_dedup,
               t3_grace_deadline_still_fires, t4_accelerated_new_game_cancels_grace,
               t5_paused_playing_unaccelerated_stays_paused,
               t6_paused_playing_accelerated_recovers, t7_no_accel_keeps_grace,
               t8_normal_start_regression, t9_blind_accel_counts_as_playing,
               t10_exit_still_enters_grace, t11_stale_accel_no_longer_sticks_in_playing,
               t12_stale_accel_pauses_after_grace, t13_stale_accel_cancelled_when_accelerated):
        fn()
    print()
    print(f"{'ALL PASS' if FAIL == 0 else f'{FAIL} FAILED'}  ({OK} ok / {FAIL} fail)")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
