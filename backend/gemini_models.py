# -*- coding: utf-8 -*-
"""Model Gemini hợp lệ. Cập nhật danh sách: sửa file này (hoặc chạy lại up.py bản mới)."""
import re

DEFAULT_MODEL = "gemini-3.8-flash"

# Thứ tự thử lại khi model chính gọi lỗi
FALLBACKS = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]

# Đã ngừng hoạt động: tự chuyển sang DEFAULT_MODEL thay vì gọi lỗi
SHUT_DOWN = {
    "gemini-2.0-flash", "gemini-2.0-flash-lite",
    "gemini-1.5-flash", "gemini-1.5-pro", "gemini-1.5-flash-8b",
    "gemini-3-pro-preview", "gemini-3.1-flash-lite-preview",
}

_OK = re.compile(r"^[a-z0-9][a-z0-9.\-]{0,62}$")


def normalize(model):
    """Chuẩn hoá tên model: rỗng / ký tự lạ / model đã tắt -> DEFAULT_MODEL (cũng chặn chèn ký tự vào URL)."""
    m = (model or "").strip().lower()
    if not m or not _OK.match(m) or m in SHUT_DOWN:
        return DEFAULT_MODEL
    return m
