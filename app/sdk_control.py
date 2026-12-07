r"""通过雷神 SDK 的本地 WebSocket 结束加速会话，让客户端界面即时反映「已暂停」。

为什么要这么做：
  `/api/user/pause` 改的是**账号状态**，而客户端界面显示的是 SDK 的**加速会话**。
  暂停成功后隧道还在，客户端每 5 秒还能收到延迟数据，界面就一直停在「加速中」，
  用户会误以为是程序没生效。手动重启客户端之所以看起来"生效了"，
  只是重启顺带结束了会话。

怎么解决：
  客户端自己停止加速时，会向本地 SDK 的 WebSocket 下发 method=100007
  （`game_id: -1` = 停止全部）。我们照抄这条报文，SDK 结束会话后
  客户端收到 notify，界面立刻变成未加速 —— 不用重启客户端。

通道位置：`<雷神安装目录>\resources\leishenSdk\baseurl.json` 里的 `ws_url`，
端口每次启动会变，所以必须现读，不能写死。
"""

from __future__ import annotations

import asyncio
import json
import os
import threading

import psutil

_SDK_EXE = "leishensdk.exe"

# 客户端连接 SDK 时的握手报文
_HANDSHAKE = (
    {"method": 100020, "param": {}, "id": 1},
    {"method": 100033, "param": {}, "id": 1},
)

# 客户端「因时长暂停而停止加速」时用的原因码（从客户端日志里抓到的原始值）
REASON_PAUSED = 10007
REASON_OTHER = 555

_LOCK = threading.Lock()


def _sdk_dir() -> str | None:
    """从正在运行的 leishenSdk.exe 推导安装目录，顺带确认 SDK 活着。"""
    for proc in psutil.process_iter(["name", "exe"]):
        try:
            if (proc.info.get("name") or "").lower() != _SDK_EXE:
                continue
            exe = proc.info.get("exe") or proc.exe()
        except Exception:  # noqa: BLE001 - 进程可能刚退出
            continue
        if exe:
            return os.path.dirname(exe)
    return None


def read_ws_url() -> str:
    """读取 SDK 当前的本地 WebSocket 地址。"""
    folder = _sdk_dir()
    if not folder:
        raise RuntimeError("雷神客户端没在运行")
    path = os.path.join(folder, "baseurl.json")
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    url = (data.get("ws_url") or "").strip()
    if not url:
        raise RuntimeError("baseurl.json 里没有 ws_url")
    return url


def _stop_payload(game_id: int, reason_code: int) -> dict:
    if game_id < 0:
        # 客户端「停止全部加速」的原样格式
        return {
            "method": 100007,
            "param": {
                "game_id": -1,
                "_reason": "other",
                "reason": {"code": REASON_OTHER, "message": "other"},
            },
            "id": 1,
        }
    return {
        "method": 100007,
        "param": {
            "game_id": game_id,
            "_reason": {"code": reason_code, "msg": "时长暂停中"},
            "reason": {"code": reason_code, "message": "unkown"},
        },
        "id": 1,
    }


async def _send_stop(url: str, game_id: int, reason_code: int, timeout: float) -> str:
    import websockets

    async with websockets.connect(url, open_timeout=timeout, close_timeout=1) as ws:
        for msg in _HANDSHAKE:
            await ws.send(json.dumps(msg))
            try:
                await asyncio.wait_for(ws.recv(), timeout=timeout)
            except asyncio.TimeoutError:
                pass

        await ws.send(json.dumps(_stop_payload(game_id, reason_code), ensure_ascii=False))
        raw = await asyncio.wait_for(ws.recv(), timeout=timeout)

    try:
        reply = json.loads(raw)
    except Exception:  # noqa: BLE001
        return f"返回无法解析：{str(raw)[:120]}"
    if int(reply.get("code") or 0) == 200:
        return ""
    return f"SDK 返回 {reply.get('code')}：{reply.get('msg') or str(raw)[:120]}"


def stop_acceleration(game_id: int = -1, reason_code: int = REASON_PAUSED,
                      timeout: float = 3.0) -> tuple[bool, str]:
    """让雷神 SDK 结束加速会话。返回 (是否成功, 失败原因)。

    任何异常都只返回失败，不抛出 —— 调用方是监控线程，不能因此中断主流程。
    """
    if not _LOCK.acquire(timeout=timeout + 2):
        return False, "上一次会话同步还没结束"
    try:
        url = read_ws_url()
        asyncio.run(_send_stop(url, game_id, reason_code, timeout))
        return True, ""
    except ImportError:
        return False, "缺少 websockets 库"
    except Exception as exc:  # noqa: BLE001
        return False, str(exc) or exc.__class__.__name__
    finally:
        _LOCK.release()


def available() -> bool:
    """客户端是否在线（决定界面上要不要显示「同步客户端」按钮）。"""
    return _sdk_dir() is not None
