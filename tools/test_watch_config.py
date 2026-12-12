"""看门狗开关与配置同步的回归测试（不依赖 schtasks / 真实进程）。"""

import io
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, "app")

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


def make_cfg():
    """在临时目录里造一个 Config，避免动到真实 data/ 下的任何文件。

    注意：cfgmod 里 CONFIG_PATH / DATA_DIR / EVENTS_PATH 等都是模块级常量，
    reset("all") 会走 clear_events() 直接用 EVENTS_PATH —— 只改前两个的话，
    测试会把用户真实的事件历史清空（踩过）。
    """
    import config as cfgmod

    tmp = tempfile.mkdtemp(prefix="leigod_cfg_")
    saved = {
        name: getattr(cfgmod, name)
        for name in ("CONFIG_PATH", "DATA_DIR", "EVENTS_PATH",
                     "PENDING_PAUSE_PATH", "SESSION_PATH")
        if hasattr(cfgmod, name)
    }
    cfgmod.CONFIG_PATH = os.path.join(tmp, "config.json")
    cfgmod.DATA_DIR = tmp
    if hasattr(cfgmod, "EVENTS_PATH"):
        cfgmod.EVENTS_PATH = os.path.join(tmp, "events.jsonl")
    if hasattr(cfgmod, "PENDING_PAUSE_PATH"):
        cfgmod.PENDING_PAUSE_PATH = os.path.join(tmp, "pending_pause.json")
    if hasattr(cfgmod, "SESSION_PATH"):
        cfgmod.SESSION_PATH = os.path.join(tmp, "session.json")
    c = cfgmod.Config()
    return c, cfgmod, tmp, saved


def restore_cfg(cfgmod, tmp, saved):
    for name, value in saved.items():
        setattr(cfgmod, name, value)
    shutil.rmtree(tmp, ignore_errors=True)


def t1_default_is_false():
    print("[1] DEFAULTS 里有 watch_leigod，且默认关闭")
    import config as cfgmod

    check("DEFAULTS 含 watch_leigod", "watch_leigod" in cfgmod.DEFAULTS)
    check("默认值为 False", cfgmod.DEFAULTS.get("watch_leigod") is False)


def t2_persist_roundtrip():
    print("[2] 写入 True -> 重新加载仍是 True（这是之前的 bug）")
    c, cfgmod, tmp, saved = make_cfg()
    try:
        check("初始为 False", c.get("watch_leigod") is False)
        c.set("watch_leigod", True)
        raw = json.load(io.open(cfgmod.CONFIG_PATH, encoding="utf-8"))
        check("已落盘", raw.get("watch_leigod") is True)
        c2 = cfgmod.Config()
        check("重新加载仍为 True", c2.get("watch_leigod") is True)
    finally:
        restore_cfg(cfgmod, tmp, saved)


def t3_reset_all_turns_off():
    print("[3] 完全重置把 watch_leigod 关掉")
    c, cfgmod, tmp, saved = make_cfg()
    try:
        c.set("watch_leigod", True)
        c.reset("all")
        check("重置后为 False", c.get("watch_leigod") is False)
        raw = json.load(io.open(cfgmod.CONFIG_PATH, encoding="utf-8"))
        check("落盘也是 False", raw.get("watch_leigod") is False)
    finally:
        restore_cfg(cfgmod, tmp, saved)


def t4_reset_settings_keeps_it():
    print("[4] 只重置参数时，不该动看门狗开关")
    c, cfgmod, tmp, saved = make_cfg()
    try:
        c.set("watch_leigod", True)
        c.reset("settings")
        check("仍为 True", c.get("watch_leigod") is True)
    finally:
        restore_cfg(cfgmod, tmp, saved)


def t5_monitor_gate():
    print("[5] monitor 互保只在开关打开时动作")
    import monitor

    class FakeCfg:
        def __init__(self, on):
            self.on = on
            self.events = []

        def get(self, key, default=None):
            if key == "watch_leigod":
                return self.on
            return default

        def add_event(self, *a, **k):
            self.events.append(a)

    m = monitor.Monitor.__new__(monitor.Monitor)
    m.cfg = FakeCfg(False)
    m._watch_checked_at = 0.0
    called = []
    import autostart as a

    old = a.start_watcher_now
    a.start_watcher_now = lambda: called.append(1) or True
    try:
        m._ensure_watcher()
        check("开关关闭时不拉起", not called)
        m.cfg = FakeCfg(True)
        m._watch_checked_at = 0.0
        # 已经有看门狗时不该重复拉起
        old_probe = a.watch_process_running
        a.watch_process_running = lambda: 1234
        m._ensure_watcher()
        check("已在运行时不重复拉起", not called)
        # 没有看门狗时应当补起来
        a.watch_process_running = lambda: None
        m._watch_checked_at = 0.0
        m._ensure_watcher()
        check("缺失时补起", len(called) == 1)
        # 节流：60 秒内不再查
        a.watch_process_running = lambda: None
        m._ensure_watcher()
        check("60 秒内不重复检查", len(called) == 1)
        a.watch_process_running = old_probe
    finally:
        a.start_watcher_now = old


def t6_elevate_gate():
    print("[6] 看门狗提权入口的条件判断")
    import watcher

    check("_is_admin 可调用", callable(watcher._is_admin))
    check("_relaunch_as_admin 可调用", callable(watcher._relaunch_as_admin))
    # --once 是调试模式，源码里应当排除它
    src = io.open("app/watcher.py", encoding="utf-8").read()
    check("--once 不提权", '"--once" not in sys.argv' in src)
    # 入口已收进 main()，断言改成「提权在 watch() 之前」
    check("提权在拿互斥体之前", src.index("_relaunch_as_admin()") < src.index("return watch()"))


def main():
    t1_default_is_false()
    t2_persist_roundtrip()
    t3_reset_all_turns_off()
    t4_reset_settings_keeps_it()
    t5_monitor_gate()
    t6_elevate_gate()
    print()
    print(f"{'ALL PASS' if FAIL == 0 else f'{FAIL} FAILED'}  ({OK} ok / {FAIL} fail)")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
