"""令牌的本地加密存储（Windows DPAPI）。

雷神 account_token 相当于账号密码，明文写进 config.json 的话，任何能读到该文件的
程序都能直接拿去用。这里用 Windows 自带的 DPAPI 加密：

* 密文与「本机 + 当前 Windows 用户」绑定，拷到别的机器或别的账户都解不开；
* 额外传入一段固定 entropy，避免网上那种「DPAPI 一键解密」脚本直接还原；
* 解密只在进程内存里发生，磁盘上永远只有密文。

非 Windows 或 DPAPI 不可用时返回 None，调用方回退到明文，功能不受影响。
"""

from __future__ import annotations

import base64
import ctypes
import sys
from ctypes import wintypes

PREFIX = "dpapi:v1:"
_ENTROPY = b"LeigodGuard/token/v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x1


class _BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _make_blob(data: bytes):
    """构造 DATA_BLOB，并把底层 buffer 一起返回，防止被 GC 回收。"""
    buf = ctypes.create_string_buffer(data, len(data)) if data else ctypes.create_string_buffer(1)
    return _BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _libs():
    return (
        ctypes.WinDLL("crypt32", use_last_error=True),
        ctypes.WinDLL("kernel32", use_last_error=True),
    )


def available() -> bool:
    """当前环境能否使用 DPAPI。"""
    if sys.platform != "win32":
        return False
    try:
        _libs()
        return True
    except OSError:
        return False


def _encrypt(data: bytes) -> bytes | None:
    try:
        crypt32, kernel32 = _libs()
        func = crypt32.CryptProtectData
        func.argtypes = [
            ctypes.POINTER(_BLOB),      # pDataIn
            wintypes.LPCWSTR,           # szDataDescr
            ctypes.POINTER(_BLOB),      # pOptionalEntropy
            ctypes.c_void_p,            # pvReserved
            ctypes.c_void_p,            # pPromptStruct
            wintypes.DWORD,             # dwFlags
            ctypes.POINTER(_BLOB),      # pDataOut
        ]
        func.restype = wintypes.BOOL

        in_blob, _in_buf = _make_blob(data)
        ent_blob, _ent_buf = _make_blob(_ENTROPY)
        out = _BLOB()
        ok = func(
            ctypes.byref(in_blob),
            "LeigodGuard",
            ctypes.byref(ent_blob),
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out),
        )
        if not ok:
            return None
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            kernel32.LocalFree.argtypes = [ctypes.c_void_p]
            kernel32.LocalFree.restype = ctypes.c_void_p
            kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))
    except (OSError, AttributeError):
        return None


def _decrypt(data: bytes) -> bytes | None:
    try:
        crypt32, kernel32 = _libs()
        func = crypt32.CryptUnprotectData
        func.argtypes = [
            ctypes.POINTER(_BLOB),          # pDataIn
            ctypes.POINTER(wintypes.LPWSTR),  # ppszDataDescr
            ctypes.POINTER(_BLOB),          # pOptionalEntropy
            ctypes.c_void_p,                # pvReserved
            ctypes.c_void_p,                # pPromptStruct
            wintypes.DWORD,                 # dwFlags
            ctypes.POINTER(_BLOB),          # pDataOut
        ]
        func.restype = wintypes.BOOL

        in_blob, _in_buf = _make_blob(data)
        ent_blob, _ent_buf = _make_blob(_ENTROPY)
        out = _BLOB()
        ok = func(
            ctypes.byref(in_blob),
            None,
            ctypes.byref(ent_blob),
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out),
        )
        if not ok:
            return None
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            kernel32.LocalFree.argtypes = [ctypes.c_void_p]
            kernel32.LocalFree.restype = ctypes.c_void_p
            kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))
    except (OSError, AttributeError):
        return None


def protect(token: str) -> str | None:
    """加密令牌，返回带前缀的密文；失败返回 None。"""
    if not token:
        return None
    raw = _encrypt(token.encode("utf-8"))
    if not raw:
        return None
    return PREFIX + base64.b64encode(raw).decode("ascii")


def unprotect(stored: str) -> str | None:
    """解密密文；不是本模块写出的密文或解密失败时返回 None。"""
    if not stored or not stored.startswith(PREFIX):
        return None
    try:
        raw = base64.b64decode(stored[len(PREFIX):], validate=True)
    except (ValueError, TypeError):
        return None
    plain = _decrypt(raw)
    if not plain:
        return None
    try:
        return plain.decode("utf-8")
    except UnicodeDecodeError:
        return None
