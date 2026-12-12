"""临时工具：结束所有 watcher.py 进程（测试自提权时用）。"""
import os
import time

import psutil

SELF = os.getpid()
killed = []
for p in psutil.process_iter(["pid", "cmdline"]):
    if p.info["pid"] == SELF:
        continue
    cl = " ".join(str(c) for c in (p.info.get("cmdline") or []))
    # 只认 app\watcher.py 或 app/watcher.py，避开 _kill_watcher.py 自己
    if "app\\watcher.py" in cl or "app/watcher.py" in cl:
        try:
            psutil.Process(p.info["pid"]).terminate()
            killed.append(p.info["pid"])
        except Exception as exc:  # noqa: BLE001
            print("fail", p.info["pid"], exc)
print("killed:", killed or "none")
time.sleep(3)
left = [
    p.info["pid"]
    for p in psutil.process_iter(["pid", "cmdline"])
    if p.info["pid"] != SELF
    and ("app\\watcher.py" in " ".join(str(c) for c in (p.info.get("cmdline") or []))
         or "app/watcher.py" in " ".join(str(c) for c in (p.info.get("cmdline") or [])))
]
print("left:", left or "none")
