# -*- coding: utf-8 -*-
"""打 Windows 安装包（setup.exe，带卸载项与快捷方式）。

和 build_exe.py 的关系：
  build_exe.py 产出「目录版 + 便携 zip」；本脚本复用那个目录版，
  用 Inno Setup 包成一个双击就能装的 setup.exe。

为什么要有安装包（而不只是 zip）：
  zip 版要求用户自己解压、自己建快捷方式、自己知道 exe 不能和 _internal 分家，
  还要手动删文件夹才算卸载。安装包把这些都做掉，并且能在「应用和功能」里正常卸载。

安装位置是 {localappdata}\\Programs\\LeigodGuard（当前用户）：
  程序会往 exe 同目录写 data\\，装进 Program Files 会导致普通账户写不了配置。

用法：
  python tools/build_installer.py                # 缺产物时自动先打包
  python tools/build_installer.py --skip-pack    # 直接用 build\\pack 里现成的
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS_DIR = os.path.join(ROOT, "tools")
BUILD_DIR = os.path.join(ROOT, "build")
PACK_DIR = os.path.join(BUILD_DIR, "pack")
NAME = "LeigodGuard"
ISS = os.path.join(TOOLS_DIR, "installer.iss")

# Inno Setup 6 的常见位置：官方安装包按用户装会在 LOCALAPPDATA
_ISCC_CANDIDATES = (
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"),
    r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    r"C:\Program Files\Inno Setup 6\ISCC.exe",
)


def find_iscc() -> str:
    for path in _ISCC_CANDIDATES:
        if os.path.isfile(path):
            return path
    found = shutil.which("iscc")
    if found:
        return found
    print("[installer] 没找到 Inno Setup 的 ISCC.exe。装一下：")
    print("            winget install --id JRSoftware.InnoSetup -e")
    raise SystemExit(1)


def version() -> str:
    import re

    with open(os.path.join(ROOT, "app", "main.py"), encoding="utf-8") as f:
        m = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', f.read())
    return m.group(1) if m else "0.0.0"


def ensure_pack() -> str:
    """确认 onedir 产物在，缺了就调 build_exe.py 补一份。"""
    exe = os.path.join(PACK_DIR, NAME, f"{NAME}.exe")
    if os.path.isfile(exe):
        return exe
    if "--skip-pack" in sys.argv:
        print(f"[installer] 没有打包产物：{exe}")
        raise SystemExit(1)
    print("[installer] 先跑一次 PyInstaller 打包…")
    proc = subprocess.run(
        [sys.executable, os.path.join(TOOLS_DIR, "build_exe.py"), "--no-zip"],
        cwd=ROOT,
    )
    if proc.returncode != 0 or not os.path.isfile(exe):
        print("[installer] 打包失败")
        raise SystemExit(1)
    return exe


def build(exe: str) -> str:
    iscc = find_iscc()
    ver = version()
    pack_root = os.path.dirname(exe)
    out = os.path.join(BUILD_DIR, f"{NAME}-v{ver}-setup.exe")
    if os.path.isfile(out):
        os.remove(out)  # 重跑时必须先删，否则 ISCC 会因覆盖失败而报错

    args = [
        iscc,
        f"/DMyVersion={ver}",
        f"/DMySource={pack_root}",
        f"/DMyOutput={BUILD_DIR}",
        f"/DMyIcon={os.path.join(ROOT, 'assets', 'icon.ico')}",
        ISS,
    ]
    print("[installer] ISCC 编译安装包…")
    proc = subprocess.run(args, cwd=TOOLS_DIR)
    if proc.returncode != 0 or not os.path.isfile(out):
        print("[installer] 编译失败")
        raise SystemExit(proc.returncode or 1)
    return out


def main() -> int:
    exe = ensure_pack()
    out = build(exe)
    print(f"[installer] 完成：{out}（{os.path.getsize(out) / 1024 / 1024:.1f} MB）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
