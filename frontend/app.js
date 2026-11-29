"use strict";
/* Onluyen web - frontend (web-upgrade) */
const BACKEND_URL = "https://onluyen-web.onrender.com";
const REQ_TIMEOUT_MS = 45000;
const IDLE_LOGOUT_MS = 30 * 60 * 1000;
const DEFAULT_MODEL = "gemini-3.8-flash";
const DEAD_MODELS = new Set(["gemini-2.0-flash", "gemini-2.0-flash-lite", "gemini-1.5-flash", "gemini-1.5-pro",
    "gemini-1.5-flash-8b", "gemini-3-pro-preview", "gemini-3.1-flash-lite-preview"]);

let authToken = "";
let currentAssignId = "";
let currentAssignment = null;
let currentImages = {};
let backendOutdated = false;
let currentQuestions = [];
let currentPutUrl = "";
let currentStartTime = 0;
let currentStatusFilter = "todo";
let qDivs = new Map();
let lastActive = Date.now();
let loadSeq = 0;
let busy = false;
let lastHttpStatus = 0;
function lastStatus() { return lastHttpStatus; }

const $ = (id) => document.getElementById(id);

/* ---------- lưu trữ ---------- */
function saveCfg(key, val) { try { localStorage.setItem("onluyen_" + key, val); } catch (e) {} }
function loadCfg(key, fallback = "") {
    try { const v = localStorage.getItem("onluyen_" + key); return v === null ? fallback : v; } catch (e) { return fallback; }
}
// Dữ liệu nhạy cảm chỉ sống trong sessionStorage (mất khi đóng tab)
function saveSecret(key, val) { try { sessionStorage.setItem("onluyen_" + key, val); } catch (e) {} }
function loadSecret(key) { try { return sessionStorage.getItem("onluyen_" + key) || ""; } catch (e) { return ""; } }
function dropSecret(key) { try { sessionStorage.removeItem("onluyen_" + key); } catch (e) {} }

// Bài đang làm + bản nháp đáp án: sống qua reload, mất khi đóng tab
function saveCurrent(a) {
    saveSecret("current", JSON.stringify({ assignId: String(a.assignId), name: a.name || "", className: a.className || "" }));
}
function loadCurrent() { try { return JSON.parse(loadSecret("current") || "null"); } catch (e) { return null; } }
function clearCurrent() { dropSecret("current"); dropSecret("draft"); }

let noticeTimer = null;
function showNotice(msg, kind) {
    let box = document.getElementById("app-notice");
    if (box) box.remove();
    box = document.createElement("div");
    box.id = "app-notice";
    box.className = "notice notice-" + (kind || "info");
    box.setAttribute("role", "status");
    const t = document.createElement("span"); t.textContent = msg;
    const x = document.createElement("button"); x.type = "button"; x.className = "notice-close"; x.textContent = "✕";
    x.addEventListener("click", () => box.remove());
    box.append(t, x);
    document.body.appendChild(box);
    clearTimeout(noticeTimer);
    noticeTimer = setTimeout(() => box.remove(), 15000);
}

function migrateLegacyStorage() {
    try {
        localStorage.removeItem("onluyen_pass");                 // không bao giờ lưu mật khẩu
        const k = localStorage.getItem("onluyen_gemini_key");    // chuyển key sang sessionStorage
        if (k) {
            if (!loadSecret("gemini_key")) saveSecret("gemini_key", k);
            localStorage.removeItem("onluyen_gemini_key");
        }
    } catch (e) {}
}

/* ---------- HTML an toàn ---------- */
const OK_TAGS = new Set(["b", "strong", "i", "em", "u", "sub", "sup", "br", "p", "span", "div", "img",
    "table", "thead", "tbody", "tr", "td", "th", "ul", "ol", "li"]);
const DROP_TAGS = new Set(["script", "style", "iframe", "object", "embed", "svg", "math", "link", "meta"]);
const IMG_OK = /^(data:image\/(png|jpe?g|gif|webp);base64,|https:\/\/)/i;

// Số thập phân luôn dùng dấu phẩy (2.5 -> 2,5). Số có nhiều dấu chấm (1.000.000) giữ nguyên.
function normalizeDecimal(s) {
    return String(s == null ? "" : s).replace(/(^|[^\d.,])(\d+)\.(\d+)(?![\d.,])/g, "$1$2,$3");
}

function escapeHtml(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function textToHtml(s) { return escapeHtml(s).replace(/\n/g, "<br>"); }

function cleanNode(node) {
    for (const ch of Array.from(node.childNodes)) {
        if (ch.nodeType === 3) continue;
        if (ch.nodeType !== 1) { ch.remove(); continue; }
        const tag = ch.tagName.toLowerCase();
        if (DROP_TAGS.has(tag)) { ch.remove(); continue; }
        cleanNode(ch);
        if (!OK_TAGS.has(tag)) { ch.replaceWith(...Array.from(ch.childNodes)); continue; }
        let imgSrc = "", imgAlt = "";
        if (tag === "img") {
            const iid = ch.getAttribute("data-img");
            imgSrc = iid ? (currentImages[iid] || "") : (ch.getAttribute("src") || "");
            imgAlt = ch.getAttribute("alt") || "Hình ảnh";
        }
        const span = {};
        if (tag === "td" || tag === "th") {
            for (const k of ["colspan", "rowspan"]) { const v = ch.getAttribute(k); if (v && /^\d{1,2}$/.test(v)) span[k] = v; }
        }
        for (const a of Array.from(ch.attributes)) ch.removeAttribute(a.name);
        for (const k in span) ch.setAttribute(k, span[k]);
        if (tag === "img") {
            if (!IMG_OK.test(imgSrc)) { ch.remove(); continue; }
            ch.setAttribute("src", imgSrc);
            ch.setAttribute("alt", imgAlt);
            ch.setAttribute("loading", "lazy");
            ch.setAttribute("decoding", "async");
            ch.setAttribute("referrerpolicy", "no-referrer");
        }
    }
}
// <template> là tài liệu "chết": không chạy script, không tải ảnh cho tới khi chèn vào trang
function safeHtml(raw) {
    const tpl = document.createElement("template");
    tpl.innerHTML = raw || "";
    cleanNode(tpl.content);
    return tpl.innerHTML;
}

/* ---------- KaTeX ---------- */
function withKatex(fn, tries = 60) {
    if (window.renderMathInElement) return fn();
    if (tries > 0) setTimeout(() => withKatex(fn, tries - 1), 100);
}
function renderMath(el) {
    withKatex(() => {
        try {
            window.renderMathInElement(el, {
                delimiters: [
                    { left: "$$", right: "$$", display: true },
                    { left: "\\[", right: "\\]", display: true },
                    { left: "\\(", right: "\\)", display: false },
                    { left: "$", right: "$", display: false }
                ],
                throwOnError: false,
                strict: "ignore",
                ignoredTags: ["script", "noscript", "style", "textarea", "pre", "code", "option"]
            });
        } catch (e) { /* bỏ qua lỗi công thức, giữ nguyên văn bản */ }
    });
}

/* ---------- gọi API ---------- */
async function api(path, { method = "GET", body, auth = true, timeout = REQ_TIMEOUT_MS, onSlow } = {}) {
    const ctrl = new AbortController();
    const killer = setTimeout(() => ctrl.abort(), timeout);
    const slow = onSlow ? setTimeout(onSlow, 6000) : null;
    try {
        const headers = {};
        if (body !== undefined) headers["Content-Type"] = "application/json";
        if (auth && authToken) headers["Authorization"] = "Bearer " + authToken;
        const res = await fetch(BACKEND_URL + path, {
            method, headers, signal: ctrl.signal, cache: "no-store", referrerPolicy: "no-referrer",
            body: body !== undefined ? JSON.stringify(body) : undefined
        });
        let data = null;
        try { data = await res.json(); } catch (e) { data = null; }
        if (res.status === 401 && auth) forceLogout("Phiên đăng nhập đã hết hạn, hãy đăng nhập lại.");
        lastHttpStatus = res.status;
        return { ok: res.ok, status: res.status, data };
    } finally {
        clearTimeout(killer);
        if (slow) clearTimeout(slow);
    }
}
function errText(data, fallback) {
    return data && typeof data.detail === "string" ? data.detail : fallback;
}
// Giải thích lỗi theo nguyên nhân thật thay vì một câu chung chung
function describeFailure(status, data, err) {
    if (backendOutdated) return "Backend đang chạy phiên bản cũ. Hãy deploy lại backend/main.py cùng questions.py và guard.py.";
    if (err) {
        if (err.name === "AbortError") return "Server phản hồi quá lâu (có thể đang khởi động). Bấm Thử lại.";
        return "Không kết nối được server. Có thể server đang tắt/khởi động lại, hoặc CORS chặn (kiểm tra ALLOWED_ORIGINS trên Render). Thử mở " + BACKEND_URL + "/api/health";
    }
    if (status === 404 || status === 405 || status === 422) {
        return "Backend đang chạy phiên bản cũ (HTTP " + status + "). Hãy deploy lại backend/main.py cùng questions.py và guard.py.";
    }
    if (status >= 500) return "Server lỗi (HTTP " + status + "): " + errText(data, "xem log trên Render.");
    return errText(data, "Lỗi không xác định (HTTP " + status + ").");
}

/* ---------- khởi động ---------- */
window.addEventListener("DOMContentLoaded", () => {
    migrateLegacyStorage();
    $("username").value = loadCfg("user", "");

    $("solverType").value = loadCfg("solver_type", "gemini");
    $("apiKey").value = loadSecret("gemini_key");
    let savedModel = (loadCfg("gemini_model", DEFAULT_MODEL) || "").trim();
    if (!savedModel || DEAD_MODELS.has(savedModel.toLowerCase())) { savedModel = DEFAULT_MODEL; saveCfg("gemini_model", savedModel); }
    $("model").value = savedModel;
    $("pacingMode").value = loadCfg("pacing_mode", "1");
    $("totalMinutes").value = loadCfg("total_minutes", "10");
    $("secPerQ").value = loadCfg("sec_per_q", "15");
    $("submitMode").value = loadCfg("submit_mode", "1");
    $("waitMinutes").value = loadCfg("wait_minutes", "10");

    updateSolverUI(); updatePacingUI(); updateSubmitUI();
    $("solverType").addEventListener("change", updateSolverUI);
    $("pacingMode").addEventListener("change", updatePacingUI);
    $("submitMode").addEventListener("change", updateSubmitUI);
    $("password").addEventListener("keydown", (e) => { if (e.key === "Enter") handleLogin(); });

    const submitBtn = $("btn-submit");
    if (submitBtn && !$("btn-save")) {
        const b = document.createElement("button");
        b.id = "btn-save"; b.type = "button"; b.className = "btn-primary"; b.dataset.act = "saveAnswers";
        b.textContent = "📤 Gửi đáp án (chỉ câu đã làm)"; b.style.marginBottom = "8px";
        submitBtn.insertAdjacentElement("beforebegin", b);
    }
    $("questions-list").addEventListener("change", (e) => {
        const t = e.target;
        if (t && t.classList && t.classList.contains("manual-text")) t.value = normalizeDecimal(t.value);
        scheduleDraft();
    });
    $("questions-list").addEventListener("input", scheduleDraft);
    // bấm vào ảnh để phóng to / thu nhỏ (không chọn nhầm đáp án nằm trong <label>)
    $("questions-list").addEventListener("click", (e) => {
        if (e.target && e.target.tagName === "IMG") { e.preventDefault(); e.target.classList.toggle("img-zoom"); }
    });

    const ACTIONS = { handleLogin, logout, loadAssignments, backToDashboard, switchMobileTab, runAI, submitAnswers, saveAnswers };
    document.addEventListener("click", (e) => {
        const el = e.target.closest("[data-act]");
        if (!el) return;
        const fn = ACTIONS[el.dataset.act];
        if (fn) fn(el.dataset.arg || undefined);
    });

    ["click", "keydown", "touchstart"].forEach((ev) =>
        document.addEventListener(ev, () => { lastActive = Date.now(); }, { passive: true }));
    setInterval(() => {
        if (authToken && !busy && Date.now() - lastActive > IDLE_LOGOUT_MS) forceLogout("Đã tự đăng xuất do không hoạt động.");
    }, 60000);

    // đánh thức server (Render free ngủ khi nhàn rỗi) để lần đăng nhập đầu không bị treo
    fetch(BACKEND_URL + "/api/health", { cache: "no-store", referrerPolicy: "no-referrer" })
        .then((r) => r.json())
        .then((d) => { backendOutdated = !(d && d.v >= 2); })
        .catch(() => {});

    authToken = loadSecret("token");
    if (authToken) {
        $("display-user").textContent = loadSecret("display") || "Học sinh";
        const cur = loadCurrent();
        if (cur && cur.assignId) {
            resumeAssignment(cur);
        } else {
            showView("view-dashboard");
            loadAssignments("todo");
        }
    }
});

// Reload: quay lại đúng bài đang làm; nếu bài đã nộp / không còn trong danh sách chưa làm thì báo và về màn hình chính
async function resumeAssignment(cur) {
    const seq = ++loadSeq;
    $("workspace-title").textContent = cur.name || "";
    const textEl = setListMessage("Đang khôi phục bài đang làm...", true, false);
    showView("view-workspace");
    let list = null;
    try {
        const { ok, data } = await api("/api/assignments?status=todo", {
            onSlow: () => { if (seq === loadSeq) textEl.textContent = "Server đang khởi động, vui lòng chờ..."; }
        });
        if (ok && Array.isArray(data)) list = data;
    } catch (e) { list = null; }
    if (!authToken || seq !== loadSeq) return;

    if (!list) {  // không kiểm tra được: về màn hình chính, giữ nguyên bài đang làm
        showView("view-dashboard");
        loadAssignments("todo");
        showNotice("Không kiểm tra được bài \"" + (cur.name || "") + "\" (lỗi mạng hoặc server). Hãy mở lại bài từ danh sách.", "warn");
        return;
    }
    const found = list.find((a) => String(a.assignId) === String(cur.assignId));
    if (!found) {
        clearCurrent();
        showView("view-dashboard");
        loadAssignments("todo");
        showNotice("Bài \"" + (cur.name || "") + "\" đã được nộp hoặc không còn trong danh sách bài chưa làm. Đã quay về màn hình chính.", "info");
        return;
    }
    openWorkspace(found);
}

function updateSolverUI() {
    const t = $("solverType").value;
    $("gemini-fields").style.display = (t === "gemini") ? "block" : "none";
    saveCfg("solver_type", t);
}
function updatePacingUI() {
    const m = $("pacingMode").value;
    $("total-minutes-group").style.display = (m === "2") ? "block" : "none";
    $("sec-per-q-group").style.display = (m === "3") ? "block" : "none";
    saveCfg("pacing_mode", m);
}
function updateSubmitUI() {
    const m = $("submitMode").value;
    $("wait-time-group").style.display = (m === "2") ? "block" : "none";
    saveCfg("submit_mode", m);
}

function showView(id) {
    document.querySelectorAll(".view-container").forEach((v) => v.classList.remove("active"));
    $(id).classList.add("active");
}
function switchMobileTab(tabName) {
    if (window.innerWidth > 768) return;
    document.querySelectorAll(".mobile-tabs button").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".left-panel, .right-panel").forEach((p) => p.classList.remove("active"));
    $("tab-" + tabName).classList.add("active");
    $("panel-" + tabName).classList.add("active");
}
function logAI(msg, isError = false) {
    const logs = $("ai-logs");
    const div = document.createElement("div");
    div.textContent = "> " + msg;
    if (isError) div.style.color = "#ef4444";
    logs.appendChild(div);
    logs.scrollTop = logs.scrollHeight;
}
function showLoginError(msg) {
    const err = $("login-error");
    err.textContent = msg;
    err.classList.remove("hidden");
}

/* ---------- đăng nhập / đăng xuất ---------- */
async function handleLogin() {
    const btn = $("btn-login");
    const u = $("username").value.trim();
    const p = $("password").value;
    $("login-error").classList.add("hidden");
    if (!u || !p) return showLoginError("Nhập tài khoản và mật khẩu.");

    btn.textContent = "Đang xử lý..."; btn.disabled = true;
    try {
        const { ok, data } = await api("/api/login", {
            method: "POST", auth: false, body: { username: u, password: p },
            onSlow: () => { btn.textContent = "Server đang khởi động..."; }
        });
        if (ok && data && data.token) {
            authToken = data.token;
            saveSecret("token", authToken);
            saveSecret("display", data.display_name || "Học sinh");
            saveCfg("user", u);
            $("password").value = "";          // không giữ mật khẩu trong DOM / bộ nhớ trang
            $("display-user").textContent = data.display_name || "Học sinh";
            lastActive = Date.now();
            showView("view-dashboard");
            loadAssignments("todo");
        } else {
            showLoginError(errText(data, "Đăng nhập thất bại!"));
        }
    } catch (e) {
        showLoginError(e && e.name === "AbortError" ? "Server phản hồi quá lâu, thử lại sau ít giây." : "Lỗi kết nối Server!");
    } finally {
        btn.textContent = "Đăng nhập"; btn.disabled = false;
    }
}

function clearSession() {
    authToken = "";
    dropSecret("token"); dropSecret("display"); clearCurrent();
    currentQuestions = []; currentPutUrl = ""; qDivs = new Map();
    loadSeq++;
    $("questions-list").textContent = "";
    $("assignment-grid").textContent = "";
    $("password").value = "";
}
function logout() { clearSession(); showView("view-login"); }
function forceLogout(msg) {
    if (!authToken) return;
    clearSession();
    showView("view-login");
    showLoginError(msg);
}

/* ---------- danh sách bài ---------- */
async function loadAssignments(status = "todo") {
    currentStatusFilter = status;
    document.querySelectorAll(".status-tab").forEach((t) => t.classList.remove("active"));
    const activeTab = $("tab-status-" + status);
    if (activeTab) activeTab.classList.add("active");

    const grid = $("assignment-grid");
    grid.textContent = "";
    const loading = document.createElement("p");
    loading.textContent = "Đang tải...";
    grid.appendChild(loading);

    try {
        const { ok, data } = await api("/api/assignments?status=" + encodeURIComponent(status), {
            onSlow: () => { loading.textContent = "Server đang khởi động, vui lòng chờ chút..."; }
        });
        if (!authToken) return;
        grid.textContent = "";
        if (!ok || !Array.isArray(data)) {
            return void showGridError(grid, describeFailure(ok ? 200 : lastStatus(data), data, null), status);
        }
        if (!data.length) {
            const p = document.createElement("p");
            p.textContent = status === "todo" ? "Không có bài tập nào chưa làm." : "Chưa có bài tập nào đã nộp.";
            return void grid.appendChild(p);
        }
        const frag = document.createDocumentFragment();
        data.forEach((a) => {
            const card = document.createElement("div");
            card.className = "assignment-card";
            const h = document.createElement("h4"); h.textContent = a.name || "";
            const cls = document.createElement("p"); cls.textContent = "Lớp: " + (a.className || "");
            const st = document.createElement("div"); st.className = "badge"; st.textContent = a.statusText || "";
            card.append(h, cls, st);
            if (status === "done" && a.score != null) {
                const sc = document.createElement("div");
                sc.className = "badge badge-score"; sc.textContent = "Điểm: " + a.score;
                card.appendChild(sc);
            }
            if (status === "todo") card.addEventListener("click", () => openWorkspace(a));
            frag.appendChild(card);
        });
        grid.appendChild(frag);
    } catch (e) {
        showGridError(grid, describeFailure(0, null, e), status);
    }
}
function showGridError(grid, msg, status) {
    grid.textContent = "";
    const box = document.createElement("div");
    box.className = "q-state q-state-error";
    const t = document.createElement("div"); t.className = "q-state-text"; t.textContent = msg;
    const b = document.createElement("button"); b.className = "btn-primary"; b.style.marginTop = "14px"; b.style.maxWidth = "200px";
    b.textContent = "Thử lại"; b.addEventListener("click", () => loadAssignments(status));
    box.append(t, b);
    grid.appendChild(box);
}
function backToDashboard() { loadSeq++; clearCurrent(); showView("view-dashboard"); loadAssignments(currentStatusFilter); }

/* ---------- mở bài + hiển thị câu hỏi ---------- */
function setListMessage(text, spinner, isError, onRetry) {
    const list = $("questions-list");
    list.textContent = "";
    const box = document.createElement("div");
    box.className = "q-state" + (isError ? " q-state-error" : "");
    if (spinner) { const s = document.createElement("div"); s.className = "spinner"; box.appendChild(s); }
    const t = document.createElement("div"); t.textContent = text; t.className = "q-state-text";
    box.appendChild(t);
    if (onRetry) {
        const b = document.createElement("button"); b.className = "btn-primary";
        b.style.marginTop = "14px"; b.style.maxWidth = "200px"; b.textContent = "Thử lại";
        b.addEventListener("click", onRetry);
        box.appendChild(b);
    }
    list.appendChild(box);
    return t;
}

async function fetchQuestions(seq, textEl) {
    for (let attempt = 0; attempt < 2; attempt++) {
        try {
            const r = await api("/api/get_questions", {
                method: "POST", body: { assign_id: currentAssignId },
                onSlow: () => { if (seq === loadSeq) textEl.textContent = "Server đang khởi động, vui lòng chờ..."; }
            });
            return r;
        } catch (e) {
            if (attempt === 1 || seq !== loadSeq) throw e;
            if (seq === loadSeq) textEl.textContent = "Kết nối chậm, đang thử lại...";
        }
    }
}

async function openWorkspace(assignment) {
    const seq = ++loadSeq;
    currentAssignment = assignment;
    currentAssignId = String(assignment.assignId);
    const prev = loadCurrent();
    if (!prev || prev.assignId !== currentAssignId) dropSecret("draft");   // bài khác -> bỏ nháp cũ
    saveCurrent(assignment);
    currentQuestions = []; qDivs = new Map(); currentImages = {};
    $("workspace-title").textContent = assignment.name || "";
    $("ai-logs").innerHTML = '<div class="text-muted">> Hệ thống sẵn sàng...</div>';
    const textEl = setListMessage("Đang tải câu hỏi...", true, false);
    if (window.innerWidth <= 768) switchMobileTab("questions");
    showView("view-workspace");

    try {
        const { ok, data } = await fetchQuestions(seq, textEl);
        if (seq !== loadSeq) return;
        if (!ok || !data) {
            return void setListMessage(describeFailure(lastStatus(), data, null), false, true, () => openWorkspace(assignment));
        }
        currentImages = data.images || {};
        currentQuestions = data.questions || [];
        currentPutUrl = data.put_url || "";
        currentStartTime = data.start_time || 0;
        if (!currentQuestions.length) return void setListMessage("Đề không có câu hỏi.", false, true, () => openWorkspace(assignment));
        renderQuestions(() => {
            const n = restoreDraft();
            if (n) logAI("Đã khôi phục " + n + " đáp án đang làm dở.");
        });
    } catch (e) {
        if (seq !== loadSeq) return;
        setListMessage(describeFailure(0, null, e), false, true, () => openWorkspace(assignment));
    }
}

function optionBody(opt) { return opt.html ? safeHtml(opt.html) : textToHtml(opt.text); }

function buildQuestion(q, index) {
    const div = document.createElement("div");
    div.className = "question-item";
    qDivs.set(q.stepId, div);

    const head = document.createElement("div"); head.className = "q-header";
    const idx = document.createElement("span"); idx.className = "q-index"; idx.textContent = "Câu " + (index + 1);
    const typ = document.createElement("span"); typ.className = "q-type";
    typ.textContent = q.type === "true_false" ? "Đúng/Sai" : q.type === "text" ? "Tự luận" : "Trắc nghiệm";
    head.append(idx, typ);

    const content = document.createElement("div");
    content.className = "q-content";
    content.innerHTML = q.html ? safeHtml(q.html) : textToHtml(q.content);

    const box = document.createElement("div");
    box.className = "options-container";

    if (q.type === "true_false") {
        q.options.forEach((opt, i) => {
            const row = document.createElement("div"); row.className = "tf-row";
            const lbl = document.createElement("div"); lbl.className = "tf-text";
            lbl.innerHTML = "<b>Ý " + (i + 1) + ":</b> " + optionBody(opt);
            const sel = document.createElement("select"); sel.className = "answer-select tf-select";
            sel.innerHTML = '<option value="">—</option><option value="false">Sai</option><option value="true">Đúng</option>';
            sel.value = "";
            row.append(lbl, sel);
            box.appendChild(row);
        });
    } else if (q.type === "text") {
        const inp = document.createElement("input");
        inp.type = "text"; inp.className = "manual-text"; inp.placeholder = "Nhập đáp án...";
        box.appendChild(inp);
    } else {
        q.options.forEach((opt, i) => {
            const label = document.createElement("label"); label.className = "opt-row";
            const r = document.createElement("input");
            r.type = "radio"; r.name = "q" + index; r.value = String(opt.idOption);
            const body = document.createElement("span"); body.className = "opt-body";
            body.innerHTML = "<b>" + String.fromCharCode(65 + i) + ".</b> " + optionBody(opt);
            label.append(r, body);
            box.appendChild(label);
        });
    }
    div.append(head, content, box);
    return div;
}

// Vẽ theo lô nhỏ để giao diện không bị đơ khi đề dài / nhiều ảnh
function renderQuestions(done) {
    const list = $("questions-list");
    list.textContent = "";
    qDivs = new Map();
    const BATCH = 6;
    let i = 0;
    function step() {
        const frag = document.createDocumentFragment();
        const added = [];
        for (let n = 0; n < BATCH && i < currentQuestions.length; n++, i++) {
            const d = buildQuestion(currentQuestions[i], i);
            frag.appendChild(d); added.push(d);
        }
        list.appendChild(frag);
        added.forEach(renderMath);
        if (i < currentQuestions.length) requestAnimationFrame(step);
        else if (done) done();
    }
    step();
}

/* ---------- điền / đọc đáp án trong form ---------- */
function applyAnswer(q, s3) {
    const div = qDivs.get(q.stepId);
    if (!div || !s3) return;
    if (q.type === "choice") {
        const id = (s3.optionId || [])[0];
        if (id === undefined) return;
        const radio = Array.from(div.querySelectorAll('input[type="radio"]')).find((r) => r.value === String(id));
        if (radio) radio.checked = true;
    } else if (q.type === "true_false") {
        const sels = div.querySelectorAll(".tf-select");
        (s3.optionText || []).forEach((val, idx) => { if (sels[idx]) sels[idx].value = val; });
    } else {
        const txt = div.querySelector(".manual-text");
        if (txt && (s3.optionText || []).length) txt.value = s3.optionText[0];
    }
    scheduleDraft();
}

let draftTimer = null;
function scheduleDraft() { clearTimeout(draftTimer); draftTimer = setTimeout(saveDraft, 400); }
function saveDraft() {
    if (!authToken || !currentQuestions.length || !currentAssignId) return;
    const { answers } = collectAnswers(true);
    saveSecret("draft", JSON.stringify({ assignId: currentAssignId, answers }));
}
function restoreDraft() {
    let d = null;
    try { d = JSON.parse(loadSecret("draft") || "null"); } catch (e) { return 0; }
    if (!d || d.assignId !== currentAssignId) return 0;
    const byStep = new Map(currentQuestions.map((q) => [q.stepId, q]));
    let n = 0;
    (d.answers || []).forEach((a) => { const q = byStep.get(a.stepId); if (q) { applyAnswer(q, a); n++; } });
    return n;
}

// partial = true: bỏ qua câu chưa làm (dùng cho nút "Gửi đáp án" và bản nháp)
function collectAnswers(partial) {
    const answers = [];
    let unanswered = 0;
    currentQuestions.forEach((q) => {
        const div = qDivs.get(q.stepId);
        if (q.type === "true_false") {
            const sels = div ? Array.from(div.querySelectorAll(".tf-select")) : [];
            const vals = q.options.map((_, i) => (sels[i] ? sels[i].value : ""));
            const done = vals.length > 0 && vals.every((v) => v !== "");
            if (!done) unanswered++;
            if (partial && !done) return;
            answers.push({ stepId: q.stepId, optionId: [], optionText: vals.map((v) => v || "false") });
        } else if (q.type === "text") {
            const inp = div ? div.querySelector(".manual-text") : null;
            const v = inp ? normalizeDecimal(inp.value.trim()) : "";
            if (!v) unanswered++;
            if (partial && !v) return;
            answers.push({ stepId: q.stepId, optionId: [], optionText: [v || "0"] });
        } else {
            const checked = div ? div.querySelector('input[type="radio"]:checked') : null;
            if (!checked) unanswered++;
            if (partial && !checked) return;
            let id = q.options[0] ? q.options[0].idOption : 0;
            if (checked) { const n = Number(checked.value); id = Number.isNaN(n) ? checked.value : n; }
            answers.push({ stepId: q.stepId, optionId: [id], optionText: [] });
        }
    });
    return { answers, unanswered };
}

/* ---------- chạy AI (logic giữ nguyên như bản cũ) ---------- */
function slimQuestion(q) {
    return { ...q, html: undefined, options: q.options.map((o) => ({ idOption: o.idOption, text: o.text })) };
}

async function runAI() {
    const solverType = $("solverType").value;
    const apiKey = $("apiKey").value;
    let model = ($("model").value || "").trim();
    if (!model || DEAD_MODELS.has(model.toLowerCase())) { model = DEFAULT_MODEL; $("model").value = model; }
    const pacingMode = $("pacingMode").value;
    const totalMinutes = parseFloat($("totalMinutes").value) || 10;
    const secPerQ = parseFloat($("secPerQ").value) || 15;

    if (solverType === "gemini" && !apiKey) return alert("Vui lòng nhập Gemini API Key!");
    if (!currentQuestions.length) return alert("Chưa có câu hỏi nào!");

    saveSecret("gemini_key", apiKey);
    saveCfg("gemini_model", model);
    saveCfg("total_minutes", totalMinutes);
    saveCfg("sec_per_q", secPerQ);

    let delayPerQuestion = 0;
    if (pacingMode === "2") delayPerQuestion = Math.max(0.5, (totalMinutes * 60) / currentQuestions.length);
    else if (pacingMode === "3") delayPerQuestion = secPerQ;

    const btn = $("btn-run-ai");
    btn.disabled = true; btn.textContent = "Đang giải...";
    busy = true;
    $("ai-logs").textContent = "";

    const solverName = solverType === "gemini" ? "Gemini (" + model + ")" : "Jev Classifier (classifier.dev)";
    logAI("Solver: " + solverName);
    logAI("Bắt đầu quá trình giải...");

    const tStart = Date.now();
    try {
        for (let i = 0; i < currentQuestions.length; i++) {
            const q = currentQuestions[i];
            const tQuestion = Date.now();
            logAI("Đang giải câu " + (i + 1) + "/" + currentQuestions.length + " (" + q.type + ")...");
            try {
                const { ok, data } = await api("/api/solve", {
                    method: "POST", timeout: 60000,
                    body: { solver_type: solverType, api_key: apiKey, model: model, question: slimQuestion(q) }
                });
                if (!authToken) return;
                const logs = $("ai-logs");
                if (logs.lastChild && logs.lastChild.textContent.includes("Đang giải")) logs.removeChild(logs.lastChild);
                if (ok && data) {
                    logAI("Câu " + (i + 1) + ": AI chọn " + data.display);
                    applyAnswer(q, data.s3_answer);
                } else {
                    logAI("Lỗi giải câu " + (i + 1) + ": " + errText(data, "unknown"), true);
                }
            } catch (e) {
                logAI("Lỗi kết nối câu " + (i + 1), true);
            }
            const spent = (Date.now() - tQuestion) / 1000;
            if (delayPerQuestion > spent) {
                const waitMs = (delayPerQuestion - spent) * 1000;
                logAI("⏳ Chờ " + (waitMs / 1000).toFixed(1) + "s (pacing)...");
                await new Promise((r) => setTimeout(r, waitMs));
            }
        }
        const totalSec = ((Date.now() - tStart) / 1000).toFixed(1);
        logAI("✅ Hoàn thành " + currentQuestions.length + " câu trong " + totalSec + "s!");
    } finally {
        busy = false;
        btn.disabled = false; btn.textContent = "⚡ Chạy AI giải bài";
    }
}

/* ---------- gửi đáp án hiện tại lên Onluyen (không nộp bài) ---------- */
async function saveAnswers() {
    if (!currentQuestions.length) return alert("Chưa có câu hỏi nào!");
    const { answers, unanswered } = collectAnswers(true);
    if (!answers.length) return alert("Chưa có câu nào được làm để gửi.");

    const btn = $("btn-save");
    const oldText = btn.textContent;
    btn.disabled = true; btn.textContent = "Đang gửi...";
    busy = true;
    logAI("Đang gửi " + answers.length + "/" + currentQuestions.length + " câu đã làm lên Onluyen...");
    try {
        const { ok, data } = await api("/api/submit", {
            method: "POST",
            body: {
                assign_id: currentAssignId, put_url: currentPutUrl, start_time: currentStartTime,
                s3_answers: answers, submit_mode: "3", wait_minutes: 0
            }
        });
        if (!authToken) return;
        if (ok && data) {
            const sent = data.saved != null ? data.saved : answers.length;
            const msg = "Đã gửi " + sent + " câu" + (unanswered ? " (bỏ qua " + unanswered + " câu chưa làm)" : "") + ". Bài chưa được nộp.";
            logAI("📤 " + msg);
            showNotice(msg, "ok");
        } else {
            const msg = "Lỗi gửi đáp án: " + describeFailure(lastStatus(), data, null);
            logAI(msg, true); alert(msg);
        }
    } catch (e) {
        const msg = "Lỗi gửi đáp án: " + describeFailure(0, null, e);
        logAI(msg, true); alert(msg);
    } finally {
        busy = false;
        btn.disabled = false; btn.textContent = oldText;
    }
}

/* ---------- nộp bài ---------- */
async function submitAnswers() {
    const mode = $("submitMode").value;
    const waitMins = parseInt($("waitMinutes").value, 10) || 10;
    const btn = $("btn-submit");
    saveCfg("wait_minutes", waitMins);

    if (!currentQuestions.length) return alert("Chưa có câu hỏi nào!");
    const { answers, unanswered } = collectAnswers();
    if (unanswered > 0 &&
        !confirm("Còn " + unanswered + " câu chưa làm (trắc nghiệm sẽ lấy phương án đầu, đúng/sai sẽ là Sai, tự luận sẽ là 0). Vẫn nộp?")) return;

    btn.textContent = "Đang nộp..."; btn.disabled = true;
    busy = true;
    logAI("Đang gửi dữ liệu lên hệ thống...");
    try {
        const { ok, data } = await api("/api/submit", {
            method: "POST",
            timeout: mode === "2" ? (waitMins + 3) * 60 * 1000 : REQ_TIMEOUT_MS,
            body: {
                assign_id: currentAssignId, put_url: currentPutUrl, start_time: currentStartTime,
                s3_answers: answers, submit_mode: mode, wait_minutes: waitMins
            }
        });
        if (!authToken) return;
        if (ok && data) {
            logAI("🎉 " + data.message);
            clearCurrent();
            alert(data.message);
            backToDashboard();
        } else {
            const msg = "Lỗi nộp bài: " + errText(data, "không rõ nguyên nhân");
            logAI(msg, true); alert(msg);
        }
    } catch (e) {
        logAI("Lỗi kết nối khi nộp bài!", true);
        alert("Lỗi kết nối khi nộp bài!");
    } finally {
        busy = false;
        btn.textContent = "Nộp bài ngay"; btn.disabled = false;
    }
}
