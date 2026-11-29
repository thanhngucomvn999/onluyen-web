# -*- coding: utf-8 -*-
"""Endpoint tài khoản: health, login, danh sách bài."""
from typing import Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

import session
from onluyen_client import OnluyenClient

router = APIRouter()


class LoginReq(BaseModel):
    username: str
    password: str


@router.get("/api/health")
def api_health():
    return {"ok": True, "v": 3}


@router.post("/api/login")
def api_login(req: LoginReq):
    session.check_login_allowed(req.username)
    client = OnluyenClient()
    success, result = client.login(req.username, req.password)
    if success:
        session.clear_login_failures(req.username)
        return result
    if str(result).startswith("HTTP 4"):   # chỉ tính khi Onluyen từ chối thông tin đăng nhập
        session.record_login_failure(req.username)
    raise HTTPException(status_code=401, detail="Đăng nhập thất bại, kiểm tra lại tài khoản / mật khẩu")


@router.get("/api/assignments")
def api_assignments(status: str = "todo", authorization: Optional[str] = Header(None)):
    tk = session.require_token(authorization)
    if status not in ("todo", "done"):
        status = "todo"
    return OnluyenClient.from_token(tk).get_assignments(filter_status=status)
