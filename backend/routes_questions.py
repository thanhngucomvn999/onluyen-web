# -*- coding: utf-8 -*-
"""Endpoint nhận đề: tải đề từ Onluyen, xử lý (questions.py) và trả cho web."""
import hashlib
import time
from typing import Any, Dict, Optional

import requests
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

import config
import security
import session
from onluyen_client import OnluyenClient
from questions import build_payload

router = APIRouter()
_CACHE: Dict[str, Any] = {}


class GetQuestionsReq(BaseModel):
    assign_id: str


@router.post("/api/get_questions")
def api_get_questions(req: GetQuestionsReq, authorization: Optional[str] = Header(None)):
    tk = session.require_token(authorization)
    security.check_id(req.assign_id)
    now = time.time()
    key = hashlib.sha256(f"{tk}|{req.assign_id}".encode("utf-8")).hexdigest()
    hit = _CACHE.get(key)
    if hit and now - hit[0] < config.QUESTION_CACHE_TTL:
        return hit[1]
    for k in [k for k, v in _CACHE.items() if now - v[0] >= config.QUESTION_CACHE_TTL]:
        _CACHE.pop(k, None)

    try:
        test_data = OnluyenClient.from_token(tk).get_test_data(req.assign_id)
    except requests.RequestException:
        raise HTTPException(status_code=502, detail="Onluyen phản hồi chậm hoặc lỗi mạng, thử lại.")
    if not test_data:
        raise HTTPException(status_code=400, detail="Không tải được đề")
    payload = build_payload(test_data)
    _CACHE[key] = (now, payload)
    return payload
