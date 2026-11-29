# -*- coding: utf-8 -*-
"""Giải bằng AI.

Mã bên dưới được DI CHUYỂN NGUYÊN VĂN từ main.py cũ (chỉ đổi @app -> @router và guard -> session).
Logic giải bài không thay đổi trong lần tách file này.
"""
import json
import re
import urllib.parse
from typing import Any, Dict, List, Optional

import requests
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

import gemini_models
import session

router = APIRouter()


class BaseSolver:
    def solve_choice(self, question, options):
        raise NotImplementedError
    def solve_true_false(self, question, statements):
        raise NotImplementedError
    def solve_text(self, question):
        raise NotImplementedError

class JevClassifierSolver(BaseSolver):
    BASE_URL = "https://classifier.dev"

    def _query(self, labels, text):
        safe_labels = ",".join(labels)
        safe_text = urllib.parse.quote(text[:800])
        url = f"{self.BASE_URL}/{safe_labels}/{safe_text}"
        try:
            res = requests.get(url, timeout=15)
            if res.status_code == 200:
                return res.text.strip()
        except Exception:
            pass
        return labels[0]

    def solve_choice(self, question, options):
        opt_labels = ["A", "B", "C", "D"][:len(options)]
        if not opt_labels:
            return "A"
        query = f"Câu hỏi: {question}\n" + "\n".join(options)
        pred = self._query(opt_labels, query)
        for label in opt_labels:
            if label.lower() in pred.lower():
                return label
        return opt_labels[0]

    def solve_true_false(self, question, statements):
        results = []
        for stmt in statements:
            query = f"Trong ngữ cảnh câu hỏi: '{question}'. Nhận định sau đây là đúng hay sai: '{stmt}'"
            pred = self._query(["Dung", "Sai"], query)
            if "dung" in pred.lower():
                results.append("Đ")
            else:
                results.append("S")
        return results

    def solve_text(self, question):
        return "1"

class GeminiSolver(BaseSolver):
    def __init__(self, api_key: str, model: str = gemini_models.DEFAULT_MODEL):
        self.api_key = api_key
        self.model = model
        self.genai_client = None
        self.types = None
        try:
            from google import genai
            from google.genai import types
            self.genai_client = genai.Client(api_key=api_key)
            self.types = types
        except Exception:
            self.genai_client = None

    def _call(self, prompt: str) -> str:
        if self.genai_client and self.types:
            try:
                config = self.types.GenerateContentConfig(temperature=0.1, max_output_tokens=256)
                response = self.genai_client.models.generate_content(
                    model=self.model, contents=prompt, config=config
                )
                if response and response.text:
                    return response.text.strip()
            except Exception:
                fallback_chain = gemini_models.FALLBACKS
                for next_model in fallback_chain:
                    if next_model != self.model:
                        try:
                            response = self.genai_client.models.generate_content(
                                model=next_model, contents=prompt,
                                config=self.types.GenerateContentConfig(temperature=0.1, max_output_tokens=256)
                            )
                            if response and response.text:
                                return response.text.strip()
                        except Exception:
                            pass

        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent?key={self.api_key}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.1, "maxOutputTokens": 256}
        }
        try:
            res = requests.post(endpoint, headers={"Content-Type": "application/json"}, json=payload, timeout=25)
            if res.status_code == 200:
                data = res.json()
                candidates = data.get("candidates", [])
                if candidates:
                    parts = candidates[0].get("content", {}).get("parts", [])
                    if parts:
                        return parts[0].get("text", "").strip()
        except Exception:
            pass
        return ""

    def solve_choice(self, question, options):
        prompt = (
            f"Bạn là chuyên gia giải bài tập. Hãy trả lời câu hỏi trắc nghiệm sau.\n"
            f"Câu hỏi: {question}\n"
            f"Các lựa chọn:\n" + "\n".join(options) + "\n\n"
            f"Chỉ trả lời DUY NHẤT một chữ cái phương án đúng nhất. Không giải thích thêm."
        )
        raw = self._call(prompt)
        max_letter = chr(65 + len(options) - 1) if options else "D"
        match = re.search(rf"\b([A-{max_letter}])\b", raw.upper())
        if match:
            return match.group(1)
        return "A"

    def solve_true_false(self, question, statements):
        prompt = (
            f"Đánh giá tính Đúng hoặc Sai của từng ý sau dựa trên câu hỏi:\n"
            f"Đề bài: {question}\n"
            f"Các ý cần xét:\n" + "\n".join([f"{i+1}. {st}" for i, st in enumerate(statements)]) + "\n\n"
            f"Trả về kết quả dưới dạng danh sách chữ cái Đ hoặc S cách nhau bởi dấu phẩy.\n"
            f"Ví dụ: Đ, S, Đ, S. Không viết gì thêm."
        )
        raw = self._call(prompt)
        tokens = [t.strip().upper() for t in raw.replace(".", ",").split(",") if t.strip()]
        res = []
        for t in tokens:
            if "Đ" in t or "D" in t or "TRUE" in t:
                res.append("Đ")
            elif "S" in t or "FALSE" in t:
                res.append("S")
        while len(res) < len(statements):
            res.append("Đ")
        return res[:len(statements)]

    def solve_text(self, question):
        prompt = (
            f"Hãy giải bài tập và đưa ra đáp số cuối cùng cho câu hỏi sau:\n"
            f"Câu hỏi: {question}\n"
            f"Chỉ trả về DUY NHẤT giá trị đáp số (số hoặc từ khóa ngắn gọn). Không giải thích."
        )
        raw = self._call(prompt)
        lines = [l.strip() for l in raw.split("\n") if l.strip()]
        return lines[-1] if lines else "0"


class SolveReq(BaseModel):
    solver_type: str = "gemini"
    api_key: str = ""
    model: str = gemini_models.DEFAULT_MODEL
    question: Dict[str, Any]


@router.post("/api/solve")
def api_solve(req: SolveReq, authorization: Optional[str] = Header(None)):
    session.require_token(authorization)
    if req.solver_type == "jev":
        solver: BaseSolver = JevClassifierSolver()
    else:
        solver = GeminiSolver(req.api_key, gemini_models.normalize(req.model))

    q = req.question
    q_type = q["type"]
    step_id = q["stepId"]
    content = q["content"]

    if q_type == "choice":
        if not q.get("options"):
            raise HTTPException(422, detail=f"Câu {step_id} thiếu đáp án")
        opts_text = [f"{chr(65+i)}. {opt['text']}" for i, opt in enumerate(q["options"])]
        ans_letter = solver.solve_choice(content, opts_text)
        letter_idx = ord(ans_letter.upper()) - 65
        if not (0 <= letter_idx < len(q["options"])):
            letter_idx = 0
        chosen_opt_id = q["options"][letter_idx]["idOption"]
        s3_answer = {"stepId": step_id, "optionId": [chosen_opt_id], "optionText": []}
        display = f"{ans_letter}. {q['options'][letter_idx]['text']}"

    elif q_type == "true_false":
        stmts = [opt["text"] for opt in q["options"]]
        tf_list = solver.solve_true_false(content, stmts)
        opt_texts = ["true" if v == "Đ" else "false" for v in tf_list]
        s3_answer = {"stepId": step_id, "optionId": [], "optionText": opt_texts}
        display = ", ".join(tf_list)

    else:
        text_ans = solver.solve_text(content)
        s3_answer = {"stepId": step_id, "optionId": [], "optionText": [text_ans]}
        display = text_ans

    return {"display": display, "s3_answer": s3_answer, "solver": req.solver_type}
