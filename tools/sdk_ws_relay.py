"""雷神客户端 ↔ SDK 通信中继（用于抓出「停止加速」这类本地指令的真实协议）。

背景：雷神客户端的控制逻辑编译成了 V8 字节码（bytenode），SDK 日志本身又是加密的，
所以直接读代码行不通。但 SDK 会把本地通信地址写在 resources/leishenSdk/baseurl.json 里：

    {"client2sdk": "\\\\.\\Pipe\\sdk_Receiver_<pid>", "sdk2client": "\\\\.\\Pipe\\sdk_Sender_<pid>",
     "ws_url": "ws://127.0.0.1:5000", ...}

把这个 ws_url 改成本脚本监听的端口，客户端就会连到我们，我们再原样转发给真正的 SDK，
于是每条消息都能落盘成明文（文本帧直接存原文，二进制帧存 hex）。

用法：
    python tools/sdk_ws_relay.py point      # 备份 baseurl.json 并指向中继
    python tools/sdk_ws_relay.py serve      # 启动中继（默认 127.0.0.1:5010 -> 127.0.0.1:5000）
    python tools/sdk_ws_relay.py restore    # 还原 baseurl.json
"""
import asyncio
import json
import os
import shutil
import sys
import time

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK_DIR = r"C:\Application\Program Files\LeiGod_Acc\LeiGod_Acc\resources\leishenSdk"
BASEURL = os.path.join(SDK_DIR, "baseurl.json")
BACKUP = os.path.join(SDK_DIR, "baseurl.json.guard-bak")
CAPTURE = os.path.join(ROOT, "data", "sdk_capture.jsonl")

LISTEN_HOST, LISTEN_PORT = "127.0.0.1", 5010
TARGET_HOST, TARGET_PORT = "127.0.0.1", 5000


def _log(kind: str, direction: str, payload) -> None:
    os.makedirs(os.path.dirname(CAPTURE), exist_ok=True)
    if isinstance(payload, (bytes, bytearray)):
        record = {
            "ts": time.time(),
            "kind": kind,
            "dir": direction,
            "op": "binary",
            "len": len(payload),
            "hex": bytes(payload).hex(),
            "ascii": "".join(chr(b) if 32 <= b < 127 else "." for b in payload[:400]),
        }
    else:
        record = {"ts": time.time(), "kind": kind, "dir": direction, "op": "text", "text": str(payload)[:4000]}
    with open(CAPTURE, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    brief = record.get("text") or record.get("ascii") or ""
    print(f"[{time.strftime('%H:%M:%S')}] {direction} {kind} {record.get('len', '')} {brief[:200]}", flush=True)


async def _pump(src, dst, direction: str, kind: str):
    try:
        async for msg in src:
            _log(kind, direction, msg)
            await dst.send(msg)
    except Exception as exc:  # noqa: BLE001
        print(f"[{time.strftime('%H:%M:%S')}] {direction} 结束: {exc!r}", flush=True)


async def _handle(client_ws):
    requested = client_ws.subprotocol
    print(f"[{time.strftime('%H:%M:%S')}] 客户端已连入，subprotocol={requested!r}", flush=True)
    target = f"ws://{TARGET_HOST}:{TARGET_PORT}"
    try:
        async with connect(target, subprotocols=[requested] if requested else None, max_size=None) as sdk_ws:
            await asyncio.gather(
                _pump(client_ws, sdk_ws, "client->sdk", "ws"),
                _pump(sdk_ws, client_ws, "sdk->client", "ws"),
            )
    except Exception as exc:  # noqa: BLE001
        print(f"[{time.strftime('%H:%M:%S')}] 连不上 SDK({target}): {exc!r}", flush=True)


def cmd_point() -> None:
    if not os.path.isfile(BASEURL):
        raise SystemExit(f"找不到 {BASEURL}（雷神客户端在运行吗？）")
    if not os.path.isfile(BACKUP):
        shutil.copy2(BASEURL, BACKUP)
        print("已备份 ->", BACKUP)
    data = json.loads(open(BASEURL, encoding="utf-8").read())
    data["ws_url"] = f"ws://{LISTEN_HOST}:{LISTEN_PORT}"
    with open(BASEURL, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    print("baseurl.json 已指向中继:", data["ws_url"])


def cmd_restore() -> None:
    if os.path.isfile(BACKUP):
        shutil.copy2(BACKUP, BASEURL)
        print("已还原 baseurl.json（备份仍在：%s）" % BACKUP)
    else:
        data = json.loads(open(BASEURL, encoding="utf-8").read())
        data["ws_url"] = f"ws://{TARGET_HOST}:{TARGET_PORT}"
        with open(BASEURL, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        print("没有备份，已把 ws_url 改回:", data["ws_url"])


async def cmd_serve() -> None:
    print(f"中继启动：ws://{LISTEN_HOST}:{LISTEN_PORT} -> ws://{TARGET_HOST}:{TARGET_PORT}", flush=True)
    print("抓包文件:", CAPTURE, flush=True)
    async with serve(_handle, LISTEN_HOST, LISTEN_PORT, max_size=None):
        await asyncio.Future()


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "serve"
    if action == "point":
        cmd_point()
    elif action == "restore":
        cmd_restore()
    elif action == "serve":
        asyncio.run(cmd_serve())
    else:
        raise SystemExit(__doc__)
