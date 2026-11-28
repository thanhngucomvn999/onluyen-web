# -*- coding: utf-8 -*-
"""Các hàm bảo vệ: giới hạn đăng nhập sai, kiểm tra token, put_url, assign_id."""
import base64
import hashlib
import json
import os
import re
import threading
import time
from collections import defaultdict, deque
from typing import Optional
from urllib.parse import urlparse

from fastapi import HTTPException

_LOCK = threading.Lock()
_FAILS = defaultdict(deque)
WINDOW_SEC = 600   # cửa sổ 10 phút
MAX_FAILS = 5      # tối đa 5 lần sai / tài khoản / cửa sổ (tránh bị Onluyen khóa tài khoản)
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _k(username: str) -> str:
    return hashlib.sha256((username or "").strip().lower().encode("utf-8")).hexdigest()[:20]


def _prune(dq, now: float) -> None:
    while dq and now - dq[0] > WINDOW_SEC:
        dq.popleft()


def check_login_allowed(username: str) -> None:
    now = time.time()
    with _LOCK:
        dq = _FAILS[_k(username)]
        _prune(dq, now)
        if len(dq) >= MAX_FAILS:
            wait_min = max(1, int(WINDOW_SEC - (now - dq[0])) // 60)
            raise HTTPException(status_code=429, detail=f"Đăng nhập sai quá nhiều lần. Thử lại sau ~{wait_min} phút.")


def record_login_failure(username: str) -> None:
    now = time.time()
    with _LOCK:
        if len(_FAILS) > 5000:
            for key in [key for key, dq in _FAILS.items() if not dq or now - dq[-1] > WINDOW_SEC]:
                _FAILS.pop(key, None)
        dq = _FAILS[_k(username)]
        _prune(dq, now)
        dq.append(now)


def clear_login_failures(username: str) -> None:
    with _LOCK:
        _FAILS.pop(_k(username), None)


def require_token(authorization: Optional[str]) -> str:
    """Lấy token từ header Authorization: Bearer <token>; từ chối token thiếu / hết hạn."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Thiếu token đăng nhập")
    tk = authorization[7:].strip()
    if not tk or len(tk) > 4096:
        raise HTTPException(status_code=401, detail="Token không hợp lệ")
    parts = tk.split(".")
    if len(parts) == 3:  # JWT: chỉ kiểm tra hạn dùng nếu đọc được
        try:
            pad = parts[1] + "=" * (-len(parts[1]) % 4)
            exp = json.loads(base64.urlsafe_b64decode(pad.encode())).get("exp")
            if isinstance(exp, (int, float)) and exp < time.time():
                raise HTTPException(status_code=401, detail="Phiên đăng nhập đã hết hạn")
        except HTTPException:
            raise
        except Exception:
            pass
    return tk


def check_id(value: str) -> str:
    if not _ID_RE.match(value or ""):
        raise HTTPException(status_code=400, detail="assign_id không hợp lệ")
    return value


def check_put_url(url: str) -> None:
    """Chặn SSRF: chỉ cho PUT lên host S3 / onluyen (chỉnh bằng biến môi trường PUT_URL_HOSTS)."""
    suffixes = [s.strip().lower() for s in os.getenv("PUT_URL_HOSTS", ".amazonaws.com,.onluyen.vn").split(",") if s.strip()]
    u = urlparse(url or "")
    host = (u.hostname or "").lower()
    ok = u.scheme == "https" and any(host == s.lstrip(".") or host.endswith(s) for s in suffixes)
    if not ok:
        raise HTTPException(status_code=400, detail="put_url không hợp lệ")
