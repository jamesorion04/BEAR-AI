from __future__ import annotations

import ctypes
import json
import re
import uuid
from ctypes import wintypes
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

"""Local account-entry storage.

This module intentionally stores only non-secret profile/entry metadata.
Website passwords, one-time codes, cookies and API tokens must never be saved
here. The file is encrypted for the current Windows user through DPAPI.
"""

FILE_NAME = "accounts.dat"
MAX_ITEMS = 200
MAX_TEXT = 500

_FORBIDDEN_PATTERN = re.compile(
    r"(?:password|passwd|pwd|secret|token|cookie|验证码|密码|口令|密钥)\s*[:=：]\s*\S+",
    re.IGNORECASE,
)
_FORBIDDEN_KEYS = {
    "password",
    "passwd",
    "pwd",
    "secret",
    "token",
    "cookie",
    "authorization",
    "private_key",
    "密码",
    "口令",
    "验证码",
    "密钥",
}


class DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _crypt32():
    crypt32 = ctypes.WinDLL("crypt32.dll", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32.dll", use_last_error=True)
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(DATA_BLOB),
        wintypes.LPCWSTR,
        ctypes.POINTER(DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(DATA_BLOB),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(DATA_BLOB),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(DATA_BLOB),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    return crypt32, kernel32


def _protect(raw: bytes) -> bytes:
    crypt32, kernel32 = _crypt32()
    input_blob = DATA_BLOB(len(raw), ctypes.cast(ctypes.create_string_buffer(raw, len(raw)), ctypes.POINTER(ctypes.c_char)))
    output_blob = DATA_BLOB()
    if not crypt32.CryptProtectData(ctypes.byref(input_blob), "BEAR AI account entries", None, None, None, 0, ctypes.byref(output_blob)):
        raise OSError(ctypes.get_last_error(), "Windows DPAPI 加密失败")
    try:
        return ctypes.string_at(output_blob.pbData, output_blob.cbData)
    finally:
        kernel32.LocalFree(output_blob.pbData)


def _unprotect(blob: bytes) -> bytes:
    crypt32, kernel32 = _crypt32()
    input_blob = DATA_BLOB(len(blob), ctypes.cast(ctypes.create_string_buffer(blob, len(blob)), ctypes.POINTER(ctypes.c_char)))
    output_blob = DATA_BLOB()
    if not crypt32.CryptUnprotectData(ctypes.byref(input_blob), None, None, None, None, 0, ctypes.byref(output_blob)):
        raise OSError(ctypes.get_last_error(), "Windows DPAPI 解密失败")
    try:
        return ctypes.string_at(output_blob.pbData, output_blob.cbData)
    finally:
        kernel32.LocalFree(output_blob.pbData)


def store_path(base_dir: str | Path) -> Path:
    return Path(base_dir) / FILE_NAME


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _clean_text(value: Any, max_length: int = MAX_TEXT) -> str:
    text = str(value or "").strip()
    return text[:max_length]


def normalize_url(value: str) -> str:
    url = _clean_text(value, 1000)
    if not url:
        raise ValueError("登录网址不能为空。")
    if "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("请输入有效的 http/https 登录网址。")
    return url


def normalize_account(payload: dict[str, Any], existing: dict[str, Any] | None = None) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("账号数据格式不正确。")

    for key in payload:
        if str(key).lower() in _FORBIDDEN_KEYS:
            raise ValueError("BEAR AI 不保存密码、验证码、Cookie 或 Token；请使用浏览器密码管理器。")

    allowed_text = {
        "provider": 80,
        "provider_id": 80,
        "display_name": 120,
        "account_label": 200,
        "login_url": 1000,
        "note": MAX_TEXT,
    }
    cleaned: dict[str, str] = {}
    for key, limit in allowed_text.items():
        cleaned[key] = _clean_text(payload.get(key), limit)

    combined = "\n".join(cleaned.values())
    if _FORBIDDEN_PATTERN.search(combined):
        raise ValueError("备注中似乎包含密码、验证码、Cookie 或 Token；请删除后再保存。")

    display_name = cleaned["display_name"] or cleaned["provider"]
    if not display_name:
        raise ValueError("请填写平台名称。")
    login_url = normalize_url(cleaned["login_url"])

    current = dict(existing or {})
    account_id = str(current.get("id") or payload.get("id") or uuid.uuid4().hex)
    created_at = str(current.get("created_at") or _now())

    return {
        "id": account_id,
        "provider_id": cleaned["provider_id"] or "custom",
        "provider": cleaned["provider"] or display_name,
        "display_name": display_name,
        "account_label": cleaned["account_label"],
        "login_url": login_url,
        "note": cleaned["note"],
        "created_at": created_at,
        "updated_at": _now(),
        "last_used_at": str(current.get("last_used_at") or ""),
    }


def load_accounts(base_dir: str | Path) -> list[dict[str, Any]]:
    path = store_path(base_dir)
    if not path.exists():
        return []
    raw = path.read_bytes()
    if not raw:
        return []
    data = json.loads(_unprotect(raw).decode("utf-8"))
    items = data.get("accounts", []) if isinstance(data, dict) else []
    if not isinstance(items, list):
        return []
    accounts = [item for item in items if isinstance(item, dict) and item.get("id") and item.get("login_url")]
    accounts.sort(key=lambda x: str(x.get("last_used_at") or x.get("updated_at") or ""), reverse=True)
    return accounts[:MAX_ITEMS]


def list_accounts_safe(base_dir: str | Path) -> list[dict[str, Any]]:
    try:
        return load_accounts(base_dir)
    except Exception:
        return []


def save_accounts(base_dir: str | Path, accounts: list[dict[str, Any]]) -> None:
    path = store_path(base_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"version": 1, "accounts": accounts[:MAX_ITEMS]}, ensure_ascii=False, indent=2).encode("utf-8")
    encrypted = _protect(payload)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(encrypted)
    tmp.replace(path)


def upsert_account(base_dir: str | Path, payload: dict[str, Any]) -> list[dict[str, Any]]:
    accounts = load_accounts(base_dir)
    account_id = str(payload.get("id") or "").strip()
    existing = next((item for item in accounts if item.get("id") == account_id), None)
    account = normalize_account(payload, existing)

    if existing:
        accounts = [account if item.get("id") == account["id"] else item for item in accounts]
    else:
        accounts.insert(0, account)

    save_accounts(base_dir, accounts)
    return load_accounts(base_dir)


def delete_account(base_dir: str | Path, account_id: str) -> list[dict[str, Any]]:
    account_id = str(account_id or "").strip()
    accounts = [item for item in load_accounts(base_dir) if item.get("id") != account_id]
    save_accounts(base_dir, accounts)
    return accounts


def mark_used(base_dir: str | Path, account_id: str) -> dict[str, Any] | None:
    accounts = load_accounts(base_dir)
    target = None
    for item in accounts:
        if item.get("id") == str(account_id):
            item["last_used_at"] = _now()
            item["updated_at"] = _now()
            target = dict(item)
            break
    if target is None:
        return None
    save_accounts(base_dir, accounts)
    return target
