# -*- coding: utf-8 -*-
"""Luồng lưu đáp án / nộp bài: chuẩn hoá đáp án -> PUT lên S3 -> (tuỳ chế độ) chờ -> nộp."""
import asyncio
import re
import time
from typing import Any, Dict, List, Tuple

from fastapi import HTTPException

import config

# Số thập phân luôn dùng dấu phẩy: 2.5 -> 2,5. Số có >= 2 dấu chấm (1.000.000) giữ nguyên.
_DECIMAL = re.compile(r"(?<![\d.,])(\d+)\.(\d+)(?![\d.,])")


def decimal_comma(text: str) -> str:
    return _DECIMAL.sub(r"\1,\2", text)


def normalize_answers(raw: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], int]:
    """Làm sạch danh sách đáp án. Câu chưa có nội dung bị bỏ (không gửi). Trả về (đáp án, số câu bỏ)."""
    if len(raw) > config.MAX_ANSWERS:
        raise HTTPException(status_code=413, detail="Quá nhiều câu trả lời")
    clean: List[Dict[str, Any]] = []
    skipped = 0
    for a in raw:
        step = a.get("stepId")
        ids = [i for i in (a.get("optionId") or []) if i not in (None, "")]
        texts = [str(t).strip() for t in (a.get("optionText") or []) if t is not None and str(t).strip()]
        if step is None:
            skipped += 1
        elif ids:                                   # trắc nghiệm: đúng 1 lựa chọn
            clean.append({"stepId": step, "optionId": ids[:1], "optionText": []})
        elif texts:                                 # đúng/sai ("true"/"false") hoặc trả lời ngắn
            out = []
            for t in texts[:8]:
                low = t.lower()
                out.append(low if low in ("true", "false") else decimal_comma(t)[:config.MAX_TEXT_LEN])
            clean.append({"stepId": step, "optionId": [], "optionText": out})
        else:
            skipped += 1
    return clean, skipped


def _to_seconds(ts: int) -> int:
    """startTime có thể là giây hoặc mili-giây."""
    return int(ts / 1000) if ts and ts > 10 ** 11 else int(ts or 0)


async def run(client, put_url: str, assign_id: str, start_time: int,
              answers: List[Dict[str, Any]], mode: str, wait_minutes: int) -> Dict[str, Any]:
    """mode: "1" nộp ngay, "2" hẹn giờ rồi nộp, "3" chỉ lưu đáp án."""
    clean, skipped = normalize_answers(answers)
    if mode == "3" and not clean:
        raise HTTPException(status_code=400, detail="Chưa có đáp án nào để gửi")

    ok, msg = await asyncio.to_thread(client.upload_answers, put_url, clean)
    if not ok:
        raise HTTPException(status_code=502, detail=f"Không lưu được đáp án lên Onluyen ({msg})")

    if mode == "3":
        return {"message": "Đã lưu đáp án thành công, KHÔNG nộp bài.", "saved": len(clean), "skipped": skipped, "score": None}

    if mode == "2":
        target = min(max(wait_minutes, 0), config.MAX_WAIT_MINUTES) * 60
        elapsed = max(0, int(time.time()) - _to_seconds(start_time))
        if target > elapsed:
            await asyncio.sleep(target - elapsed)

    res = await asyncio.to_thread(client.submit, assign_id)
    if not res.get("success", True):
        raise HTTPException(status_code=502, detail=f"Onluyen từ chối nộp bài: {res.get('message')}")

    info = res.get("result", {}) or {}
    score = info.get("totalScore") or info.get("score")
    message = "Nộp bài thành công!" + (f" Điểm: {score}/10" if score is not None else "")
    return {"message": message, "saved": len(clean), "skipped": skipped, "score": score}
