const BACKEND_URL = "https://onluyen-web.onrender.com"; // Đổi thành http://localhost:8000 nếu chạy local
let authToken = "";
let currentAssignId = "";
let currentQuestions = [];
let currentPutUrl = "";
let currentStartTime = 0;
let currentStatusFilter = "todo";

function saveCfg(key, val) { localStorage.setItem(`onluyen_${key}`, val); }
function loadCfg(key, fallback = "") { return localStorage.getItem(`onluyen_${key}`) ?? fallback; }

window.addEventListener('DOMContentLoaded', () => {
    const u = localStorage.getItem('onluyen_user');
    const p = localStorage.getItem('onluyen_pass');
    if (u) document.getElementById('username').value = u;
    if (p) document.getElementById('password').value = p;

    // Load Config
    document.getElementById('solverType').value   = loadCfg('solver_type', 'gemini');
    document.getElementById('apiKey').value       = loadCfg('gemini_key', '');
    document.getElementById('model').value        = loadCfg('gemini_model', 'gemini-3.8-flash');
    document.getElementById('pacingMode').value   = loadCfg('pacing_mode', '1');
    document.getElementById('totalMinutes').value = loadCfg('total_minutes', '10');
    document.getElementById('secPerQ').value      = loadCfg('sec_per_q', '15');
    document.getElementById('submitMode').value   = loadCfg('submit_mode', '1');
    document.getElementById('waitMinutes').value  = loadCfg('wait_minutes', '10');

    updateSolverUI();
    updatePacingUI();
    updateSubmitUI();

    document.getElementById('solverType').addEventListener('change', updateSolverUI);
    document.getElementById('pacingMode').addEventListener('change', updatePacingUI);
    document.getElementById('submitMode').addEventListener('change', updateSubmitUI);
    document.getElementById('model').addEventListener('change', () => saveCfg('gemini_model', document.getElementById('model').value));

    // KIỂM TRA SESSION
    const savedToken = localStorage.getItem('onluyen_token');
    if (savedToken) {
        authToken = savedToken;
        const savedName = localStorage.getItem('onluyen_display_name') || "Học sinh";
        document.getElementById('display-user').innerText = savedName;
        showView('view-dashboard');
        loadAssignments('todo');
    }
});

function updateSolverUI() {
    const t = document.getElementById('solverType').value;
    document.getElementById('gemini-fields').style.display = (t === 'gemini') ? 'block' : 'none';
    saveCfg('solver_type', t);
}
function updatePacingUI() {
    const m = document.getElementById('pacingMode').value;
    document.getElementById('total-minutes-group').style.display = (m === '2') ? 'block' : 'none';
    document.getElementById('sec-per-q-group').style.display    = (m === '3') ? 'block' : 'none';
    saveCfg('pacing_mode', m);
}
function updateSubmitUI() {
    const m = document.getElementById('submitMode').value;
    document.getElementById('wait-time-group').style.display = (m === '2') ? 'block' : 'none';
    saveCfg('submit_mode', m);
}

function showView(id) {
    document.querySelectorAll('.view-container').forEach(v => v.classList.remove('active'));
    document.getElementById(id).classList.add('active');
}
function switchMobileTab(tabName) {
    if (window.innerWidth > 768) return;
    document.querySelectorAll('.mobile-tabs button').forEach(b => b.classList.remove('active'));
    document.querySelectorAll('.left-panel, .right-panel').forEach(p => p.classList.remove('active'));
    document.getElementById(`tab-${tabName}`).classList.add('active');
    document.getElementById(`panel-${tabName}`).classList.add('active');
}

function logAI(msg, isError = false) {
    const logs = document.getElementById('ai-logs');
    const div = document.createElement('div');
    div.textContent = `> ${msg}`;
    if (isError) div.style.color = '#ef4444';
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
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ username: u, password: p })
        });
        const data = await res.json();
        if (res.ok && data.token) {
            authToken = data.token;
            localStorage.setItem('onluyen_token', data.token);
            localStorage.setItem('onluyen_display_name', data.display_name || "Học sinh");
            localStorage.setItem('onluyen_user', u);
            localStorage.setItem('onluyen_pass', p);

            document.getElementById('display-user').innerText = data.display_name || "Học sinh";
            showView('view-dashboard');
            loadAssignments('todo');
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

async function loadAssignments(status = 'todo') {
    currentStatusFilter = status;
    document.querySelectorAll('.status-tab').forEach(t => t.classList.remove('active'));
    const activeTab = document.getElementById(`tab-status-${status}`);
    if (activeTab) activeTab.classList.add('active');

    const grid = document.getElementById('assignment-grid');
    grid.innerHTML = "<p style='color:#94a3b8; padding: 20px;'>Đang tải...</p>";

    try {
        const res = await fetch(`${BACKEND_URL}/api/assignments?token=${authToken}&status=${status}`);
        
        if (res.status === 401 || res.status === 403) {
            logout();
            return;
        }

        const assignments = await res.json();
        grid.innerHTML = "";

        if (!assignments.length) {
            grid.innerHTML = `<p style='color:#94a3b8; padding: 20px;'>${status === 'todo' ? 'Không có bài tập nào chưa làm.' : 'Chưa có bài tập nào đã nộp.'}</p>`;
            return;
        }

        const fragment = document.createDocumentFragment();
        assignments.forEach(a => {
            const card = document.createElement('div');
            card.className = 'assignment-card';
            const scoreHtml = (status === 'done' && a.score != null)
                ? `<div class="badge badge-score">Điểm: ${a.score}</div>` : '';
            card.innerHTML = `
                <h4>${a.name}</h4>
                <p>Lớp: ${a.className}</p>
                <div class="badge">${a.statusText}</div>
                ${scoreHtml}
            `;
            if (status === 'todo') card.onclick = () => openWorkspace(a);
            fragment.appendChild(card);
        });
        grid.appendChild(fragment);
    } catch (e) {
        grid.innerHTML = "<p style='color:red; padding: 20px;'>Lỗi tải danh sách bài!</p>";
    }
}

function logout() { 
    authToken = ""; 
    localStorage.removeItem('onluyen_token');
    showView('view-login'); 
}

function backToDashboard() { 
    showView('view-dashboard'); 
    loadAssignments(currentStatusFilter); 
}

// TỐI ƯU: Hàm mở Workspace mượt mà, chống lag
async function openWorkspace(assignment) {
    currentAssignId = assignment.assignId;
    document.getElementById('workspace-title').innerText = assignment.name;
    document.getElementById('ai-logs').innerHTML = '<div class="text-muted">> Hệ thống sẵn sàng...</div>';
    
    const qList = document.getElementById('questions-list');
    qList.innerHTML = `
        <div style="text-align:center; padding:50px; color:#6366f1;">
            <div class="spinner" style="border: 4px solid rgba(99, 102, 241, 0.2); border-left-color: #6366f1; border-radius: 50%; width: 40px; height: 40px; animation: spin 1s linear infinite; margin: 0 auto 20px;"></div>
            Đang tải câu hỏi (tối ưu hóa)...
        </div>
        <style>@keyframes spin { 0% { transform: rotate(0deg); } 100% { transform: rotate(360deg); } }</style>
    `;
    
    if (window.innerWidth <= 768) switchMobileTab('questions');
    showView('view-workspace');

    try {
        const res = await fetch(`${BACKEND_URL}/api/get_questions`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token: authToken, assign_id: currentAssignId })
        });
        const data = await res.json();
        if (res.ok) {
            currentQuestions = data.questions;
            currentPutUrl = data.put_url;
            currentStartTime = data.start_time;
            // Delay 1 chút để UI mượt mà trước khi render câu hỏi nặng
            setTimeout(() => renderQuestions(), 50);
        } else {
            qList.innerHTML = `<div style="color:#ef4444; text-align:center; padding:20px;">Lỗi: ${data.detail}</div>`;
        }
    } catch (e) {
        qList.innerHTML = `<div style="color:#ef4444; text-align:center; padding:20px;">Lỗi kết nối Server!</div>`;
    }
}

// TỐI ƯU: Render bằng DocumentFragment (Siêu tốc độ)
function renderQuestions() {
    const list = document.getElementById('questions-list');
    list.innerHTML = "";
    const fragment = document.createDocumentFragment();

    currentQuestions.forEach((q, index) => {
        const div = document.createElement('div');
        div.className = 'question-item';
        div.id = `q-${q.stepId}`;
        div.style.opacity = '0';
        div.style.transition = 'opacity 0.3s ease';
        
        const typeName = q.type === "true_false" ? "Đúng/Sai" : (q.type === "text") ? "Tự luận" : "Trắc nghiệm";

        let optionsHtml = "";
        if (q.type === "true_false") {
            optionsHtml = q.options.map((opt, i) => `
                <div class="tf-row">
                    <div style="font-size:14px; line-height:1.5;"><b>Ý ${i+1}:</b> ${opt.text}</div>
                    <select name="q_${q.stepId}_${i}" class="answer-select">
                        <option value="false">Sai</option>
                        <option value="true">Đúng</option>
                    </select>
                </div>
            `).join('');
        } else if (q.type === "text") {
            optionsHtml = `<input type="text" class="manual-text" placeholder="Nhập đáp án..." id="text_${q.stepId}">`;
        } else {
            optionsHtml = `
                <select name="q_${q.stepId}" class="answer-select">
                    <option value="" disabled selected>-- Chọn đáp án --</option>
                    ${q.options.map((opt, i) => `<option value="${opt.idOption}">${String.fromCharCode(65+i)}. ${opt.text}</option>`).join('')}
                </select>
            `;
        }

        div.innerHTML = `
            <div class="q-header">
                <span class="q-index">Câu ${index + 1}</span>
                <span class="q-type">${typeName}</span>
            </div>
            <div class="q-content">${q.content}</div>
            <div class="options-container">${optionsHtml}</div>
        `;
        fragment.appendChild(div);
    });

    list.appendChild(fragment);

    // Kích hoạt fade-in
    requestAnimationFrame(() => {
        document.querySelectorAll('.question-item').forEach(el => el.style.opacity = '1');
    });

    if (window.renderMathInElement) {
        renderMathInElement(list, {
            delimiters: [
                { left: '$$', right: '$$', display: true },
                { left: '$', right: '$', display: false },
                { left: '\(', right: '\)', display: false },
                { left: '\[', right: '\]', display: true }
            ],
            throwOnError: false
        });
    }
}

async function runAI() {
    const solverType = document.getElementById('solverType').value;
    const apiKey = document.getElementById('apiKey').value;
    const model = document.getElementById('model').value;
    const pacingMode = document.getElementById('pacingMode').value;
    const totalMinutes = parseFloat(document.getElementById('totalMinutes').value) || 10;
    const secPerQ = parseFloat(document.getElementById('secPerQ').value) || 15;

    if (solverType === 'gemini' && !apiKey) return alert("Vui lòng nhập Gemini API Key!");
    if (!currentQuestions.length) return alert("Chưa có câu hỏi nào!");

    saveCfg('gemini_key', apiKey); saveCfg('gemini_model', model);
    saveCfg('total_minutes', totalMinutes); saveCfg('sec_per_q', secPerQ);

    let delayPerQuestion = 0;
    if (pacingMode === '2') delayPerQuestion = Math.max(0.5, (totalMinutes * 60) / currentQuestions.length);
    else if (pacingMode === '3') delayPerQuestion = secPerQ;

    const btn = document.getElementById('btn-run-ai');
    btn.disabled = true; btn.innerText = "Đang giải...";
    document.getElementById('ai-logs').innerHTML = "";

    const solverName = solverType === 'gemini' ? `Gemini (${model})` : "Jev Classifier";
    logAI(`Solver: ${solverName}`);
    logAI("Bắt đầu quá trình giải...");

    const tStart = Date.now();
    for (let i = 0; i < currentQuestions.length; i++) {
        const q = currentQuestions[i];
        const tQuestion = Date.now();
        logAI(`Đang giải câu ${i + 1}/${currentQuestions.length} (${q.type})...`);

        try {
            const res = await fetch(`${BACKEND_URL}/api/solve`, {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ solver_type: solverType, api_key: apiKey, model: model, question: q })
            });

            if (res.ok) {
                const data = await res.json();
                const logs = document.getElementById('ai-logs');
                if (logs.lastChild && logs.lastChild.textContent.includes("Đang giải")) logs.removeChild(logs.lastChild);

                logAI(`Câu ${i + 1}: AI chọn ${data.display}`);

                const qDiv = document.getElementById(`q-${q.stepId}`);
                if (qDiv) {
                    const s3 = data.s3_answer;
                    if (q.type === "choice") {
                        const sel = qDiv.querySelector(`select[name="q_${q.stepId}"]`);
                        if (sel && s3.optionId.length > 0) sel.value = s3.optionId[0];
                    } else if (q.type === "true_false") {
                        s3.optionText.forEach((val, idx) => {
                            const sel = qDiv.querySelector(`select[name="q_${q.stepId}_${idx}"]`);
                            if (sel) sel.value = val;
                        });
                    } else if (q.type === "text") {
                        const txt = qDiv.querySelector(`#text_${q.stepId}`);
                        if (txt && s3.optionText.length > 0) txt.value = s3.optionText[0];
                    }
                }
            } else {
                let errMsg = `HTTP ${res.status}`;
                try { const errData = await res.json(); errMsg = errData.detail || errMsg; } catch (e) {}
                logAI(`Lỗi giải câu ${i + 1}: ${errMsg}`, true);
            }
        } catch (e) {
            logAI(`Lỗi kết nối câu ${i + 1}`, true);
        }

        const spent = (Date.now() - tQuestion) / 1000;
        if (delayPerQuestion > spent) {
            const waitMs = (delayPerQuestion - spent) * 1000;
            logAI(`⏳ Chờ ${(waitMs / 1000).toFixed(1)}s...`);
            await new Promise(r => setTimeout(r, waitMs));
        }
    }

    logAI(`✅ Hoàn thành ${currentQuestions.length} câu trong ${((Date.now() - tStart) / 1000).toFixed(1)}s!`);
    btn.disabled = false; btn.innerText = "⚡ Chạy AI giải bài";
}

async function submitAnswers() {
    const mode = document.getElementById('submitMode').value;
    const waitMins = parseInt(document.getElementById('waitMinutes').value) || 10;
    const btn = document.getElementById('btn-submit');

    saveCfg('wait_minutes', waitMins);

    const s3Answers = [];
    currentQuestions.forEach(q => {
        const stepId = q.stepId;
        if (q.type === "true_false") {
            const opts = q.options.map((_, i) => {
                const sel = document.querySelector(`select[name="q_${stepId}_${i}"]`);
                return sel ? sel.value : "false";
            });
            s3Answers.push({ stepId, optionId: [], optionText: opts });
        } else if (q.type === "text") {
            const txt = document.getElementById(`text_${stepId}`).value || "0";
            s3Answers.push({ stepId, optionId: [], optionText: [txt] });
        } else {
            const sel = document.querySelector(`select[name="q_${stepId}"]`);
            let chosenOptId = q.options[0]?.idOption ?? 0;
            if (sel && sel.value !== "") chosenOptId = Number(sel.value);
            s3Answers.push({ stepId, optionId: [chosenOptId], optionText: [] });
        }
    });

    btn.innerText = "Đang nộp..."; btn.disabled = true;
    logAI("Đang gửi dữ liệu lên hệ thống...");

    try {
        const res = await fetch(`${BACKEND_URL}/api/submit`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                token: authToken, assign_id: currentAssignId,
                put_url: currentPutUrl, start_time: currentStartTime,
                s3_answers: s3Answers, submit_mode: mode, wait_minutes: waitMins
            })
        });
        const data = await res.json();
        if (res.ok) {
            logAI("🎉 " + data.message); alert(data.message);
            backToDashboard();
        } else {
            logAI("Lỗi nộp bài: " + data.detail, true); alert("Lỗi nộp bài: " + data.detail);
        }
    } catch (e) {
        logAI("Lỗi kết nối khi nộp bài!", true); alert("Lỗi kết nối khi nộp bài!");
    } finally {
        btn.innerText = "Nộp bài ngay"; btn.disabled = false;
    }
}
