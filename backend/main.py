from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Dict, Any, Optional
import requests, base64, json, re, time, urllib.parse, asyncio

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

DEFAULT_USER_AGENT = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Mobile Safari/537.36"

def _process_img_tag(match: re.Match) -> str:
    src = match.group(1).strip()
    return f" ![Hình ảnh]({src}) "

def clean_html(raw_html: str) -> str:
    if not raw_html:
        return ""
    raw_html = re.sub(r'<img[^>]+src=["\']([^"\']+)["\'][^>]*>', _process_img_tag, raw_html)
    raw_html = re.sub(r'<br\s*/?>', '\n', raw_html, flags=re.IGNORECASE)
    raw_html = re.sub(r'</p>', '\n', raw_html, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", raw_html)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&lt;", "<", text)
    text = re.sub(r"&gt;", ">", text)
    text = re.sub(r"&amp;", "&", text)
    text = re.sub(r"&quot;", '"', text)
    text = re.sub(r"&#39;|&apos;", "'", text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    lines = [line for line in lines if line]
    return "\n".join(lines)

class OnluyenClient:
    LOGIN_URL = "https://oauth.onluyen.vn/api/account/login"
    BASE_API = "https://api-elb.onluyen.vn/api"

    def __init__(self, username: str = "", password: str = ""):
        self.username = username
        self.password = password
        self.token = ""
        self.user_id = ""
        self.display_name = ""
        self.school_id = "648"
        self.school_year = "2026"
        self.code_app = "SCHOOL"
        self.session = requests.Session()
        self.session.headers.update({
            "accept": "application/json, text/plain, */*",
            "origin": "https://app.onluyen.vn",
            "referer": "https://app.onluyen.vn/",
            "user-agent": DEFAULT_USER_AGENT
        })

    def login(self, username: Optional[str] = None, password: Optional[str] = None):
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
                self.username = u
                self.password = p
                if not self.token:
                    return False, "Không có token trong response"

                if "." in self.token:
                    try:
                        payload_part = self.token.split(".")[1]
                        padded = payload_part + "=" * (-len(payload_part) % 4)
                        decoded = json.loads(base64.urlsafe_b64decode(padded.encode()).decode())
                        self.user_id = decoded.get("sub", "")
                        self.display_name = decoded.get("name", "") or decoded.get("displayName", "")
                    except Exception:
                        pass

                self.session.headers.update({
                    "authorization": f"Bearer {self.token}",
                    "schoolyear": self.school_year,
                    "schoolid": self.school_id,
                    "userid": self.user_id
                })
                return True, {"token": self.token, "display_name": self.display_name}
            return False, f"HTTP {res.status_code}: {res.text[:200]}"
        except Exception as e:
            return False, str(e)

    def get_assignments(self, filter_status: str = "todo", page_size: int = 50) -> List[Dict[str, Any]]:
        url = f"{self.BASE_API}/school-online/assignment/assign-student-suggest?pageIndex=1&pageSize={page_size}"
        res = self.session.get(url, timeout=15)
        if res.status_code != 200:
            return []
        items = res.json().get("data", [])
        result = []
        for item in items:
            st = item.get("status", 0)
            if filter_status == "todo" and st not in (0, 1):
                continue
            if filter_status == "done" and st not in (2, 3):
                continue
            status_desc = "Đã nộp" if st in (2, 3) else "Đang làm" if st == 1 else "Chưa làm"
            result.append({
                "assignId": item.get("assignId"),
                "name": item.get("name"),
                "className": item.get("className", ""),
                "status": st,
                "statusText": status_desc,
                "totalScore": item.get("totalScore"),
                "score": item.get("score"),
            })
        return result

    def get_test_data(self, assign_id: str) -> Optional[Dict[str, Any]]:
        url_start = f"{self.BASE_API}/school-online/assignment/start/{assign_id}"
        self.session.post(url_start, json={}, timeout=15)

        res = self.session.get(f"{self.BASE_API}/school-online/assignment/doing/{assign_id}", timeout=20)
        if res.status_code == 200:
            return res.json().get("data")

        res_detail = self.session.get(f"{self.BASE_API}/school-online/assignment/detail/{assign_id}", timeout=20)
        if res_detail.status_code == 200:
            return res_detail.json().get("data")
        return None

    def upload_to_s3(self, put_url: str, s3_answers: List[Dict[str, Any]]):
        headers = {
            "Content-Type": "application/json",
            "Origin": "https://app.onluyen.vn",
            "Referer": "https://app.onluyen.vn/"
        }
        try:
            res = requests.put(put_url, data=json.dumps(s3_answers, ensure_ascii=False), headers=headers, timeout=20)
            return res.status_code == 200, res.text
        except Exception as e:
            return False, str(e)

    def submit(self, assign_id: str) -> Dict[str, Any]:
        url = f"{self.BASE_API}/school-online/assignment/submit/{assign_id}"
        res = self.session.post(url, json={}, timeout=20)
        if res.status_code == 200:
            return res.json()
        return {"success": False, "message": f"HTTP {res.status_code}: {res.text}"}

def parse_raw_questions(raw_list: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    questions = []
    for idx, item in enumerate(raw_list):
        std = item.get("dataStandard", {})
        if not std:
            std = item
        vi = std.get("languagesData", {}).get("vi", {})
        if not vi:
            lang_dict = std.get("languagesData", {})
            vi = lang_dict.get("en") or (list(lang_dict.values())[0] if lang_dict else {})

        step_id = std.get("stepId") or item.get("stepId") or idx
        ta = std.get("typeAnswer") or item.get("typeAnswer") or 0
        q_text = clean_html(vi.get("content", ""))

        if ta == 1:
            q_type = "true_false"
        elif ta in (3, 5):
            q_type = "text"
        else:
            q_type = "choice"

        options = []
        raw_opts = std.get("options", []) or vi.get("options", [])
        for opt in raw_opts:
            options.append({
                "idOption": opt.get("idOption", 0),
                "text": clean_html(opt.get("content", ""))
            })

        questions.append({
            "index": idx + 1,
            "stepId": step_id,
            "type": q_type,
            "typeAnswer": ta,
            "content": q_text,
            "options": options
        })
    return questions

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
    def __init__(self, api_key: str, model: str = "gemini-3.8-flash"):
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
                fallback_chain = ["gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.0-flash"]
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

class LoginReq(BaseModel):
    username: str
    password: str

class GetQuestionsReq(BaseModel):
    token: str
    assign_id: str

class SolveReq(BaseModel):
    solver_type: str = "gemini"
    api_key: str = ""
    model: str = "gemini-3.8-flash"
    question: Dict[str, Any]

class SubmitReq(BaseModel):
    token: str
    assign_id: str
    put_url: str
    start_time: int
    s3_answers: List[Dict[str, Any]]
    submit_mode: str
    wait_minutes: int

@app.post("/api/login")
def api_login(req: LoginReq):
    client = OnluyenClient()
    success, result = client.login(req.username, req.password)
    if success:
        return result
    raise HTTPException(status_code=401, detail=str(result))

@app.get("/api/assignments")
def api_assignments(token: str, status: str = "todo"):
    client = OnluyenClient()
    client.session.headers.update({"authorization": f"Bearer {token}"})
    return client.get_assignments(filter_status=status)

@app.post("/api/get_questions")
def api_get_questions(req: GetQuestionsReq):
    client = OnluyenClient()
    client.session.headers.update({"authorization": f"Bearer {req.token}"})
    test_data = client.get_test_data(req.assign_id)
    if not test_data:
        raise HTTPException(status_code=400, detail="Không tải được đề")
    return {
        "questions": parse_raw_questions(test_data.get("data", [])),
        "put_url": test_data.get("preSignedUrlAnswer", ""),
        "start_time": test_data.get("startTime", int(time.time()))
    }

@app.post("/api/solve")
def api_solve(req: SolveReq):
    try:
        if req.solver_type == "jev":
            solver: BaseSolver = JevClassifierSolver()
        else:
            solver = GeminiSolver(req.api_key, req.model)

        q = req.question
        q_type = q["type"]
        step_id = q["stepId"]
        content = q["content"]

        if q_type == "choice":
            if not q.get("options"):
                raise ValueError(f"Câu {step_id} thiếu đáp án")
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
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/submit")
async def api_submit(req: SubmitReq):
    client = OnluyenClient()
    client.session.headers.update({"authorization": f"Bearer {req.token}"})

    saved, msg = client.upload_to_s3(req.put_url, req.s3_answers)
    if not saved:
        raise HTTPException(status_code=500, detail=f"Lỗi upload S3: {msg}")

    if req.submit_mode == "3":
        return {"message": "Đã lưu đáp án thành công, KHÔNG nộp bài.", "score": None}

    if req.submit_mode == "2":
        elapsed = int(time.time()) - req.start_time
        wait_secs = max(0, (req.wait_minutes * 60) - elapsed)
        if wait_secs > 0:
            await asyncio.sleep(wait_secs)

    res = await asyncio.to_thread(client.submit, req.assign_id)
    if not res.get("success", True):
        raise HTTPException(status_code=500, detail=f"Lỗi nộp bài từ Onluyen: {res.get('message')}")

    result_info = res.get("result", {}) or {}
    score = result_info.get("totalScore") or result_info.get("score")
    message = "Nộp bài thành công!"
    if score is not None:
        message += f" Điểm: {score}/10"
    return {"message": message, "score": score}
