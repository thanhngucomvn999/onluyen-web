# [web-upgrade-v3]
# -*- coding: utf-8 -*-
"""Điểm vào: tạo app, middleware, gắn các router. Logic nằm trong từng module riêng:

  config.py            cấu hình (biến môi trường)
  session.py           phiên đăng nhập: token, giới hạn đăng nhập sai
  security.py          kiểm tra đầu vào (assign_id, put_url)
  onluyen_client.py    gọi API Onluyen
  routes_account.py    /api/health, /api/login, /api/assignments
  routes_questions.py  /api/get_questions   (dữ liệu: questions.py, ảnh: images.py)
  routes_submit.py     /api/submit          (luồng: submission.py)
  gemini_models.py     danh sách model Gemini
  ai_solver.py         /api/solve (giải bằng AI, giữ nguyên như cũ)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

import config
from ai_solver import router as ai_router
from routes_account import router as account_router
from routes_questions import router as questions_router
from routes_submit import router as submit_router

app = FastAPI(title="Onluyen web")

app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
    max_age=600,
)


@app.middleware("http")
async def _security_headers(request, call_next):
    resp = await call_next(request)
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


for _router in (account_router, questions_router, submit_router, ai_router):
    app.include_router(_router)
