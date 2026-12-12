# -*- coding: utf-8 -*-
"""打 Windows 便携版（免安装 zip）。

为什么要打包：
  源码版的启动方式是「.venv 里的 pythonw 跑 app/main.py」，别人拿到仓库
  还得装 Python 3.14 + 一堆依赖。打成 exe 后双击就能用。

产物结构（exe 必须在包的根目录）：
  LeigodGuard/
    LeigodGuard.exe      ← 主程序，同时也是看门狗（--watcher）
    _internal/           ← Python 运行库 + frontend/dist + assets
    data/                ← 首次运行自动创建，放配置/日志/令牌密文

  注意 exe 不能塞进 app/ 子目录：runtime 靠「exe 所在目录」找 data/
  和 _internal，挪了位置数据目录就跑到别处去了。

用法：
  python tools/build_exe.py            # 打包 + 压 zip
  python tools/build_exe.py --no-zip   # 只打包
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DIR = os.path.join(ROOT, "app")
DIST_DIR = os.path.join(ROOT, "frontend", "dist")
BUILD_DIR = os.path.join(ROOT, "build")
PACK_DIR = os.path.join(BUILD_DIR, "pack")
NAME = "LeigodGuard"


def version() -> str:
    with open(os.path.join(APP_DIR, "main.py"), encoding="utf-8") as f:
        m = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', f.read())
    return m.group(1) if m else "0.0.0"


def ensure_frontend() -> None:
    index = os.path.join(DIST_DIR, "index.html")
    if not os.path.isfile(index):
        print("[build] frontend/dist 不存在，先构建前端：")
        print("        cd frontend && npm install && npm run build")
        raise SystemExit(1)


def run_pyinstaller() -> str:
    pyinstaller = os.path.join(ROOT, ".venv", "Scripts", "pyinstaller.exe")
    if not os.path.isfile(pyinstaller):
        print("[build] 没装 PyInstaller：.venv\\Scripts\\python.exe -m pip install pyinstaller")
        raise SystemExit(1)
    args = [
        pyinstaller,
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",  # 不要黑色控制台窗口
        "--name", NAME,
        "--icon", os.path.join(ROOT, "assets", "icon.ico"),
        "--distpath", PACK_DIR,
        "--workpath", os.path.join(BUILD_DIR, "work"),
        "--specpath", BUILD_DIR,
        # 只读资源；PyInstaller 会把它们放进 _internal，由 runtime.RESOURCE_DIR 找
        "--add-data", f"{DIST_DIR};frontend/dist",
        "--add-data", f"{os.path.join(ROOT, 'assets')};assets",
        # 这些是函数内 import（打包分析有时候抓不到），显式补上
        "--hidden-import", "uiautomation",
        "--hidden-import", "comtypes",
        "--hidden-import", "PIL.ImageGrab",
        "--hidden-import", "websockets",
        os.path.join(APP_DIR, "main.py"),
    ]
    print("[build] PyInstaller 开始打包…")
    proc = subprocess.run(args, cwd=ROOT)
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)
    exe = os.path.join(PACK_DIR, NAME, f"{NAME}.exe")
    if not os.path.isfile(exe):
        print(f"[build] 没找到产物：{exe}")
        raise SystemExit(1)
    return exe


def write_readme(target_dir: str) -> None:
    """包里附一份纯文本说明，别人解压后不用翻 GitHub 也知道怎么用。"""
    text = """雷神守护（LeigodGuard）便携版
==============================

1. 双击 LeigodGuard.exe 即可运行，不需要安装 Python。
2. 首次运行会在同目录建 data\\ 文件夹，放配置、日志和令牌（加密后保存）。
3. 想让它跟着雷神自动起来：设置页打开「雷神启动时自动运行本工具」。
4. 想要开机自启：设置页打开「开机自动启动」。
5. 卸载：关掉程序，整个文件夹删掉即可，不写注册表残留（自启项请在设置页先关掉）。

注意
----
* 不要单独移动 LeigodGuard.exe：它要和 _internal 文件夹放在一起。
* 需要系统已安装 WebView2 运行时（Windows 10/11 一般自带）。
* 本程序用官方接口暂停加速时长，不修改雷神客户端本身。

许可证：GPL-3.0-or-later
项目地址：https://github.com/2751493424/leigod-guard
"""
    with open(os.path.join(target_dir, "使用说明.txt"), "w", encoding="utf-8") as f:
        f.write(text)
    license_src = os.path.join(ROOT, "LICENSE")
    if os.path.isfile(license_src):
        shutil.copy2(license_src, os.path.join(target_dir, "LICENSE"))


def make_zip(exe: str) -> str:
    ver = version()
    pkg_root = os.path.dirname(exe)
    zip_path = os.path.join(BUILD_DIR, f"{NAME}-v{ver}-win64.zip")
    if os.path.isfile(zip_path):
        os.remove(zip_path)
    print(f"[build] 压缩到 {zip_path}")
    # 只放程序本体：data/ 是本机测试时生成的，绝不能进包（里面有令牌密文和日志）
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for base, dirs, files in os.walk(pkg_root):
            if os.path.basename(base) == "data" and base == os.path.join(pkg_root, "data"):
                dirs[:] = []
                continue
            for fn in files:
                full = os.path.join(base, fn)
                rel = os.path.relpath(full, pkg_root)
                z.write(full, os.path.join(NAME, rel))
    return zip_path


def main() -> int:
    ensure_frontend()
    exe = run_pyinstaller()
    pkg_root = os.path.dirname(exe)
    # 测试残留的数据目录不能带进包里
    shutil.rmtree(os.path.join(pkg_root, "data"), ignore_errors=True)
    write_readme(pkg_root)
    size = sum(
        os.path.getsize(os.path.join(b, f)) for b, _, fs in os.walk(pkg_root) for f in fs
    )
    print(f"[build] 目录版就绪：{pkg_root}（{size / 1024 / 1024:.1f} MB）")
    if "--no-zip" not in sys.argv:
        zip_path = make_zip(exe)
        print(f"[build] 完成：{zip_path}（{os.path.getsize(zip_path) / 1024 / 1024:.1f} MB）")
    print(f"[build] 版本 {version()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
