# -*- coding: utf-8 -*-
"""通过雷神 SDK 的本地 WebSocket 结束加速会话，让客户端界面即时更新。

客户端界面的「加速中」来自 SDK 的会话状态；我们调的 /api/user/pause 只改账号状态，
所以界面不会变。这里走客户端自己用的那条通道（baseurl.json 的 ws_url），
下发客户端同款的 method=100007（停止加速）报文。

用法：
  python tools/sdk_stop_acc.py probe            # 只握手，看通道通不通
  python tools/sdk_stop_acc.py stop             # 停止所有加速（game_id=-1）
  python tools/sdk_stop_acc.py stop --game 106  # 只停某个游戏
"""
import argparse
import asyncio
import json
import os
import sys
import time

SDK_BASEURL = r"C:/Application/Program Files/LeiGod_Acc/LeiGod_Acc/resources/leishenSdk/baseurl.json"

# 客户端启动时的握手报文
HANDSHAKE = [
    {"method": 100020, "param": {}, "id": 1},
    {"method": 100033, "param": {}, "id": 1},
]


def read_ws_url() -> str:
    with open(SDK_BASEURL, encoding="utf-8") as f:
        data = json.load(f)
    url = (data.get("ws_url") or "").strip()
    if not url:
        raise SystemExit("baseurl.json 里没有 ws_url，雷神客户端可能没在运行")
    return url


def stop_message(game_id: int):
    """构造客户端同款的停止加速报文。"""
    return {
        "method": 100007,
        "param": {
            "game_id": game_id,
            "_reason": "other",
            "reason": {"code": 555, "message": "other"},
        },
        "id": 1,
    }


async def _run(mode: str, game_id: int, wait: float) -> int:
    try:
        import websockets
    except ImportError:
        raise SystemExit("缺少 websockets 库：.venv\\Scripts\\python.exe -m pip install websockets")

    url = read_ws_url()
    print(f"[i] SDK 地址 {url}")
    got = []

    async with websockets.connect(url, open_timeout=5, close_timeout=2) as ws:
        print("[+] 已连接")
        for msg in HANDSHAKE:
            await ws.send(json.dumps(msg, ensure_ascii=False))
            print(f"[>] {json.dumps(msg, ensure_ascii=False)}")
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=3)
            except asyncio.TimeoutError:
                raw = "<超时>"
            print(f"[<] {str(raw)[:200]}")
            got.append(raw)

        if mode == "probe":
            await asyncio.sleep(0.3)
        else:
            msg = stop_message(game_id)
            await ws.send(json.dumps(msg, ensure_ascii=False))
            print(f"[>] 发送停止加速 game_id={game_id}")
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=5)
            except asyncio.TimeoutError:
                raw = "<超时>"
            print(f"[<] {str(raw)[:300]}")
            got.append(raw)

        # 顺便收一会儿 notify，看服务端怎么回
        deadline = time.time() + wait
        while time.time() < deadline:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=1)
            except asyncio.TimeoutError:
                continue
            except Exception:
                break
            print(f"[<] {str(raw)[:300]}")
            got.append(raw)

    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["probe", "stop"])
    ap.add_argument("--game", type=int, default=-1)
    ap.add_argument("--wait", type=float, default=2.0)
    args = ap.parse_args()
    return asyncio.run(_run(args.mode, args.game, args.wait))


if __name__ == "__main__":
    sys.exit(main())
