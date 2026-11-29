# -*- coding: utf-8 -*-
"""Phiên đăng nhập: đọc / kiểm tra token, giới hạn đăng nhập sai."""
import base64
import hashlib
import json
import threading
import time
from collections import defaultdict, deque
from typing import Any, Dict, Optional

from fastapi import HTTPException

import config

_LOCK = threading.Lock()
_FAILS = defaultdict(deque)


def _key(username: str) -> str:
    return hashlib.sha256((username or "").strip().lower().encode("utf-8")).hexdigest()[:20]


def _prune(dq, now: float) -> None:
    while dq and now - dq[0] > config.LOGIN_WINDOW_SEC:
        dq.popleft()


def check_login_allowed(username: str) -> None:
    now = time.time()
    with _LOCK:
        dq = _FAILS[_key(username)]
        _prune(dq, now)
        if len(dq) >= config.LOGIN_MAX_FAILS:
            wait_min = max(1, int(config.LOGIN_WINDOW_SEC - (now - dq[0])) // 60)
            raise HTTPException(status_code=429, detail=f"Đăng nhập sai quá nhiều lần. Thử lại sau ~{wait_min} phút.")


def record_login_failure(username: str) -> None:
    now = time.time()
    with _LOCK:
        if len(_FAILS) > 5000:
            for k in [k for k, dq in _FAILS.items() if not dq or now - dq[-1] > config.LOGIN_WINDOW_SEC]:
                _FAILS.pop(k, None)
        dq = _FAILS[_key(username)]
        _prune(dq, now)
        dq.append(now)


def clear_login_failures(username: str) -> None:
    with _LOCK:
        _FAILS.pop(_key(username), None)


def token_claims(token: str) -> Dict[str, Any]:
    """Đọc payload của JWT (không xác thực chữ ký). Token không phải JWT -> {}."""
    parts = (token or "").split(".")
    if len(parts) != 3:
        return {}
    try:
        pad = parts[1] + "=" * (-len(parts[1]) % 4)
        data = json.loads(base64.urlsafe_b64decode(pad.encode()).decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def require_token(authorization: Optional[str]) -> str:
    """Lấy token từ header Authorization: Bearer <token>; từ chối token thiếu / hết hạn."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Thiếu token đăng nhập")
    tk = authorization[7:].strip()
    if not tk or len(tk) > 4096:
        raise HTTPException(status_code=401, detail="Token không hợp lệ")
    exp = token_claims(tk).get("exp")
    if isinstance(exp, (int, float)) and exp < time.time():
        raise HTTPException(status_code=401, detail="Phiên đăng nhập đã hết hạn")
    return tk
