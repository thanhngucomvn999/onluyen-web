# -*- coding: utf-8 -*-
"""Gọi API Onluyen: đăng nhập, danh sách bài, tải đề, lưu đáp án (S3), nộp bài."""
import base64
import json
import time
from typing import Any, Dict, List, Optional, Tuple

import requests
from fastapi import HTTPException

import config


class OnluyenClient:
    LOGIN_URL = "https://oauth.onluyen.vn/api/account/login"
    BASE_API = "https://api-elb.onluyen.vn/api"

    def __init__(self, username: str = "", password: str = ""):
        self.username = username
        self.password = password
        self.token = ""
        self.user_id = ""
        self.display_name = ""
        self.school_id = config.SCHOOL_ID
        self.school_year = config.SCHOOL_YEAR
        self.code_app = "SCHOOL"
        self.session = requests.Session()
        self.session.headers.update({
            "accept": "application/json, text/plain, */*",
            "origin": "https://app.onluyen.vn",
            "referer": "https://app.onluyen.vn/",
            "user-agent": config.USER_AGENT,
        })

    @classmethod
    def from_token(cls, token: str) -> "OnluyenClient":
        c = cls()
        c.token = token
        c.session.headers.update({"authorization": f"Bearer {token}"})
        return c

    # ---------------- đăng nhập ----------------
    def login(self, username: Optional[str] = None, password: Optional[str] = None) -> Tuple[bool, Any]:
        u = username or self.username
        p = password or self.password
        if not u or not p:
            return False, "Thiếu tài khoản hoặc mật khẩu"
        payload = {"userName": u, "password": p, "codeApp": self.code_app}
        try:
            res = self.session.post(self.LOGIN_URL, json=payload, timeout=15)
            if res.status_code == 200:
                data = res.json()
                self.token = data.get("access_token", "")
                if not self.token:
                    return False, "Không có token trong response"
                if "." in self.token:
                    try:
                        part = self.token.split(".")[1]
                        padded = part + "=" * (-len(part) % 4)
                        claims = json.loads(base64.urlsafe_b64decode(padded.encode()).decode("utf-8"))
                        self.user_id = claims.get("sub", "")
                        self.display_name = claims.get("name", "") or claims.get("displayName", "")
                    except Exception:
                        pass
                self.session.headers.update({
                    "authorization": f"Bearer {self.token}",
                    "schoolyear": self.school_year,
                    "schoolid": self.school_id,
                    "userid": self.user_id,
                })
                return True, {"token": self.token, "display_name": self.display_name}
            return False, f"HTTP {res.status_code}"
        except requests.RequestException as e:
            return False, type(e).__name__

    # ---------------- bài tập ----------------
    def get_assignments(self, filter_status: str = "todo", page_size: int = 50) -> List[Dict[str, Any]]:
        url = f"{self.BASE_API}/school-online/assignment/assign-student-suggest?pageIndex=1&pageSize={page_size}"
        res = self.session.get(url, timeout=15)
        if res.status_code == 401:
            raise HTTPException(status_code=401, detail="Phiên đăng nhập đã hết hạn")
        if res.status_code != 200:
            return []
        result = []
        for item in res.json().get("data", []) or []:
            st = item.get("status", 0)
            if filter_status == "todo" and st not in (0, 1):
                continue
            if filter_status == "done" and st not in (2, 3):
                continue
            result.append({
                "assignId": item.get("assignId"),
                "name": item.get("name"),
                "className": item.get("className", ""),
                "status": st,
                "statusText": "Đã nộp" if st in (2, 3) else "Đang làm" if st == 1 else "Chưa làm",
                "totalScore": item.get("totalScore"),
                "score": item.get("score"),
                "timeStart": item.get("timeStart"),
                "timeEnd": item.get("timeEnd"),
            })
        return result

    def get_test_data(self, assign_id: str) -> Optional[Dict[str, Any]]:
        try:  # kích hoạt "start" cho bài mới; lỗi ở bước này không chặn việc tải đề
            self.session.post(f"{self.BASE_API}/school-online/assignment/start/{assign_id}", json={}, timeout=15)
        except requests.RequestException:
            pass
        res = self.session.get(f"{self.BASE_API}/school-online/assignment/doing/{assign_id}", timeout=20)
        if res.status_code == 200:
            return res.json().get("data")
        res = self.session.get(f"{self.BASE_API}/school-online/assignment/detail/{assign_id}", timeout=20)
        if res.status_code == 200:
            return res.json().get("data")
        return None

    # ---------------- lưu đáp án / nộp ----------------
    def upload_answers(self, put_url: str, answers: List[Dict[str, Any]]) -> Tuple[bool, str]:
        """PUT đáp án lên S3 (pre-signed URL). Gửi UTF-8 để đáp án tiếng Việt không bị lỗi mã hoá."""
        body = json.dumps(answers, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Origin": "https://app.onluyen.vn",
            "Referer": "https://app.onluyen.vn/",
        }
        last = "không rõ"
        for attempt in range(3):
            try:
                res = requests.put(put_url, data=body, headers=headers, timeout=20)
                if res.status_code == 200:
                    return True, "ok"
                last = f"HTTP {res.status_code}"
                if res.status_code < 500:   # 4xx: thử lại cũng vô ích
                    break
            except requests.RequestException as e:
                last = type(e).__name__
            time.sleep(0.6 * (attempt + 1))
        return False, last

    upload_to_s3 = upload_answers  # tên cũ

    def submit(self, assign_id: str) -> Dict[str, Any]:
        url = f"{self.BASE_API}/school-online/assignment/submit/{assign_id}"
        try:
            res = self.session.post(url, json={}, timeout=20)
        except requests.RequestException as e:
            return {"success": False, "message": type(e).__name__}
        if res.status_code == 200:
            return res.json()
        return {"success": False, "message": f"HTTP {res.status_code}: {res.text[:200]}"}
