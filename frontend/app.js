const BACKEND_URL = "https://onluyen-web.onrender.com"; 
let authToken = "";
let currentAssignId = "";
let currentQuestions = [];
let currentPutUrl = "";
let currentStartTime = 0;

// Lưu tài khoản khi tải trang
window.addEventListener('DOMContentLoaded', () => {
    const savedUser = localStorage.getItem('onluyen_user');
    const savedPass = localStorage.getItem('onluyen_pass');
    if (savedUser && savedPass) {
        document.getElementById('username').value = savedUser;
        document.getElementById('password').value = savedPass;
    }
});

function showView(viewId) {
    document.querySelectorAll('.view-container').forEach(v => v.classList.remove('active'));
    document.getElementById(viewId).classList.add('active');
}

function switchMobileTab(tabName) {
    if(window.innerWidth > 768) return; 
    document.querySelectorAll('.mobile-tabs button').forEach(b => b.classList.remove('active'));
    document.querySelectorAll('.left-panel, .right-panel').forEach(p => p.classList.remove('active'));
    document.getElementById(`tab-${tabName}`).classList.add('active');
    document.getElementById(`panel-${tabName}`).classList.add('active');
}

function logAI(msg, isError = false) {
    const logs = document.getElementById('ai-logs');
    const div = document.createElement('div');
    div.innerHTML = `> ${msg}`;
    if(isError) div.style.color = '#ef4444';
    logs.appendChild(div);
    logs.scrollTop = logs.scrollHeight;
}

async function handleLogin() {
    const btn = document.getElementById('btn-login');
    const err = document.getElementById('login-error');
    btn.innerText = "Đang xử lý..."; btn.disabled = true; 
    err.classList.add('hidden'); err.innerText = "";
    
    const u = document.getElementById('username').value;
    const p = document.getElementById('password').value;
    
    try {
        const res = await fetch(`${BACKEND_URL}/api/login`, {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ username: u, password: p })
        });
        const data = await res.json();
        
        if (res.ok && data.token) {
            authToken = data.token;
            // LƯU TÀI KHOẢN VÀO THIẾT BỊ
            localStorage.setItem('onluyen_user', u);
            localStorage.setItem('onluyen_pass', p);
            
            document.getElementById('display-user').innerText = data.display_name || "Học sinh";
            showView('view-dashboard');
            loadAssignments();
        } else {
            err.innerText = data.detail || "Đăng nhập thất bại!";
            err.classList.remove('hidden');
        }
    } catch (e) {
        err.innerText = "Lỗi kết nối Server!"; 
        err.classList.remove('hidden');
    } finally {
        btn.innerText = "Đăng nhập"; btn.disabled = false;
    }
}

async function loadAssignments() {
    try {
        const res = await fetch(`${BACKEND_URL}/api/assignments?token=${authToken}`);
        const assignments = await res.json();
        const grid = document.getElementById('assignment-grid');
        grid.innerHTML = "";
        
        if(assignments.length === 0) {
            grid.innerHTML = "<p>Không có bài tập nào chưa làm.</p>";
            return;
        }

        assignments.forEach(a => {
            const card = document.createElement('div');
            card.className = 'assignment-card';
            card.innerHTML = `
                <h4>${a.name}</h4>
                <p>Lớp: ${a.className}</p>
                <div class="badge">${a.statusText}</div>
            `;
            card.onclick = () => openWorkspace(a);
            grid.appendChild(card);
        });
    } catch (e) { alert("Lỗi tải danh sách bài!"); }
}

function logout() { 
    authToken = ""; 
    showView('view-login'); 
}
function backToDashboard() { showView('view-dashboard'); }

async function openWorkspace(assignment) {
    currentAssignId = assignment.assignId;
    document.getElementById('workspace-title').innerText = assignment.name;
    document.getElementById('ai-logs').innerHTML = '<div class="text-muted">> Hệ thống sẵn sàng...</div>';
    document.getElementById('questions-list').innerHTML = '<div style="text-align:center; padding: 50px;">Đang tải câu hỏi...</div>';
    
    if(window.innerWidth <= 768) switchMobileTab('questions');

    showView('view-workspace');

    try {
        const res = await fetch(`${BACKEND_URL}/api/get_questions`, {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ token: authToken, assign_id: currentAssignId })
        });
        const data = await res.json();
        if(res.ok) {
            currentQuestions = data.questions;
            currentPutUrl = data.put_url;
            currentStartTime = data.start_time;
            renderQuestions();
        } else {
            document.getElementById('questions-list').innerHTML = `<div style="color:red; text-align:center;">Lỗi: ${data.detail}</div>`;
        }
    } catch (e) {
        document.getElementById('questions-list').innerHTML = `<div style="color:red; text-align:center;">Lỗi kết nối!</div>`;
    }
}

function renderQuestions() {
    const list = document.getElementById('questions-list');
    list.innerHTML = "";
    
    currentQuestions.forEach((q, index) => {
        const div = document.createElement('div');
        div.className = 'question-item';
        div.id = `q-${q.stepId}`;
        
        let typeName = q.typeAnswer === 1 ? "Đúng/Sai" : (q.typeAnswer === 3 || q.typeAnswer === 5) ? "Tự luận" : "Trắc nghiệm";
        
        let optionsHtml = "";
        if (q.typeAnswer === 1) {
            optionsHtml = q.options.map((opt, i) => `
                <div class="tf-row" style="display:flex; flex-direction:column; gap:10px; margin-bottom:15px; padding:12px; border:1px solid var(--border); border-radius:8px;">
                    <div style="font-size:14px; line-height:1.5;"><b>Ý ${i+1}:</b> ${opt.content}</div>
                    <select name="q_${q.stepId}_${i}" class="answer-select" style="width: 100%; padding: 10px;">
                        <option value="false">Sai</option>
                        <option value="true">Đúng</option>
                    </select>
                </div>
            `).join('');
        } else if (q.typeAnswer === 3 || q.typeAnswer === 5) {
            optionsHtml = `<input type="text" class="manual-text" placeholder="Nhập đáp án..." id="text_${q.stepId}" style="width:100%; padding:12px; border-radius:8px; border:1px solid var(--border); background:var(--bg-input); color:white;">`;
        } else {
            optionsHtml = `
                <select name="q_${q.stepId}" class="answer-select" style="width:100%; padding:12px; border-radius:8px; border:1px solid var(--border); background:var(--bg-input); color:white; font-size:14px;">
                    <option value="" disabled ${q.options.some(o => o.userSelected) ? '' : 'selected'}>-- Chọn đáp án --</option>
                    ${q.options.map((opt, i) => `<option value="${opt.idOption}" ${opt.userSelected ? 'selected' : ''}>${String.fromCharCode(65+i)}. ${opt.content}</option>`).join('')}
                </select>
            `;
        }

        div.innerHTML = `
            <div class="q-header">
                <span class="q-index">Câu ${index + 1}</span>
                <span class="q-type">${typeName}</span>
            </div>
            <div class="q-content" id="content_${q.stepId}"></div>
            <div class="options-container">${optionsHtml}</div>
        `;
        list.appendChild(div);

        const contentDiv = document.getElementById(`content_${q.stepId}`);
        if (q.content && q.content.trim() !== "") {
            contentDiv.innerHTML = q.content;
        } else {
            contentDiv.innerHTML = "<i style='color:gray;'>(Không có nội dung câu hỏi)</i>";
        }
    });

    if (window.renderMathInElement) {
        renderMathInElement(list, {
            delimiters: [
                {left: '$$', right: '$$', display: true},
                {left: '$', right: '$', display: false},
                {left: '\\(', right: '\\)', display: false},
                {left: '\\[', right: '\\]', display: true}
            ],
            throwOnError: false
        });
    }
}

async function runAI() {
    const apiKey = document.getElementById('apiKey').value;
    if (!apiKey) return alert("Vui lòng nhập API Key!");
    
    const btn = document.getElementById('btn-run-ai');
    btn.disabled = true; btn.innerText = "Đang giải...";
    document.getElementById('ai-logs').innerHTML = "";
    logAI("Bắt đầu quá trình giải bằng AI...");
    
    const delay = 2;
    
    for (let i = 0; i < currentQuestions.length; i++) {
        let q = currentQuestions[i];
        logAI(`Đang giải câu ${i + 1}...`);
        
        try {
            const res = await fetch(`${BACKEND_URL}/api/solve`, {
                method: 'POST', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({
                    token: authToken,
                    api_key: apiKey,
                    model: document.getElementById('model').value,
                    questions: [q], 
                    delay_per_question: delay
                })
            });
            
            if(res.ok) {
                const data = await res.json();
                const ansObj = data.answers[q.stepId];
                
                const logs = document.getElementById('ai-logs');
                if(logs.lastChild && logs.lastChild.innerHTML.includes("Đang giải")) {
                    logs.removeChild(logs.lastChild);
                }
                
                logAI(`Câu ${i + 1}: AI chọn <b>${ansObj.display}</b>`);
                
                const qDiv = document.getElementById(`q-${q.stepId}`);
                if(qDiv) {
                    const ansArr = ansObj.value;
                    if (Array.isArray(ansArr) && ansArr.length > 0 && typeof ansArr[0] === 'number') {
                        const sel = qDiv.querySelector(`select[name="q_${q.stepId}"]`);
                        if (sel) sel.value = ansArr[0];
                    } else if (Array.isArray(ansArr) && (ansArr[0] === "true" || ansArr[0] === "false")) {
                        ansArr.forEach((val, idx) => {
                            const sel = qDiv.querySelector(`select[name="q_${q.stepId}_${idx}"]`);
                            if (sel) sel.value = val;
                        });
                    } else if (Array.isArray(ansArr) && ansArr.length > 0) {
                        const txt = qDiv.querySelector(`#text_${q.stepId}`);
                        if (txt) txt.value = ansArr[0];
                    }
                }
            } else {
                logAI(`Lỗi khi giải câu ${i + 1}`, true);
            }
        } catch (e) {
            logAI(`Lỗi kết nối khi giải câu ${i + 1}`, true);
        }
    }
    
    logAI(`<b>Hoàn thành! Đã điền xong đáp án.</b>`);
    btn.disabled = false; btn.innerText = "⚡ Chạy AI giải bài";
}

async function submitAnswers() {
    const mode = document.getElementById('submitMode').value;
    const waitMins = parseInt(document.getElementById('waitMinutes').value);
    const btn = document.getElementById('btn-submit');
    
    // XÂY DỰNG DỮ LIỆU GỐC (ĐÚNG CHUẨN PYTHON BẢN GỐC)
    let s3Answers = [];
    currentQuestions.forEach(q => {
        const stepId = q.stepId;
        if (q.typeAnswer === 1) {
            const opts = q.options.map((_, i) => {
                const sel = document.querySelector(`select[name="q_${stepId}_${i}"]`);
                return sel ? (sel.value === "true" ? "true" : "false") : "false";
            });
            s3Answers.push({ stepId: stepId, optionId: [], optionText: opts });
        } else if (q.typeAnswer === 3 || q.typeAnswer === 5) {
            const txt = document.getElementById(`text_${stepId}`).value || "1";
            s3Answers.push({ stepId: stepId, optionId: [], optionText: [txt] });
        } else {
            const sel = document.querySelector(`select[name="q_${stepId}"]`);
            if (sel && sel.value !== "") {
                s3Answers.push({ stepId: stepId, optionId: [parseInt(sel.value)], optionText: [] });
            } else {
                s3Answers.push({ stepId: stepId, optionId: [q.options[0].idOption], optionText: [] });
            }
        }
    });

    btn.innerText = "Đang nộp..."; btn.disabled = true;
    logAI("Đang gửi dữ liệu lên hệ thống...");

    try {
        const res = await fetch(`${BACKEND_URL}/api/submit`, {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
                token: authToken,
                assign_id: currentAssignId,
                put_url: currentPutUrl,
                start_time: currentStartTime,
                s3_answers: s3Answers,
                submit_mode: mode,
                wait_minutes: waitMins
            })
        });
        const data = await res.json();
        if(res.ok) {
            logAI("🎉 " + data.message);
            alert(data.message);
            backToDashboard();
        } else {
            logAI("Lỗi nộp bài: " + data.detail, true);
            alert("Lỗi nộp bài: " + data.detail); // Hiển thị lỗi ra cho người dùng thấy
        }
    } catch (e) {
        logAI("Lỗi kết nối khi nộp bài!", true);
        alert("Lỗi kết nối khi nộp bài!");
    } finally {
        btn.innerText = "Nộp bài ngay"; btn.disabled = false;
    }
}

document.getElementById('submitMode').addEventListener('change', (e) => {
    document.getElementById('wait-time-group').style.display = e.target.value === "2" ? "block" : "none";
});
