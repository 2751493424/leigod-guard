"""磁盘游戏扫描：Steam 库 / Epic 清单 / 本地磁盘通用扫描。"""

from __future__ import annotations

import json
import os
import re
import threading
import time

import psutil

try:
    import winreg
except ImportError:  # 非 Windows 环境（理论上不会发生）
    winreg = None

# 主程序判定阈值
STEAM_EPIC_EXE_MIN = 5 * 1024 * 1024      # ≥5MB：任何位置都直接算候选
EXE_HARD_MIN = 200 * 1024                 # <200KB 的一律忽略（redist / crash handler）
DISK_EXE_MIN = 30 * 1024 * 1024           # 磁盘裸扫候选 ≥30MB
DISK_TIME_BUDGET = 90.0                   # 单盘扫描时间预算（秒）

# 可执行文件所在目录名带这些字样时，说明是「引擎的可执行文件区」，
# 即使文件很小也可能是主程序：CS2 的 cs2.exe 只有 2.9MB（源码见 game/bin/win64）。
_BIN_DIRS = {
    "bin", "binaries", "win64", "win32", "x64", "x86", "x64bin", "shipping",
    "retail", "game", "build", "client", "exe",
}
# 这些子目录里的 exe 优先级最低（工具/依赖/编辑器，不是玩家启动的那个）
_LOW_VALUE_DIRS = {
    "redist", "redistributable", "redistributables", "support", "installer",
    "installers", "tools", "tool", "editor", "sdk", "docs", "vm", "server",
    "launcher", "proxy", "cross", "overlay", "webview", "electron",
}

_JUNK_EXE = re.compile(
    r"(crash|eula|dxsetup|vc_?redist|unins|setup\.|install|dotnet|msvc|"
    r"launchhelper|bootstrap|bugreport|readme|unityplayer\.dll|"
    r"_be\.exe$|beservice|battleye|easyanticheat|_zk\.exe$|crashreport|"
    r"report|update|helper|server\.exe$|service\.exe$|prereq|createdump|"
    r"execpubg|dbghelp|activation|cefsubprocess|crashpad|winmtr|"
    r"unrealcefsubprocess|卸载|ace-|sguard|vanguard|anticheat|"
    r"ace_service|aceservice)",
    re.IGNORECASE,
)

# 名字上明显是「附属工具」而不是游戏主程序：不删除，只降权
_DEMOTE_STEM = re.compile(
    r"(vconsole|legacy|dedicated|editor|benchmark|sdk|test)",
    re.IGNORECASE,
)

# 明确不是游戏的 exe（开发工具 / IDE / 运行时 / 启动器组件）
_NON_GAME_EXES = {
    "code.exe", "code-tunnel.exe", "cursor.exe", "node.exe", "python.exe",
    "pythonw.exe", "adb.exe", "dnplayer.exe", "dnrepairer.exe", "ldconsole.exe",
    "cc-switch.exe", "workbuddy.exe", "workbuddysharetarget.exe", "zcode.exe",
    "qoder cn.exe", "monkeycode-desktop.exe", "ohmyagent.exe",
    "dsh desktop beta.exe", "steam++.exe", "steamtools.exe", "5eclient.exe",
    "完美世界竞技平台.exe", "wmgpoptimizer_x64.exe", "titancore.exe",
    "hmcl.exe", "pcl.exe", "pcl2.exe", "wechat.exe", "weixin.exe", "qq.exe",
    "chrome.exe", "msedge.exe", "firefox.exe", "spotify.exe", "discord.exe",
    "battle.net.exe", "wegame.exe", "galaxyclient.exe", "eadesktop.exe",
    "ubisoftconnect.exe", "origin.exe", "gamebar.exe", "gameinputredistservice.exe",
    "gameviewer.exe", "gameviewerserver.exe", "gameviewerhealthd.exe",
    "gameviewerservice.exe", "obs64.exe", "wallpaper64.exe",
}

# Electron 应用（开发/工具类软件）的特征文件，游戏几乎不会带这些
_ELECTRON_MARKERS = (
    "chrome_100_percent.pak", "chrome_200_percent.pak", "license.electron.txt",
    "v8_context_snapshot.bin", "icudtl.dat", "resources.pak",
)
# 源码工程 / 开发环境的特征文件
_DEV_MARKERS = (
    "package.json", "node_modules", "tsconfig.json", "pyproject.toml",
    "requirements.txt", ".git", "cargo.toml", "go.mod", "pom.xml",
)
# 游戏目录常见的正向特征（用于加权，不作为硬性条件）
_GAME_MARKERS = (
    "unityplayer.dll", "engine", "binaries", "content", "paks",
    "steam_api64.dll", "steam_appid.txt", "gameassembly.dll",
)

_SKIP_DIRS = {
    "windows", "program files", "program files (x86)", "programdata",
    "$recycle.bin", "system volume information", "appdata", "node_modules",
    ".git", ".svn", ".idea", ".vscode", "perflogs", "intel", "drivers", "amd",
    "nvidia", "common files", "microsoft", "windows apps", "saved games",
    "mods", "workshop", "steamapps", "recovery", "$windows.~bt", "$windows.~ws",
    "users", "temp", "tmp", "cache", "logs", "download", "downloads",
    # 开发/办公目录（里面基本都是工具软件，不是游戏）
    "work", "workspace", "workspaces", "project", "projects", "study",
    "develop", "development", "dev", "tools", "toolkit", "sdk", "sdkmanager",
    "source", "src", "repos", "repository", "code", "ide", "editor",
}

# 已知平台/启动器目录名（磁盘扫描时跳过，避免把平台当游戏）
_PLATFORM_DIRS = {
    "steam", "steamlibrary", "wegame", "epic games", "epicgameslauncher",
    "battle.net", "battlenet", "uplay", "ubisoft game launcher", "ubisoft",
    "origin", "riot games", "gog galaxy", "ea app", "ea games", "xbox games",
    "2xlgame", "turtle", "5egl", "banana", "hf", "加速器",
    "leidian", "ldplayer", "ldplayer9", "ldplayer14", "mumu", "mumuvm",
    "5eclient", "perfectworldarena", "titancore", "gamemanager",
    "game cheats manager", "steamtools", "steam++", "wegameapps",
}

# 明显不是游戏的候选（按名称小写匹配，直接从结果里过滤）
_NON_GAME_NAMES = {
    "wallpaper engine", "obs studio", "steamworks common redistributables",
    "steamworks shared", "steam runtime", "steam linux runtime",
    "steam controller configs", "steamvr", "proton experimental",
    "unity web player", "directx redistributable",
    "geforce experience", "nvidia app", "lossless scaling",
}

MAX_RESULTS = 400
MAX_WALK_DEPTH = 4

# 目录名末尾的 appid，如 `无畏契约(2001715)`
_APPID_SUFFIX = re.compile(r"\s*[（(]\s*\d{3,}\s*[)）]\s*$")
# 明显不是游戏的目录（平台组件 / 依赖 / 反作弊 / 更新器）
_NON_GAME_DIR_PAT = re.compile(
    r"(dependency|runtime|redist|anti-?cheat|aclos|vanguard|beservice|"
    r"easyanticheat|launcher|patcher|^update|cache|config|logs?|"
    r"rail_user_data|downloading|卸载|uninstall|support|\bsdk\b|tools?)",
    re.IGNORECASE,
)
# WeGame 等目录浅层搜索时值得下钻的「容器」目录名
_CONTAINER_HINTS = {
    "application", "applications", "app", "apps", "game", "games",
    "tencent", "program files", "program files (x86)", "programdata",
    "software", "install", "installer", "tools", "games",
}


def _norm(path: str) -> str:
    return os.path.normcase(os.path.normpath(path or ""))


class GameScanner:
    def __init__(self):
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self.running = False
        self.phase = "尚未扫描"
        self.found = 0
        self.results: list[dict] = []

    # ---- 对外 ----
    def start(self) -> bool:
        with self._lock:
            if self.running:
                return False
            self.running = True
            self.phase = "正在启动扫描…"
            self.found = 0
            self.results = []
            self._thread = threading.Thread(target=self._scan, daemon=True, name="game-scanner")
            self._thread.start()
            return True

    def status(self) -> dict:
        with self._lock:
            return {
                "running": self.running,
                "phase": self.phase,
                "found": self.found,
                "results": list(self.results),
            }

    # ---- 内部 ----
    def _set_phase(self, phase: str):
        with self._lock:
            self.phase = phase
            self.found = len(self.results)

    def _push(self, game: dict):
        with self._lock:
            if len(self.results) < MAX_RESULTS * 2:
                self.results.append(game)
                self.found = len(self.results)

    def _scan(self):
        try:
            for part in (self._scan_steam, self._scan_epic, self._scan_wegame, self._scan_disk):
                try:
                    part()
                except Exception as exc:  # noqa: BLE001
                    self._set_phase(f"部分扫描阶段出错：{exc}")
            with self._lock:
                self.results = _dedup(self.results)
                self.found = len(self.results)
                self.phase = f"扫描完成，共发现 {self.found} 个游戏"
        except Exception as exc:  # noqa: BLE001
            self._set_phase(f"扫描失败：{exc}")
        finally:
            with self._lock:
                self.running = False

    # ---- Steam ----
    def _scan_steam(self):
        steam_path = _steam_install_path()
        if not steam_path:
            return
        self._set_phase("正在扫描 Steam 游戏库…")
        for library in _steam_libraries(steam_path):
            apps_dir = os.path.join(library, "steamapps")
            if not os.path.isdir(apps_dir):
                continue
            try:
                manifests = [fn for fn in os.listdir(apps_dir)
                             if fn.startswith("appmanifest_") and fn.endswith(".acf")]
            except OSError:
                continue
            for fn in manifests:
                try:
                    with open(os.path.join(apps_dir, fn), encoding="utf-8", errors="ignore") as f:
                        text = f.read()
                except OSError:
                    continue
                pairs = dict(re.findall(r'"([^"]+)"\s+"([^"]+)"', text))
                name = pairs.get("name", "").strip()
                installdir = pairs.get("installdir", "").strip()
                if not name or not installdir:
                    continue
                game_dir = os.path.normpath(os.path.join(apps_dir, "common", installdir))
                if not os.path.isdir(game_dir):
                    continue
                if name.lower() in _NON_GAME_NAMES:
                    continue
                exes = _find_game_exes(game_dir, hint=installdir or name)
                if not exes and not _has_game_markers(game_dir):
                    continue
                self._push({
                    "name": name,
                    "source": "Steam",
                    "install_dir": game_dir,
                    "exes": exes,
                })

    # ---- Epic ----
    def _scan_epic(self):
        base = os.path.join(
            os.environ.get("ProgramData", r"C:\ProgramData"),
            "Epic", "EpicGamesLauncher", "Data", "Manifests",
        )
        if not os.path.isdir(base):
            return
        self._set_phase("正在扫描 Epic 游戏库…")
        try:
            files = [fn for fn in os.listdir(base) if fn.endswith(".item")]
        except OSError:
            return
        for fn in files:
            try:
                with open(os.path.join(base, fn), encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                continue
            name = (data.get("DisplayName") or "").strip()
            location = os.path.normpath(data.get("InstallLocation") or "")
            if not name or not location or not os.path.isdir(location):
                continue
            if name.lower() in _NON_GAME_NAMES:
                continue
            exes = _find_game_exes(location, hint=os.path.basename(location) or name)
            executable = (data.get("ExecutablePath") or "").strip()
            if executable:
                exe_name = os.path.basename(executable.replace("\\", "/")).lower()
                if exe_name not in exes:
                    exes.insert(0, exe_name)
            if not exes and not _has_game_markers(location):
                continue
            self._push({
                "name": name,
                "source": "Epic",
                "install_dir": location,
                "exes": exes,
            })

    # ---- WeGame ----
    def _scan_wegame(self):
        """WeGame / 腾讯系游戏（无畏契约、CF、DNF 等）不在 Steam 清单里。"""
        roots = _wegame_app_roots()
        if not roots:
            return
        self._set_phase("正在扫描 WeGame 游戏库…")
        for root in roots:
            for rail in _rail_apps_dirs(root):
                try:
                    children = [e for e in os.scandir(rail) if e.is_dir(follow_symlinks=False)]
                except OSError:
                    continue
                for entry in children:
                    name = _strip_appid(entry.name)
                    if not name or _NON_GAME_DIR_PAT.search(name):
                        continue
                    if name.lower() in _NON_GAME_NAMES:
                        continue
                    exes = _find_game_exes(entry.path, max_depth=6, limit=12, hint=name)
                    if not exes:
                        continue
                    self._push({
                        "name": name,
                        "source": "WeGame",
                        "install_dir": entry.path,
                        "exes": exes,
                    })

    # ---- 磁盘通用 ----
    def _scan_disk(self):
        self._set_phase("正在识别本地磁盘…")
        try:
            partitions = psutil.disk_partitions()
        except Exception:  # noqa: BLE001
            return
        drives = []
        for p in partitions:
            opts = (p.opts or "")
            fstype = (p.fstype or "").upper()
            if "fixed" in opts or fstype in ("NTFS", "EXFAT", "UDF"):
                drives.append(p.mountpoint)
        boot = os.environ.get("SystemDrive", "C:").upper()
        for index, drive in enumerate(drives):
            self._set_phase(f"正在扫描磁盘 {drive}（{index + 1}/{len(drives)}）…")
            min_depth = 2 if drive.upper().startswith(boot) else 1
            _walk_disk(drive, min_depth, self)


def _walk_disk(drive: str, min_depth: int, scanner: GameScanner):
    start = time.time()

    def walk(directory: str, depth: int):
        if depth > MAX_WALK_DEPTH:
            return
        if time.time() - start > DISK_TIME_BUDGET:
            return
        try:
            entries = list(os.scandir(directory))
        except OSError:
            return

        sub_dirs: set[str] = set()
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    sub_dirs.add(entry.name.lower())
            except OSError:
                continue

        if depth >= min_depth and depth >= 1:
            dir_name = os.path.basename(directory.rstrip("\\/")).lower()
            display_name = _strip_appid(os.path.basename(directory.rstrip("\\/")))
            # 平台/启动器目录本身不算游戏（但继续下钻，里面的游戏仍会识别）
            is_platform_dir = (
                dir_name in _PLATFORM_DIRS
                or dir_name in _NON_GAME_NAMES
                or bool(_NON_GAME_DIR_PAT.search(dir_name))
            )

            # 1) 根目录就有大体积主程序
            root_exes = [
                e.name.lower()
                for e in entries
                if e.is_file(follow_symlinks=False)
                and e.name.lower().endswith(".exe")
                and e.name.lower() not in _NON_GAME_EXES
                and not _JUNK_EXE.search(e.name)
                and _entry_size(e) >= DISK_EXE_MIN
            ]
            if root_exes and not is_platform_dir and not _looks_non_game_app(directory):
                exes = sorted(set(root_exes))[:12]
                exes = sorted(set(exes) | set(_find_game_exes(directory, max_depth=5, limit=12)))[:12]
                scanner._push({
                    "name": display_name or directory,
                    "source": "本地磁盘",
                    "install_dir": directory,
                    "exes": exes,
                })
                return  # 游戏目录不再下钻

            # 2) 引擎结构：主程序藏在 Binaries/Win64 或 xxx_Data 里（PUBG、多数虚幻游戏）
            engine_like = (
                "binaries" in sub_dirs
                or "engine" in sub_dirs
                or "paks" in sub_dirs
                or any(name.endswith("_data") for name in sub_dirs)
            )
            if engine_like and not is_platform_dir and not _looks_non_game_app(directory):
                deep_exes = _find_game_exes(directory, max_depth=5, limit=12)
                if deep_exes:
                    scanner._push({
                        "name": display_name or directory,
                        "source": "本地磁盘",
                        "install_dir": directory,
                        "exes": deep_exes,
                    })
                    return

        for entry in entries:
            try:
                if not entry.is_dir(follow_symlinks=False):
                    continue
            except OSError:
                continue
            base = entry.name.lower()
            if base in _SKIP_DIRS or base in _PLATFORM_DIRS or base.startswith(("$", ".")):
                continue
            walk(entry.path, depth + 1)

    walk(drive, 0)


def _entry_size(entry) -> int:
    try:
        return entry.stat().st_size
    except OSError:
        return 0


def _name_key(text: str) -> str:
    """把名字规整成纯字母数字，便于「cs2 / Counter-Strike 2」这类比较。"""
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def _find_game_exes(game_dir: str, max_depth: int = 5, limit: int = 8,
                    hint: str = "") -> list[str]:
    """收集游戏目录中的主程序 exe，按「像不像主程序」排序。

    判定规则（之前只按体积卡 5MB，导致 CS2 整片漏掉）：
    - ≥5MB：任何位置都算候选；
    - ≥200KB 且位于 bin/binaries/win64/x64 这类可执行区：也算候选。
      CS2 的 `game/bin/win64/cs2.exe` 只有 2.9MB，旧规则直接把它筛没了。
    - 名字和游戏名/安装目录名对得上的、层级浅的、体积大的排在前面；
      tools/redist/support 这类子目录里的排在最后。
    """
    entries_found: list[tuple[str, tuple]] = []
    hint_key = _name_key(hint)
    limit = max(1, limit)

    def walk(directory: str, depth: int, rel: tuple[str, ...]):
        if depth > max_depth:
            return
        try:
            entries = list(os.scandir(directory))
        except OSError:
            return
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    base = entry.name.lower()
                    if base in _SKIP_DIRS or base.startswith(("$", ".")):
                        continue
                    walk(entry.path, depth + 1, rel + (base,))
                elif entry.is_file(follow_symlinks=False) and entry.name.lower().endswith(".exe"):
                    name = entry.name.lower()
                    if name in _NON_GAME_EXES or _JUNK_EXE.search(name):
                        continue
                    size = _entry_size(entry)
                    if size < EXE_HARD_MIN:
                        continue
                    in_bin = any(part in _BIN_DIRS for part in rel)
                    if size < STEAM_EPIC_EXE_MIN and not in_bin and depth > 2:
                        continue
                    stem_key = _name_key(os.path.splitext(name)[0])
                    name_match = 1 if (
                        hint_key and stem_key and (
                            stem_key == hint_key
                            or stem_key in hint_key
                            or hint_key in stem_key
                        )
                    ) else 0
                    low_value = 1 if (
                        any(part in _LOW_VALUE_DIRS for part in rel)
                        or _DEMOTE_STEM.search(stem_key)
                    ) else 0
                    score = (name_match, -low_value, int(in_bin), size, -depth)
                    entries_found.append((name, score))
            except OSError:
                continue

    walk(game_dir, 1, ())
    # 同名 exe 保留分数最高的那次出现
    best: dict[str, tuple] = {}
    for name, score in entries_found:
        if name not in best or score > best[name]:
            best[name] = score
    ordered = [name for name, _ in sorted(best.items(), key=lambda kv: kv[1], reverse=True)]
    return ordered[:limit]


def is_non_game_entry(exes, install_dir) -> bool:
    """判断一条已保存的监控记录是否其实是工具软件（而不是游戏）。"""
    names = {(e or "").strip().lower() for e in (exes or []) if (e or "").strip()}
    if names and names <= _NON_GAME_EXES:
        return True
    base = os.path.basename((install_dir or "").rstrip("\\/")).lower()
    if base in _PLATFORM_DIRS or base in _NON_GAME_NAMES:
        return True
    if install_dir and os.path.isdir(install_dir) and _looks_non_game_app(install_dir):
        return True
    return False


def _has_game_markers(directory: str, depth: int = 2) -> bool:
    """目录两层内出现引擎/平台特征文件，才认为「这是游戏目录」。

    仅在找不到 exe 时作为兜底（例如主程序被反作弊外壳、或者 exe 全被过滤掉）。
    监控端还会用安装目录前缀匹配进程，所以 exes 为空也能正常识别。
    """
    markers = _GAME_MARKERS + ("steam_api.dll", "steamclient64.dll", "unityplayer.dll")

    def walk(path: str, level: int) -> bool:
        try:
            entries = list(os.scandir(path))
        except OSError:
            return False
        names = {e.name.lower() for e in entries}
        if any(m in names for m in markers):
            return True
        if any(n.endswith("_data") for n in names):
            return True
        if level >= depth:
            return False
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False) and not entry.name.startswith(("$", ".")):
                    if entry.name.lower() in _SKIP_DIRS:
                        continue
                    if walk(entry.path, level + 1):
                        return True
            except OSError:
                continue
        return False

    return walk(directory, 1)


def _looks_non_game_app(directory: str) -> bool:
    """判断目录是不是「工具/开发软件」而不是游戏。"""
    try:
        names = {n.lower() for n in os.listdir(directory)}
    except OSError:
        return False

    # Electron 打包的桌面应用（Electron 游戏基本不存在）
    electron_hits = sum(1 for marker in _ELECTRON_MARKERS if marker in names)
    if electron_hits >= 2 or "license.electron.txt" in names:
        return True

    # 源码工程 / 开发环境
    dev_hits = sum(1 for marker in _DEV_MARKERS if marker in names)
    if dev_hits >= 2:
        return True

    # Python / .NET 工具型软件
    if "_bz2.pyd" in names and any(n.startswith("python3") and n.endswith(".dll") for n in names):
        return True

    # Unity/虚幻游戏的正向特征：有就不算工具
    if any(marker in names for marker in _GAME_MARKERS):
        return False
    return False


def _strip_appid(name: str) -> str:
    """`无畏契约(2001715)` → `无畏契约`（WeGame 目录带 appid 后缀）。"""
    return _APPID_SUFFIX.sub("", name or "").strip()


def _wegame_app_roots() -> list[str]:
    """定位 WeGame 的 WeGameApps 目录（不同机器位置不同，做一次浅层搜索）。"""
    seeds: list[str] = []
    for key in ("ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
        value = os.environ.get(key)
        if value and os.path.isdir(value):
            seeds.append(value)
    try:
        for part in psutil.disk_partitions():
            if "fixed" in (part.opts or ""):
                seeds.append(part.mountpoint)
    except Exception:  # noqa: BLE001
        pass
    seeds.append(os.environ.get("SystemDrive", "C:") + "\\")

    found: list[str] = []

    def scan(path: str, depth: int):
        if depth > 3:
            return
        try:
            entries = list(os.scandir(path))
        except OSError:
            return
        for entry in entries:
            try:
                if not entry.is_dir(follow_symlinks=False):
                    continue
            except OSError:
                continue
            low = entry.name.lower()
            if low.startswith("wegameapps"):
                if entry.path not in found:
                    found.append(entry.path)
                continue
            if low in _CONTAINER_HINTS:
                scan(entry.path, depth + 1)

    for seed in seeds:
        scan(seed, 0)
    return found


def _rail_apps_dirs(root: str) -> list[str]:
    """在 WeGameApps 下找到 `rail_apps`（WeGame 的「已安装游戏」目录）。"""
    out: list[str] = []
    stack = [(root, 0)]
    while stack:
        path, depth = stack.pop()
        if depth > 2:
            continue
        try:
            entries = list(os.scandir(path))
        except OSError:
            continue
        for entry in entries:
            try:
                if not entry.is_dir(follow_symlinks=False):
                    continue
            except OSError:
                continue
            low = entry.name.lower()
            if low == "rail_apps":
                if entry.path not in out:
                    out.append(entry.path)
            elif low.startswith("wegame") or low in ("apps", "games", "rail_games"):
                stack.append((entry.path, depth + 1))
    return out


def _steam_install_path() -> str:
    candidates = []
    if winreg:
        for root, subkey in (
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam"),
        ):
            try:
                with winreg.OpenKey(root, subkey) as key:
                    value, _ = winreg.QueryValueEx(key, "SteamPath" if root == winreg.HKEY_CURRENT_USER else "InstallPath")
                    if value:
                        candidates.append(value)
            except OSError:
                continue
    candidates += [r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam"]
    for path in candidates:
        if path and os.path.isdir(os.path.join(path, "steamapps")) or (
            path and os.path.isdir(path) and os.path.isfile(os.path.join(path, "steam.exe"))
        ):
            return path
    return ""


def _steam_libraries(steam_path: str) -> list[str]:
    libraries = [steam_path]
    vdf = os.path.join(steam_path, "steamapps", "libraryfolders.vdf")
    try:
        with open(vdf, encoding="utf-8", errors="ignore") as f:
            text = f.read()
        for match in re.finditer(r'"path"\s+"([^"]+)"', text):
            path = match.group(1).replace("\\\\", "\\")
            if path and os.path.isdir(path) and _norm(path) not in {_norm(x) for x in libraries}:
                libraries.append(path)
    except OSError:
        pass
    return libraries


def steam_dir_for_appid(appid: str) -> str:
    """用 Steam appid 反查游戏安装目录（给「雷神正在加速的 Steam 游戏」自动定位）。"""
    appid = str(appid or "").strip()
    if not appid.isdigit():
        return ""
    steam_path = _steam_install_path()
    if not steam_path:
        return ""
    manifest_name = f"appmanifest_{appid}.acf"
    for library in _steam_libraries(steam_path):
        apps_dir = os.path.join(library, "steamapps")
        manifest = os.path.join(apps_dir, manifest_name)
        if not os.path.isfile(manifest):
            continue
        try:
            with open(manifest, encoding="utf-8", errors="ignore") as f:
                text = f.read()
        except OSError:
            continue
        pairs = dict(re.findall(r'"([^"]+)"\s+"([^"]+)"', text))
        installdir = (pairs.get("installdir") or "").strip()
        if not installdir:
            continue
        game_dir = os.path.normpath(os.path.join(apps_dir, "common", installdir))
        if os.path.isdir(game_dir):
            return game_dir
    return ""


def _dedup(results: list[dict]) -> list[dict]:
    seen: set[str] = set()
    output = []
    for game in results:
        key = _norm(game.get("install_dir") or "")
        if not key or key in seen:
            continue
        seen.add(key)
        output.append(game)
    return output[:MAX_RESULTS]
