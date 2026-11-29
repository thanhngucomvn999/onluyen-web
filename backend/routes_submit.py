# -*- coding: utf-8 -*-
"""Endpoint lưu đáp án / nộp bài (logic nằm ở submission.py)."""
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Header
from pydantic import BaseModel

import security
import session
import submission
from onluyen_client import OnluyenClient

router = APIRouter()


class SubmitReq(BaseModel):
    assign_id: str
    put_url: str
    start_time: int = 0
    s3_answers: List[Dict[str, Any]]
    submit_mode: str = "1"
    wait_minutes: int = 0


@router.post("/api/submit")
async def api_submit(req: SubmitReq, authorization: Optional[str] = Header(None)):
    tk = session.require_token(authorization)
    security.check_id(req.assign_id)
    security.check_put_url(req.put_url)
    client = OnluyenClient.from_token(tk)
    return await submission.run(client, req.put_url, req.assign_id, req.start_time,
                                req.s3_answers, req.submit_mode, req.wait_minutes)
