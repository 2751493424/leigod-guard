"""雷神加速器 Web API 客户端（webapi.leigod.com）。"""

from __future__ import annotations

import threading
import time

import requests

BASE_URL = "https://webapi.leigod.com"

_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
    "cache-control": "no-cache",
    "content-type": "application/json",
    "pragma": "no-cache",
    "origin": "https://www.leigod.com",
    "referer": "https://www.leigod.com/",
    "referrer-policy": "strict-origin-when-cross-origin",
    "user-agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
}


class LeigodError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg or f"雷神接口错误(code={code})")
        self.code = code
        self.msg = msg or f"雷神接口错误(code={code})"


def looks_auth_error(msg: str) -> bool:
    """粗略判断错误信息是否为令牌/登录失效类。"""
    if not msg:
        return False
    low = msg.lower()
    return any(k in low for k in ("token", "auth", "login", "登录", "令牌", "账号", "失效", "过期"))


class LeigodClient:
    def __init__(self, token: str = ""):
        self._token = token or ""
        self._lock = threading.Lock()
        self.session = requests.Session()
        self.session.headers.update(_HEADERS)

    def set_token(self, token: str):
        with self._lock:
            self._token = token or ""

    @property
    def token(self) -> str:
        with self._lock:
            return self._token

    def _post(self, path: str, payload: dict | None = None, timeout: float = 10.0) -> dict:
        body = dict(payload or {})
        with self._lock:
            body.setdefault("account_token", self._token)
        body.setdefault("lang", "zh_CN")
        try:
            resp = self.session.post(BASE_URL + path, json=body, timeout=timeout)
        except requests.RequestException as exc:
            raise LeigodError(-1, f"网络请求失败：{exc}") from exc
        if resp.status_code == 403:
            raise LeigodError(403, "雷神服务器拒绝访问(403)")
        try:
            data = resp.json()
        except ValueError as exc:
            raise LeigodError(resp.status_code, f"响应解析失败(HTTP {resp.status_code})") from exc
        return data

    # ---- 接口 ----
    def user_info(self, timeout: float = 10.0) -> dict:
        data = self._post("/api/user/info", timeout=timeout)
        if data.get("code") != 0:
            raise LeigodError(data.get("code"), data.get("msg"))
        return data.get("data") or {}

    def pause(self, timeout: float = 10.0) -> dict:
        """返回完整响应 {code, msg}，由调用方判定成功与否。"""
        return self._post("/api/user/pause", timeout=timeout)

    def recover(self, timeout: float = 10.0) -> dict:
        return self._post("/api/user/recover", timeout=timeout)


def call_pause(client: LeigodClient, timeout: float = 10.0) -> tuple[bool, str]:
    """执行暂停；若报“已暂停”之类错误则复核状态后视为成功。

    timeout 用于关机场景：系统只给几秒钟，宁可失败也不能拖住关机。
    """
    raw = client.pause(timeout=timeout)
    code, msg = raw.get("code"), raw.get("msg") or ""
    if code == 0:
        return True, msg
    try:
        info = client.user_info(timeout=timeout)
    except LeigodError:
        raise LeigodError(code, msg or "暂停失败")
    if info.get("pause_status_id") == 1:
        return True, msg or "当前已处于暂停状态"
    raise LeigodError(code, msg or "暂停失败")


def call_recover(client: LeigodClient) -> tuple[bool, str]:
    raw = client.recover()
    code, msg = raw.get("code"), raw.get("msg") or ""
    if code == 0:
        return True, msg
    try:
        info = client.user_info()
    except LeigodError:
        raise LeigodError(code, msg or "恢复失败")
    if info.get("pause_status_id") != 1:
        return True, msg or "当前未处于暂停状态"
    raise LeigodError(code, msg or "恢复失败")


def format_info(info: dict) -> dict:
    """从 user_info 提取展示字段（字段名不确定，做防御式提取）。"""
    info = info or {}
    username = ""
    for key in ("username", "nickname", "uname", "account", "mobile", "phone"):
        if info.get(key):
            username = str(info[key])
            break
    expire_text = ""
    for key in ("expire_time", "expire", "end_time", "surplus_time", "remain_time", "validity_time"):
        value = info.get(key)
        if value in (None, "", 0):
            continue
        try:
            num = float(value)
            if num > 1e12:
                num /= 1000.0
            if num > 1e9:
                expire_text = time.strftime("%Y-%m-%d %H:%M", time.localtime(num))
            else:
                expire_text = str(value)
        except (TypeError, ValueError):
            expire_text = str(value)
        break
    # 剩余可加速时长：优先 expiry_time_samp（秒），退回 user_pause_time（秒）
    remain_seconds = 0
    for key in ("expiry_time_samp", "user_pause_time", "pause_time"):
        value = info.get(key)
        try:
            num = int(float(value))
        except (TypeError, ValueError):
            continue
        if num > 0:
            remain_seconds = num
            break
    remain_text = ""
    text_value = info.get("expiry_time")
    if isinstance(text_value, str) and text_value.strip():
        remain_text = text_value.strip()
    elif remain_seconds:
        remain_text = format_duration(remain_seconds)

    raw = {
        k: v
        for k, v in list(info.items())[:30]
        if isinstance(v, (str, int, float, bool)) and k != "account_token"
    }
    return {
        "username": username,
        "expire_text": expire_text,
        "paused": info.get("pause_status_id") == 1,
        "remain_seconds": remain_seconds,
        "remain_text": remain_text,
        "raw": raw,
    }


def format_duration(seconds: int) -> str:
    """把秒数格式化成「9天20小时」「3小时56分」这类中文描述。"""
    seconds = max(0, int(seconds))
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    if days:
        return f"{days}天{hours}小时" if hours else f"{days}天"
    if hours:
        return f"{hours}小时{minutes}分" if minutes else f"{hours}小时"
    return f"{minutes}分" if minutes else f"{seconds}秒"
