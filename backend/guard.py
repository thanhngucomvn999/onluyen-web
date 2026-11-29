# -*- coding: utf-8 -*-
"""Tương thích ngược: guard.py cũ đã tách thành session.py (phiên) và security.py (kiểm tra đầu vào)."""
from session import (  # noqa: F401
    check_login_allowed, clear_login_failures, record_login_failure, require_token,
)
from security import check_id, check_put_url  # noqa: F401
