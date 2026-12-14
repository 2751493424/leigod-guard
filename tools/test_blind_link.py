"""「雷神只报了在加速谁、不给进程名」时的判定测试。

用户报的现场：
  雷神日志里只有 `start-acc`（game_name=绝地求生, game_id=106），没有
  `launch-local-game`，所以 `game_processes` 是空的；旧逻辑把「正在加速」直接
  当成「在玩」，于是游戏退了状态还停在 playing，宽限期永远进不去、时长一直烧。

这里验证三条出路：
  ① 同一个游戏以前关联过（accel_ids / accel_names）→ 用它的 exe 验证退出；
  ② 此刻只有一个受监控的游戏在跑 → 当场关联并落盘；
  ③ 实在没有任何线索 → 先信一小会儿，超时按「已退出」走宽限期暂停。
以及：launch_path（sdk-signal 里的 steam://rungameid/578080）能反查目录并合并，
不再把同一个游戏录成两条。
"""

import sys
import threading
import time

sys.path.insert(0, "app")

import leigod_local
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
    """只实现 monitor 用到的那几个方法，语义与真实 Config 保持一致。"""

    def __init__(self, games=None, blind_minutes=30):
        self.games = games or []
        self.blind_minutes = blind_minutes
        self.events = []
        self.added = []

    def get(self, key, default=None):
        if key == "grace_seconds":
            return 5
        if key == "blind_keep_minutes":
            return self.blind_minutes
        if key == "auto_recover":
            return False
        if key == "watch_leigod":
            return False
        return default

    def add_event(self, kind, msg=""):
        self.events.append((kind, msg))

    def kinds(self):
        return [k for k, _ in self.events]

    def find_by_accel(self, accel_name="", accel_id=""):
        name = (accel_name or "").strip().lower()
        aid = str(accel_id or "").strip()
        if aid:
            for game in self.games:
                if aid in [str(x) for x in (game.get("accel_ids") or [])]:
                    return game
        if name:
            for game in self.games:
                if name in {str(x).strip().lower() for x in (game.get("accel_names") or [])}:
                    return game
        return None

    def link_accel(self, game_id, accel_id="", accel_name=""):
        for game in self.games:
            if game.get("id") != game_id:
                continue
            ids = game.setdefault("accel_ids", [])
            if accel_id and str(accel_id) not in [str(x) for x in ids]:
                ids.append(str(accel_id))
            names = game.setdefault("accel_names", [])
            if accel_name and (accel_name.lower() not in {str(n).lower() for n in names}):
                names.append(accel_name)
            return game
        return None

    def add_game(self, game):
        self.added.append(game)
        install = (game.get("install_dir") or "").lower()
        for existing in self.games:
            if install and (existing.get("install_dir") or "").lower() == install:
                exes = set(existing.get("exes") or []) | set(game.get("exes") or [])
                existing["exes"] = sorted(exes)
                return existing
        entry = {
            "id": f"g{len(self.games) + 1}",
            "name": game.get("name"),
            "install_dir": game.get("install_dir") or "",
            "exes": list(game.get("exes") or []),
            "enabled": True,
        }
        self.games.append(entry)
        return entry


PUBG_DIR = "c:\\application\\game\\steam\\steam\\steamapps\\common\\PUBG"


def pubg_entry(**extra):
    entry = {
        "id": "g-pubg",
        "name": "PUBG: BATTLEGROUNDS",
        "install_dir": PUBG_DIR,
        "exes": ["tslgame.exe"],
        "enabled": True,
    }
    entry.update(extra)
    return entry


def make(state="idle", paused=False, procs=None, local=None, games=None,
         blind_minutes=30, deadline=None):
    m = Monitor.__new__(Monitor)
    m._lock = threading.RLock()
    m.cfg = FakeCfg(games if games is not None else [pubg_entry()],
                    blind_minutes=blind_minutes)
    m.state = state
    m.grace_deadline = deadline
    m.running_games = []
    m._grace_ignored = []
    m._paused_accel_game = ""
    m._catchup_pending = False
    m._catchup_reason = ""
    m._last_auto_try = time.time()
    m.leigod_status = {"paused": paused, "last_error": ""}
    m.accel_status = {}
    m._blind_reported = ""
    m._blind_key = ""
    m._blind_since = 0.0
    m._blind_timed_out = False
    m._auto_handled = set()
    m._auto_misses = {}
    m.calls = {"pause": 0, "recover": 0}

    m._ensure_watcher = lambda: None
    m._refresh_info_if_due = lambda: None
    m._maybe_sync_ui = lambda: None
    m._poll_local = lambda: local if local is not None else not_accel()
    m._snapshot_processes = lambda: procs or {}
    m._ensure_accelerated_game = lambda *a, **k: None
    m._try_pause = lambda force=False: m.calls.__setitem__("pause", m.calls["pause"] + 1)
    m._maybe_recover = lambda: m.calls.__setitem__("recover", m.calls["recover"] + 1)

    def match_games(snapshot):
        running = []
        for game in m.cfg.games:
            if not game.get("enabled", True):
                continue
            if any(str(e).lower() in snapshot for e in (game.get("exes") or [])):
                running.append(game)
        return running

    m._match_games = match_games
    return m


def accel(name, exes=None, game_id="106"):
    return {
        "accelerating": True,
        "game_name": name,
        "game_processes": exes or [],
        "game_id": game_id,
    }


def not_accel():
    return {"accelerating": False, "game_name": "", "game_processes": [], "game_id": ""}


def t1_blind_links_only_running_game():
    print("[1] 只报在加速谁 + 唯一在跑的游戏 -> 当场关联，退出后进宽限期")
    procs = {"tslgame.exe": PUBG_DIR + "\\TslGame.exe"}
    m = make(state="idle", paused=False, procs=procs, local=accel("绝地求生"))
    m.tick()
    check("先按在玩处理", m.state == "playing", m.state)
    check("记了 accel_linked", "accel_linked" in m.cfg.kinds(), m.cfg.kinds())
    check("对应关系已落盘", m.cfg.games[0].get("accel_ids") == ["106"],
          m.cfg.games[0].get("accel_ids"))

    # 游戏退出：tslgame.exe 没了
    m.cfg.games[0]["enabled"] = True
    m._snapshot_processes = lambda: {}
    m.tick()
    check("不再卡在 playing", m.state == "grace", m.state)
    check("宽限期已排上", m.grace_deadline is not None)
    check("没有立刻暂停", m.calls["pause"] == 0, m.calls)


def t2_blind_times_out_to_grace():
    print("[2] 一点线索都没有 + 硬撑超时 -> 按已退出，进宽限期")
    m = make(state="playing", paused=False, procs={}, local=accel("绝地求生"))
    m.tick()
    check("时限内仍按在玩", m.state == "playing", m.state)
    check("没有暂停", m.calls["pause"] == 0, m.calls)
    m._blind_since -= 9999  # 模拟已经等满 30 分钟
    m.tick()
    check("超时后进宽限期", m.state == "grace", m.state)
    check("记了 blind_timeout", "blind_timeout" in m.cfg.kinds(), m.cfg.kinds())


def t3_blind_within_window_keeps_playing():
    print("[3] 刚开加速（没线索）-> 别急着暂停")
    m = make(state="idle", paused=False, procs={}, local=accel("某单机游戏"))
    m.tick()
    check("状态是 playing", m.state == "playing", m.state)
    check("没有调暂停", m.calls["pause"] == 0, m.calls)
    check("没记 blind_timeout", "blind_timeout" not in m.cfg.kinds(), m.cfg.kinds())


def t4_previous_link_resolves_without_running_hint():
    print("[4] 以前关联过（accel_ids）+ 游戏已退出 -> 直接进宽限期（用户这次的情形）")
    games = [pubg_entry(accel_ids=["106"], accel_names=["绝地求生"])]
    m = make(state="idle", paused=False, procs={}, local=accel("绝地求生"), games=games)
    m.tick()
    check("进宽限期而不是 playing", m.state == "grace", m.state)
    check("没有记 accel_blind", "accel_blind" not in m.cfg.kinds(), m.cfg.kinds())


def t5_launch_path_merges_instead_of_duplicating():
    print("[5] launch_path 反查出安装目录 -> 合并到已有条目，不新增重复游戏")
    real = leigod_local.steam_dir_from_launch
    leigod_local.steam_dir_from_launch = lambda _lp: PUBG_DIR
    try:
        m = make(state="idle", paused=False, procs={}, local=accel("绝地求生"))
        m._ensure_accelerated_game = Monitor._ensure_accelerated_game.__get__(m, Monitor)
        local = dict(accel("绝地求生"))
        local["launch_path"] = "steam://rungameid/578080"
        m._ensure_accelerated_game(local, "绝地求生")
    finally:
        leigod_local.steam_dir_from_launch = real
    check("没有新增第二个游戏", len(m.cfg.games) == 1, [g.get("name") for g in m.cfg.games])
    check("雷神名记到了原条目", m.cfg.games[0].get("accel_names") == ["绝地求生"],
          m.cfg.games[0].get("accel_names"))
    check("记了 accel_linked", "accel_linked" in m.cfg.kinds(), m.cfg.kinds())


def t6_no_duplicate_link_event():
    print("[6] 同一层对应关系连续两轮 -> 事件只记一次")
    procs = {"tslgame.exe": PUBG_DIR + "\\TslGame.exe"}
    m = make(state="idle", paused=False, procs=procs, local=accel("绝地求生"))
    m.tick()
    m.tick()
    n = m.cfg.kinds().count("accel_linked")
    check("只报一次", n == 1, n)
    check("accel_ids 没重复", m.cfg.games[0].get("accel_ids") == ["106"],
          m.cfg.games[0].get("accel_ids"))


def main():
    for fn in (t1_blind_links_only_running_game, t2_blind_times_out_to_grace,
               t3_blind_within_window_keeps_playing,
               t4_previous_link_resolves_without_running_hint,
               t5_launch_path_merges_instead_of_duplicating, t6_no_duplicate_link_event):
        fn()
    print()
    print(f"{'ALL PASS' if FAIL == 0 else f'{FAIL} FAILED'}  ({OK} ok / {FAIL} fail)")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
