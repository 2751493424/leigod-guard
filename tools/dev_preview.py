"""开发期预览：只起 HTTP 服务（不开 pywebview 窗口），方便用浏览器核对界面。

用法：.venv\\Scripts\\python.exe tools\\dev_preview.py
打印实际端口后常驻，Ctrl+C 退出。
"""

from __future__ import annotations

import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
os.chdir(ROOT)

import leigod as leigod_mod  # noqa: E402
import leigod_local  # noqa: E402
import main as m  # noqa: E402
from config import Config  # noqa: E402
from monitor import Monitor  # noqa: E402
from scanner import GameScanner  # noqa: E402

cfg = Config()
client = leigod_mod.LeigodClient(cfg.get("account_token") or "")
watcher = leigod_local.LeigodLocalWatcher()
monitor = Monitor(cfg, client, watcher)
scanner = GameScanner()
api = m.Api(cfg, client, monitor, scanner)
m._API = api
try:
    api.icons.prewarm(cfg.get("games"))
except Exception:  # noqa: BLE001
    pass

port = m._start_http_server()
print(f"PREVIEW_PORT={port}", flush=True)

try:
    while True:
        time.sleep(3600)
except KeyboardInterrupt:
    pass
