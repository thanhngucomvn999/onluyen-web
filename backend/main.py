from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Dict, Any, Optional
import requests, base64, json, re, time

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], 
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DEFAULT_USER_AGENT = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Mobile Safari/537.36"

# --- HÀM XỬ LÝ HTML GỐC ---
def clean_html(raw_html: str) -> str:
    if not raw_html:
        return ""
    # Với môi trường Web, ta không lưu file tạm mà chỉ thay thế bằng text
    raw_html = re.sub(r'<img[^>]+src=["\']([^"\']+)["\'][^>]*>', ' [Hình ảnh] ', raw_html, flags=re.IGNORECASE)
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

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            "accept": "application/json, text/plain, */*",
            "origin": "https://app.onluyen.vn",
            "referer": "https://app.onluyen.vn/",
            "user-agent": DEFAULT_USER_AGENT
        })

    def login(self, username, password):
        payload = {"userName": username, "password": password, "codeApp": "SCHOOL"}
        try:
            res = self.session.post(self.LOGIN_URL, json=payload, timeout=15)
            if res.status_code == 200:
                data = res.json()
                token = data.get("access_token", "")
                if not token:
                    return False, "Sai tài khoản hoặc mật khẩu (Không có token)"

                user_id = ""
                display_name = ""
                if "." in token:
                    try:
                        payload_part = token.split(".")[1]
                        padded = payload_part + "=" * (-len(payload_part) % 4)
                        decoded = json.loads(base64.urlsafe_b64decode(padded.encode()).decode())
                        user_id = decoded.get("sub", "")
                        display_name = decoded.get("name", "") or decoded.get("displayName", "")
                    except Exception:
                        pass

                self.session.headers.update({
                    "authorization": f"Bearer {token}",
                    "schoolyear": "2026",
                    "schoolid": "648",
                    "userid": user_id
                })
                return True, {"token": token, "display_name": display_name}
            else:
                return False, f"Lỗi máy chủ Onluyen: HTTP {res.status_code}"
        except Exception as e:
            return False, f"Lỗi kết nối đến Onluyen: {str(e)}"

    def get_assignments(self):
        url = f"{self.BASE_API}/school-online/assignment/assign-student-suggest?pageIndex=1&pageSize=50"
        res = self.session.get(url, timeout=15)
        if res.status_code == 200:
            items = res.json().get("data", [])
            return [{
                "assignId": item.get("assignId"),
                "name": item.get("name"),
                "className": item.get("className", ""),
                "statusText": "Đang làm" if item.get("status") == 1 else "Chưa làm"
            } for item in items if item.get("status") in (0, 1)]
        return []

    def get_test_data(self, assign_id):
        url_start = f"{self.BASE_API}/school-online/assignment/start/{assign_id}"
        self.session.post(url_start, json={}, timeout=15)
        res = self.session.get(f"{self.BASE_API}/school-online/assignment/doing/{assign_id}", timeout=20)
        if res.status_code == 200:
            return res.json().get("data")
        res_detail = self.session.get(f"{self.BASE_API}/school-online/assignment/detail/{assign_id}", timeout=20)
        if res_detail.status_code == 200:
            return res_detail.json().get("data")
        return None

    # --- HÀM UPLOAD S3 GỐC ---
    def upload_to_s3(self, put_url, s3_answers):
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

    def submit(self, assign_id):
        url = f"{self.BASE_API}/school-online/assignment/submit/{assign_id}"
        res = self.session.post(url, json={}, timeout=20)
        if res.status_code == 200:
            return res.json()
        return {"success": False, "message": f"HTTP {res.status_code}: {res.text}"}

# --- HÀM PARSE CÂU HỎI GỐC ---
def parse_raw_questions(raw_list: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    questions = []
    for idx, item in enumerate(raw_list):
        std = item.get("dataStandard", {})
        if not std: std = item
        
        # Xử lý cả trường hợp vi và en (Web fallback)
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

class LoginReq(BaseModel):
    username: str
    password: str

class GetQuestionsReq(BaseModel):
    token: str
    assign_id: str

class SolveReq(BaseModel):
    api_key: str
    model: str
    question: Dict[str, Any] # Chỉ giải 1 câu để log realtime

class SubmitReq(BaseModel):
    token: str
    assign_id: str
    put_url: str
    start_time: int
    s3_answers: List[Dict[str, Any]]
    submit_mode: str
    wait_minutes: int

# --- AI SOLVER GỐC ---
class GeminiSolver:
    def __init__(self, api_key, model="gemini-3.8-flash"):
        self.api_key = api_key
        self.model = model

    def _call(self, prompt: str) -> str:
        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent?key={self.api_key}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.1, "maxOutputTokens": 256}
        }
        try:
            res = requests.post(endpoint, json=payload, timeout=25)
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

    def solve_choice(self, question: str, options: List[str]) -> str:
        prompt = (
            f"Bạn là chuyên gia giải bài tập. Hãy trả lời câu hỏi trắc nghiệm sau.\n"
            f"Câu hỏi: {question}\n"
            f"Các lựa chọn:\n" + "\n".join(options) + "\n\n"
            f"Chỉ trả lời DUY NHẤT một chữ cái phương án đúng nhất (ví dụ: A, B, C hoặc D). Không giải thích thêm."
        )
        raw = self._call(prompt)
        match = re.search(r"\b([A-D])\b", raw.upper())
        if match:
            return match.group(1)
        return "A"

    def solve_true_false(self, question: str, statements: List[str]) -> List[str]:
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

    def solve_text(self, question: str) -> str:
        prompt = (
            f"Hãy giải bài tập và đưa ra đáp số cuối cùng cho câu hỏi sau:\n"
            f"Câu hỏi: {question}\n"
            f"Chỉ trả về DUY NHẤT giá trị đáp số (số hoặc từ khóa ngắn gọn). Không giải thích."
        )
        raw = self._call(prompt)
        lines = [l.strip() for l in raw.split("\n") if l.strip()]
        return lines[-1] if lines else "0"

# --- API ENDPOINTS ---
@app.post("/api/login")
def api_login(req: LoginReq):
    client = OnluyenClient()
    success, result = client.login(req.username, req.password)
    if success: 
        return result
    raise HTTPException(status_code=401, detail=str(result))

@app.get("/api/assignments")
def api_assignments(token: str):
    client = OnluyenClient()
    client.session.headers.update({"authorization": f"Bearer {token}"})
    return client.get_assignments()

@app.post("/api/get_questions")
def api_get_questions(req: GetQuestionsReq):
    client = OnluyenClient()
    client.session.headers.update({"authorization": f"Bearer {req.token}"})
    test_data = client.get_test_data(req.assign_id)
    
    if not test_data: 
        raise HTTPException(status_code=400, detail="Không tải được đề")
    
    questions_raw = test_data.get("data", [])
    put_url = test_data.get("preSignedUrlAnswer", "")
    start_time = test_data.get("startTime", int(time.time()))
    
    # Sử dụng hàm parse gốc
    parsed_questions = parse_raw_questions(questions_raw)
        
    return {"questions": parsed_questions, "put_url": put_url, "start_time": start_time}

@app.post("/api/solve")
def api_solve(req: SolveReq):
    solver = GeminiSolver(req.api_key, req.model)
    q = req.question
    
    q_type = q["type"]
    step_id = q["stepId"]
    content = q["content"]
    
    if q_type == "choice":
        opts_text = [f"{chr(65+i)}. {opt['text']}" for i, opt in enumerate(q["options"])]
        ans_letter = solver.solve_choice(content, opts_text)
        letter_idx = ord(ans_letter.upper()) - 65
        if 0 <= letter_idx < len(q["options"]):
            chosen_opt_id = q["options"][letter_idx]["idOption"]
        else:
            chosen_opt_id = q["options"][0]["idOption"]

        s3_answer = {
            "stepId": step_id,
            "optionId": [chosen_opt_id],
            "optionText": []
        }
        display = f"{ans_letter}. {q['options'][letter_idx]['text'] if 0 <= letter_idx < len(q['options']) else q['options'][0]['text']}"

    elif q_type == "true_false":
        stmts = [opt["text"] for opt in q["options"]]
        tf_list = solver.solve_true_false(content, stmts)
        opt_texts = ["true" if v == "Đ" else "false" for v in tf_list]
        s3_answer = {
            "stepId": step_id,
            "optionId": [],
            "optionText": opt_texts
        }
        display = ", ".join(tf_list)

    else:
        text_ans = solver.solve_text(content)
        s3_answer = {
            "stepId": step_id,
            "optionId": [],
            "optionText": [text_ans]
        }
        display = text_ans
        
    return {"display": display, "s3_answer": s3_answer}

@app.post("/api/submit")
def api_submit(req: SubmitReq):
    client = OnluyenClient()
    client.session.headers.update({"authorization": f"Bearer {req.token}"})
    
    # Upload S3 gốc
    saved, msg = client.upload_to_s3(req.put_url, req.s3_answers)
    if not saved:
        raise HTTPException(status_code=500, detail=f"Lỗi upload S3: {msg}")

    if req.submit_mode == "3": 
        return {"message": "Đã lưu đáp án thành công, KHÔNG nộp bài."}
        
    if req.submit_mode == "2":
        elapsed = int(time.time()) - req.start_time
        time.sleep(max(0, (req.wait_minutes * 60) - elapsed))

    res = client.submit(req.assign_id)
    if not res.get("success", True):
        raise HTTPException(status_code=500, detail=f"Lỗi nộp bài từ Onluyen: {res.get('message')}")
        
    return {"message": "Nộp bài thành công!"}
