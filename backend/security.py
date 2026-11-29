# -*- coding: utf-8 -*-
"""Kiểm tra đầu vào có thể bị lợi dụng: assign_id, put_url (chặn SSRF)."""
import re
from urllib.parse import urlparse

from fastapi import HTTPException

import config

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def check_id(value: str) -> str:
    if not _ID_RE.match(value or ""):
        raise HTTPException(status_code=400, detail="assign_id không hợp lệ")
    return value


def check_put_url(url: str) -> None:
    """Chỉ cho PUT lên host S3 / onluyen (chỉnh bằng biến môi trường PUT_URL_HOSTS)."""
    u = urlparse(url or "")
    host = (u.hostname or "").lower()
    ok = u.scheme == "https" and any(host == s.lstrip(".") or host.endswith(s) for s in config.PUT_URL_HOSTS)
    if not ok:
        raise HTTPException(status_code=400, detail="put_url không hợp lệ")
