from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Dict, Any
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

def clean_text_for_ai(html: str) -> str:
    if not html: return ""
    html = re.sub(r'<img[^>]*>', ' [Hình ảnh] ', html, flags=re.IGNORECASE)
    html = re.sub(r'<br\s*/?>', '\n', html, flags=re.IGNORECASE)
    html = re.sub(r'</p>', '\n', html, flags=re.IGNORECASE)
    text = re.sub(r'<[^>]+>', ' ', html)
    text = text.replace('&nbsp;', ' ').replace('&lt;', '<').replace('&gt;', '>').replace('&amp;', '&').replace('&quot;', '"').replace('&#39;', "'")
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n\s*\n', '\n', text)
    return text.strip()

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
        self.session.post(f"{self.BASE_API}/school-online/assignment/start/{assign_id}", json={}, timeout=15)
        res = self.session.get(f"{self.BASE_API}/school-online/assignment/doing/{assign_id}", timeout=20)
        return res.json().get("data") if res.status_code == 200 else None

class LoginReq(BaseModel):
    username: str
    password: str

class GetQuestionsReq(BaseModel):
    token: str
    assign_id: str

class SolveReq(BaseModel):
    token: str
    api_key: str
    model: str
    questions: List[Dict[str, Any]]
    delay_per_question: float

class SubmitReq(BaseModel):
    token: str
    assign_id: str
    put_url: str
    start_time: int
    s3_answers: List[Dict[str, Any]]
    submit_mode: str
    wait_minutes: int

class GeminiSolver:
    def __init__(self, api_key, model="gemini-3.8-flash"):
        self.api_key = api_key
        self.model = model
        
    def call(self, prompt):
        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent?key={self.api_key}"
        payload = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.1, "maxOutputTokens": 256}}
        try:
            res = requests.post(endpoint, json=payload, timeout=25)
            if res.status_code == 200:
                return res.json().get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "").strip()
            else:
                print(f"\n[LỖI GOOGLE API] Mã {res.status_code}: {res.text}\n")
        except Exception as e: 
            print(f"\n[LỖI KẾT NỐI AI] {e}\n")
        return ""

    def solve_choice(self, question, options):
        prompt = f"Câu hỏi: {question}\nCác lựa chọn:\n" + "\n".join(options) + "\nChỉ trả lời DUY NHẤT một chữ cái (A, B, C, D)."
        raw = self.call(prompt).upper()
        match = re.search(r"\b([A-D])\b", raw)
        return match.group(1) if match else "A" # Fallback A nếu AI lỗi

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
    
    parsed_questions = []
    for idx, item in enumerate(questions_raw):
        std = item.get("dataStandard", {})
        if not std: std = item
        
        step_id = std.get("stepId") or item.get("stepId") or idx
        ta = std.get("typeAnswer") or item.get("typeAnswer") or 0
        
        content = std.get("content") or ""
        if not content:
            lang_dict = std.get("languagesData", {})
            vi = lang_dict.get("vi") or lang_dict.get("en") or (list(lang_dict.values())[0] if lang_dict else {})
            content = vi.get("content", "")
        
        options = []
        raw_opts = std.get("options", [])
        if not raw_opts:
            lang_dict = std.get("languagesData", {})
            vi = lang_dict.get("vi") or lang_dict.get("en") or {}
            raw_opts = vi.get("options", [])

        for i, opt in enumerate(raw_opts):
            options.append({
                "idOption": opt.get("idOption", i),
                "content": opt.get("content") or opt.get("text") or "",
                "userSelected": opt.get("userSelected", False)
            })

        parsed_questions.append({
            "stepId": step_id,
            "typeAnswer": ta,
            "content": content,
            "options": options
        })
        
    return {"questions": parsed_questions, "put_url": put_url, "start_time": start_time}

@app.post("/api/solve")
def api_solve(req: SolveReq):
    solver = GeminiSolver(req.api_key, req.model)
    results = {}
    
    for q in req.questions:
        step_id = q["stepId"]
        ta = q["typeAnswer"]
        clean_content = clean_text_for_ai(q["content"])
        
        if ta in (3, 5):
            prompt = f"Giải bài tập sau và chỉ trả về đáp số cuối cùng:\n{clean_content}"
            ans_text = solver.call(prompt).split('\n')[-1].strip()
            if not ans_text: ans_text = "0"
            results[step_id] = {"value": ans_text, "display": ans_text}
            
        elif ta == 1:
            stmts = [clean_text_for_ai(o["content"]) for o in q["options"]]
            results[step_id] = {"value": ["true"]*len(stmts), "display": "Đ, Đ, Đ, Đ"}
            
        else:
            opts = [f"{chr(65+i)}. {clean_text_for_ai(o['content'])}" for i, o in enumerate(q["options"])]
            ans_letter = solver.solve_choice(clean_content, opts)
            letter_idx = ord(ans_letter) - 65
            
            if 0 <= letter_idx < len(q["options"]):
                chosen_opt = q["options"][letter_idx]
                chosen_opt_id = chosen_opt["idOption"]
                chosen_opt_text = clean_text_for_ai(chosen_opt["content"])
                display_str = f"{ans_letter}. {chosen_opt_text}"
            else:
                chosen_opt_id = q["options"][0]["idOption"]
                display_str = f"A. {clean_text_for_ai(q['options'][0]['content'])}"
                
            results[step_id] = {"value": [chosen_opt_id], "display": display_str}
            
        time.sleep(req.delay_per_question)
        
    return {"answers": results}

@app.post("/api/submit")
def api_submit(req: SubmitReq):
    client = OnluyenClient()
    client.session.headers.update({"authorization": f"Bearer {req.token}"})
    
    # FIX LỖI S3: Sử dụng chính xác hệ thống gửi dữ liệu gốc (thêm Referer, bắt lỗi)
    headers = {
        "Content-Type": "application/json",
        "Origin": "https://app.onluyen.vn",
        "Referer": "https://app.onluyen.vn/"
    }
    
    try:
        res_s3 = requests.put(req.put_url, data=json.dumps(req.s3_answers, ensure_ascii=False), headers=headers, timeout=20)
        if res_s3.status_code != 200:
            print(f"\n[S3 UPLOAD FAILED] Mã lỗi: {res_s3.status_code} - Phản hồi: {res_s3.text}\n")
            raise HTTPException(status_code=500, detail=f"Lỗi upload lên S3: {res_s3.text}")
    except Exception as e:
        print(f"\n[S3 EXCEPTION] {str(e)}\n")
        raise HTTPException(status_code=500, detail=f"Lỗi kết nối S3: {str(e)}")

    if req.submit_mode == "3": 
        return {"message": "Đã lưu đáp án thành công, KHÔNG nộp bài."}
        
    if req.submit_mode == "2":
        elapsed = int(time.time()) - req.start_time
        time.sleep(max(0, (req.wait_minutes * 60) - elapsed))

    res = client.submit(req.assign_id)
    if not res.get("success", True):
        raise HTTPException(status_code=500, detail=f"Lỗi nộp bài từ Onluyen: {res.get('message')}")
        
    return {"message": "Nộp bài thành công!"}
