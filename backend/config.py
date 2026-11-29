# -*- coding: utf-8 -*-
"""Cấu hình tập trung (đọc từ biến môi trường, có mặc định)."""
import os


def _list(name, default):
    return [x.strip() for x in os.getenv(name, default).split(",") if x.strip()]


ALLOWED_ORIGINS = _list("ALLOWED_ORIGINS", "*")
PUT_URL_HOSTS = [h.lower() for h in _list("PUT_URL_HOSTS", ".amazonaws.com,.onluyen.vn")]

SCHOOL_ID = os.getenv("SCHOOL_ID", "648")
SCHOOL_YEAR = os.getenv("SCHOOL_YEAR", "2026")
USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/127.0.0.0 Mobile Safari/537.36"
)

QUESTION_CACHE_TTL = 60      # giây: giữ đề đã parse để mở lại / reload nhanh
LOGIN_MAX_FAILS = 5          # số lần đăng nhập sai tối đa
LOGIN_WINDOW_SEC = 600       # trong cửa sổ 10 phút
MAX_WAIT_MINUTES = int(os.getenv("MAX_WAIT_MINUTES", "30"))
MAX_ANSWERS = 500
MAX_TEXT_LEN = 500
