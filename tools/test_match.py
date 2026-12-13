"""进程匹配测试：解决「没运行的游戏显示运行中、时长一直不停」。

用户现场（截图）：
  左侧显示「无畏契约 + Counter-Strike 2 运行中」，实际只开了 CS2；
  右侧一直「游戏运行中」，宽限期永远不开始 → 时长一秒都没停。

根因：无畏契约的进程清单里混了 `ffmpeg.exe`、`launcher.exe` 这类通用名，
而匹配做了「主名前缀包含」，把机器上别处的 `ffmpeg_x64.exe`（hgplayer 的）
认成了无畏契约。

本测试锁死三条规则：
  1. 通用名（ffmpeg / launcher / update …）不能靠名字相等就认，必须在游戏安装目录下；
  2. 通用名不参与前缀匹配；
  3. 专有名字仍然支持前缀（valorant.exe ↔ valorant-win64-shipping.exe、TslGame ↔ tslgame_be）。
"""

import os
import sys

sys.path.insert(0, "app")

import monitor
from monitor import Monitor

OK = 0
FAIL = 0

GAME_DIR = os.path.normcase(r"c:\application\game\wegameapps\wegameapps\rail_apps\无畏契约(2001715)")
OTHER_DIR = os.path.normcase(r"c:\users\firebat\appdata\local\hgplayer\deps")


def check(name, cond, extra=""):
    global OK, FAIL
    if cond:
        OK += 1
        print(f"  OK   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {extra}")


def t1_ffmpeg_prefix_no_longer_matches():
    print("[1] 别处的 ffmpeg_x64.exe 不能算成 ffmpeg.exe 那个游戏")
    procs = {"ffmpeg_x64.exe": os.path.join(OTHER_DIR, "ffmpeg_x64.exe")}
    check("不命中", monitor._process_matches(procs, ["ffmpeg.exe"], GAME_DIR) is False)


def t2_generic_exact_needs_install_dir():
    print("[2] 通用名精确命中：路径不在游戏目录 -> 不认；在目录内 -> 认")
    outside = {"launcher.exe": os.path.join(OTHER_DIR, "launcher.exe")}
    inside = {"launcher.exe": os.path.join(GAME_DIR, "launcher.exe")}
    check("别处的 launcher.exe 不认", monitor._process_matches(outside, ["launcher.exe"], GAME_DIR) is False)
    check("本目录的 launcher.exe 认", monitor._process_matches(inside, ["launcher.exe"], GAME_DIR) is True)


def t3_real_game_exe_matches():
    print("[3] 真游戏进程照常命中")
    procs = {"cs2.exe": os.path.normcase(r"c:\application\game\steam\steam\steamapps\common\counter-strike global offensive\game\bin\win64\cs2.exe")}
    check("cs2.exe", monitor._process_matches(procs, ["cs2.exe"], "") is True)
    check("大小写不敏感（TslGame.exe）",
          monitor._process_matches({"tslgame.exe": ""}, ["TslGame.exe"], "") is True)


def t4_distinct_prefix_still_works():
    print("[4] 专有名字的前缀匹配保留（雷神日志常省略后缀）")
    procs = {"valorant-win64-shipping.exe": os.path.join(GAME_DIR, "valorant-win64-shipping.exe")}
    check("valorant.exe -> valorant-win64-shipping.exe",
          monitor._process_matches(procs, ["valorant.exe"], GAME_DIR) is True)
    check("tslgame.exe -> tslgame_be.exe",
          monitor._process_matches({"tslgame_be.exe": ""}, ["tslgame.exe"], "") is True)


def t5_short_names_do_not_prefix():
    print("[5] 太短的主名不做前缀，避免 game.exe 之类误伤")
    check("g.exe 不会命中 game.exe",
          monitor._process_matches({"game.exe": ""}, ["g.exe"], "") is False)


class FakeCfg:
    def __init__(self, games):
        self.games = games

    def get(self, key, default=None):
        if key == "games":
            return self.games
        return default


def t6_match_games_reported_scenario():
    print("[6] 复现截图现场：只开 CS2，不能把无畏契约算进运行中")
    games = [
        {
            "name": "无畏契约", "enabled": True, "install_dir": GAME_DIR,
            "exes": ["aclos-launcher.exe", "ffmpeg.exe", "launcher.exe",
                     "valorant-win64-shipping.exe", "valorant.exe"],
        },
        {
            "name": "Counter-Strike 2", "enabled": True,
            "install_dir": os.path.normcase(r"c:\application\game\steam\steam\steamapps\common\counter-strike global offensive"),
            "exes": ["cs2.exe"],
        },
    ]
    procs = {
        "ffmpeg_x64.exe": os.path.join(OTHER_DIR, "ffmpeg_x64.exe"),
        "cs2.exe": os.path.normcase(r"c:\application\game\steam\steam\steamapps\common\counter-strike global offensive\game\bin\win64\cs2.exe"),
    }
    m = Monitor.__new__(Monitor)
    m.cfg = FakeCfg(games)
    names = [g["name"] for g in m._match_games(procs)]
    check("只报 CS2", names == ["Counter-Strike 2"], names)


def t7_disabled_game_ignored():
    print("[7] 已停用的游戏不参与匹配")
    games = [{"name": "X", "enabled": False, "exes": ["cs2.exe"], "install_dir": ""}]
    m = Monitor.__new__(Monitor)
    m.cfg = FakeCfg(games)
    check("停用不报", m._match_games({"cs2.exe": ""}) == [])


def main():
    for fn in (t1_ffmpeg_prefix_no_longer_matches, t2_generic_exact_needs_install_dir,
               t3_real_game_exe_matches, t4_distinct_prefix_still_works,
               t5_short_names_do_not_prefix, t6_match_games_reported_scenario,
               t7_disabled_game_ignored):
        fn()
    print()
    print(f"{'ALL PASS' if FAIL == 0 else f'{FAIL} FAILED'}  ({OK} ok / {FAIL} fail)")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
