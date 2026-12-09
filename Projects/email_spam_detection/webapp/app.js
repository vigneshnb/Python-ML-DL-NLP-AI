// MailGuard frontend — talks to the FastAPI backend in src/api/app.py.
// Served from the same origin by default; to host the UI elsewhere,
// set window.API_BASE = "http://127.0.0.1:8000" before this script loads.
const API = (window.API_BASE || "").replace(/\/$/, "");
const PAGE_SIZE = 50;

const state = { view: "inbox", page: 0, q: "", selectedId: null, total: 0 };

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

// ---------- helpers ----------
async function api(path, options = {}) {
  const res = await fetch(API + path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try { const j = await res.json(); if (j.detail) msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch {}
    throw new Error(msg);
  }
  return res.json();
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function parseTime(iso) {
  return iso ? new Date(String(iso).slice(0, 19)) : null;
}

function fmtTime(iso) {
  const d = parseTime(iso);
  if (!d || isNaN(d)) return "";
  const now = new Date();
  if (d.toDateString() === now.toDateString()) return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return d.toLocaleDateString([], { day: "numeric", month: "short" });
}

function fmtFull(iso) {
  const d = parseTime(iso);
  return d && !isNaN(d) ? d.toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "";
}

function fmtSender(s) {
  if (!s) return "Unknown sender";
  if (s === "dataset-sample") return "Dataset sample";
  return s;
}

function pct(x) { return x == null ? "—" : `${(x * 100).toFixed(1)}%`; }

function pill(label) {
  return `<span class="pill pill-${label === "spam" ? "spam" : "ham"}">${esc(label)}</span>`;
}

let toastTimer;
function toast(msg, isError = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast show" + (isError ? " error" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.className = "toast"), 2800);
}

// ---------- navigation ----------
function show(view) {
  state.view = view;
  $$(".nav a").forEach((a) => a.classList.toggle("active", a.dataset.view === view));
  $("#view-check").hidden = view !== "check";
  $("#view-mail").hidden = !(view === "inbox" || view === "spam");
  $("#view-dashboard").hidden = view !== "dashboard";
  $("#search").disabled = !(view === "inbox" || view === "spam");

  if (view === "inbox" || view === "spam") {
    state.page = 0;
    state.selectedId = null;
    state.q = "";
    $("#search").value = "";
    $("#folderTitle").textContent = view === "inbox" ? "Inbox" : "Spam · Quarantine";
    $("#readPane").innerHTML = `<div class="read-empty muted">Select an email to read it.</div>`;
    loadList();
  } else if (view === "dashboard") {
    loadDashboard();
  } else if (view === "check") {
    $("#fBody").focus();
  }
}

function route() {
  const v = location.hash.replace("#", "") || "inbox";
  show(["inbox", "spam", "dashboard", "check"].includes(v) ? v : "inbox");
}

// ---------- counts / health ----------
async function refreshCounts() {
  try {
    const s = await api("/api/stats");
    $("#badgeInbox").textContent = s.unread.inbox;
    $("#badgeInbox").title = `${s.unread.inbox} unread of ${s.inbox}`;
    $("#badgeSpam").textContent = s.spam;
    $("#badgeSpam").title = `${s.spam} quarantined`;
    return s;
  } catch (e) { /* status indicator covers this */ }
}

async function checkHealth() {
  const el = $("#apiStatus");
  try {
    const h = await api("/health");
    el.className = "status ok";
    el.querySelector(".status-text").textContent = `API online · ${h.model}`;
  } catch {
    el.className = "status down";
    el.querySelector(".status-text").textContent = "API offline";
  }
}

// ---------- mail list ----------
async function loadList() {
  const folder = state.view;
  const list = $("#mailList");
  const params = new URLSearchParams({ folder, limit: PAGE_SIZE, offset: state.page * PAGE_SIZE });
  if (state.q) params.set("q", state.q);
  try {
    const data = await api(`/api/emails?${params}`);
    if (folder !== state.view) return; // user switched folders meanwhile
    state.total = data.total;
    $("#folderCount").textContent = `${data.total} ${data.total === 1 ? "email" : "emails"}`;
    if (!data.items.length) {
      list.innerHTML = `<li class="list-empty">${state.q ? "No emails match your search." :
        folder === "inbox" ? "Your inbox is empty.<br>Check an email or simulate incoming mail." :
        "Nothing in quarantine."}</li>`;
    } else {
      list.innerHTML = data.items.map((m) => `
        <li class="mail-item ${m.is_read ? "" : "unread"} ${m.id === state.selectedId ? "active" : ""}" data-id="${m.id}">
          <div class="mi-from">${esc(fmtSender(m.sender))}</div>
          <div class="mi-time">${fmtTime(m.received_at)}</div>
          <div class="mi-subject">${esc(m.subject)}</div>
          <div class="mi-snippet">${esc(m.body.slice(0, 140))}</div>
          <div class="mi-tag">${m.feedback ? `<span class="pill pill-note">${m.feedback === "released" ? "Released" : "Reported"}</span>` : (m.confidence != null ? `<span class="muted">${pct(m.confidence)}</span>` : "")}</div>
        </li>`).join("");
    }
    const pages = Math.max(1, Math.ceil(data.total / PAGE_SIZE));
    $("#pageInfo").textContent = `Page ${state.page + 1} of ${pages}`;
    $("#prevPage").disabled = state.page === 0;
    $("#nextPage").disabled = state.page + 1 >= pages;
  } catch (e) {
    list.innerHTML = `<li class="list-empty">Could not load emails: ${esc(e.message)}</li>`;
  }
}

async function openEmail(id) {
  state.selectedId = id;
  $$(".mail-item").forEach((li) => li.classList.toggle("active", Number(li.dataset.id) === id));
  const pane = $("#readPane");
  try {
    const m = await api(`/api/emails/${id}`);
    const li = document.querySelector(`.mail-item[data-id="${id}"]`);
    if (li) li.classList.remove("unread");
    const inSpam = m.folder === "spam";
    const note = m.feedback === "released" ? `<span class="pill pill-note">Released by you · model said spam</span>`
               : m.feedback === "reported" ? `<span class="pill pill-note">Reported by you · model said ham</span>` : "";
    pane.innerHTML = `
      <div class="read-head">
        <h1>${esc(m.subject)}</h1>
        <div class="read-meta">
          <strong style="color:var(--text)">${esc(fmtSender(m.sender))}</strong>
          <span>·</span><span>${fmtFull(m.received_at)}</span>
          <span>·</span>${pill(m.label)}
          <span>confidence ${pct(m.confidence)}</span>
          ${note}
        </div>
      </div>
      ${inSpam ? `<div class="banner banner-spam">This email was quarantined. It is held for review and not deleted. Release it if it's legitimate.</div>` : ""}
      <div class="read-actions">
        ${inSpam
          ? `<button class="btn btn-ham" data-action="release" data-id="${m.id}">Not spam · release to Inbox</button>`
          : `<button class="btn btn-spam" data-action="report" data-id="${m.id}">Report spam · move to Quarantine</button>`}
      </div>
      <div class="read-body">${esc(m.body)}</div>`;
    refreshCounts();
  } catch (e) {
    pane.innerHTML = `<div class="read-empty muted">Could not open email: ${esc(e.message)}</div>`;
  }
}

async function moveEmail(id, action) {
  try {
    await api(`/api/emails/${id}/${action === "release" ? "release" : "report-spam"}`, { method: "POST" });
    toast(action === "release" ? "Released to Inbox" : "Moved to Quarantine");
    state.selectedId = null;
    $("#readPane").innerHTML = `<div class="read-empty muted">Select an email to read it.</div>`;
    loadList();
    refreshCounts();
  } catch (e) { toast(e.message, true); }
}

// ---------- check email (POST /predict) ----------
const EXAMPLES = {
  spam: {
    sender: "prizes@win-now.biz",
    subject: "Congratulations! You've been selected",
    body: "URGENT! You have won a guaranteed £1000 cash prize. To claim your reward call 09061701461 now. Claim code KL341. Valid 12 hours only. T&C apply.",
  },
  ham: {
    sender: "priya@company.in",
    subject: "Lunch tomorrow?",
    body: "Hey, are we still on for lunch tomorrow? I can pick you up around 1pm if that works. Let me know.",
  },
};

async function classify(ev) {
  ev.preventDefault();
  const body = $("#fBody").value.trim();
  if (!body) { $("#fBody").focus(); return; }
  const btn = $("#checkBtn");
  btn.disabled = true; btn.textContent = "Classifying…";
  try {
    const r = await api("/predict", {
      method: "POST",
      body: JSON.stringify({
        text: body,
        sender: $("#fSender").value.trim(),
        subject: $("#fSubject").value.trim(),
        deliver: $("#fDeliver").checked,
      }),
    });
    renderResult(r);
    refreshCounts();
  } catch (e) {
    toast(`Prediction failed: ${e.message}`, true);
  } finally {
    btn.disabled = false; btn.textContent = "Classify";
  }
}

function renderResult(r) {
  const spam = r.label === "spam";
  const icon = spam
    ? `<svg viewBox="0 0 24 24"><path d="M12 3 2 20h20L12 3Zm0 6v5m0 3v.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/></svg>`
    : `<svg viewBox="0 0 24 24"><path d="m5 12.5 4.5 4.5L19 7.5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
  const where = r.folder
    ? `<a href="#${r.folder}" class="link">${r.folder === "spam" ? "Quarantine" : "Inbox"}</a>`
    : `<span class="muted">Not delivered (classify only)</span>`;
  $("#result").innerHTML = `
    <div class="verdict ${spam ? "spam" : "ham"}">
      <div class="verdict-icon">${icon}</div>
      <div>
        <div class="verdict-label">${spam ? "SPAM" : "HAM"}</div>
        <div class="muted">${spam ? "Looks like junk or phishing" : "Looks like a legitimate email"}</div>
      </div>
    </div>
    <div class="meter"><div style="width:${(r.confidence ?? 0) * 100}%;background:var(--${spam ? "spam" : "ham"})"></div></div>
    <div class="muted small">Model confidence ${pct(r.confidence)}</div>
    <dl>
      <dt>Label</dt><dd>${esc(r.label)}</dd>
      <dt>Routed to</dt><dd>${where}</dd>
      ${r.id ? `<dt>Email ID</dt><dd>#${r.id}</dd>` : ""}
    </dl>`;
}

// ---------- simulate ----------
async function simulate() {
  const btn = $("#simBtn");
  btn.disabled = true; btn.textContent = "…";
  try {
    const r = await api("/api/simulate", { method: "POST", body: JSON.stringify({ count: Number($("#simCount").value) }) });
    toast(`${r.processed} emails processed · ${r.ham} to Inbox, ${r.spam} quarantined`);
    await refreshCounts();
    if (state.view === "inbox" || state.view === "spam") loadList();
    if (state.view === "dashboard") loadDashboard();
  } catch (e) { toast(e.message, true); }
  finally { btn.disabled = false; btn.textContent = "Run"; }
}

// ---------- dashboard ----------
async function loadDashboard() {
  const s = await refreshCounts();
  if (!s) { $("#tiles").innerHTML = `<p class="muted">Could not load stats.</p>`; return; }
  const tiles = [
    ["Emails processed", s.total, "all predictions delivered"],
    ["Inbox", s.inbox, `${s.unread.inbox} unread`],
    ["Quarantined", s.spam, "held for review"],
    ["Spam rate", pct(s.spam_rate), "of all processed mail"],
    ["Released (false positives)", s.released, "spam → inbox by you"],
    ["Reported (missed spam)", s.reported, "inbox → spam by you"],
  ];
  $("#tiles").innerHTML = tiles.map(([l, v, sub]) => `
    <div class="tile"><div class="tile-label">${l}</div><div class="tile-value">${v}</div><div class="tile-sub">${sub}</div></div>`).join("");

  const max = Math.max(1, ...s.daily.map((d) => d.ham + d.spam));
  $("#bars").innerHTML = s.daily.length ? s.daily.map((d) => {
    const day = new Date(d.day + "T00:00:00").toLocaleDateString([], { day: "numeric", month: "short" });
    return `<div class="bar-col" title="${day}: ${d.ham} ham, ${d.spam} spam">
      <div class="bar-total">${d.ham + d.spam}</div>
      <div class="bar-stack">
        <div class="bar-spam" style="height:${(d.spam / max) * 100}%"></div>
        <div class="bar-ham" style="height:${(d.ham / max) * 100}%"></div>
      </div>
      <div class="bar-label">${day}</div>
    </div>`;
  }).join("") : `<p class="muted">No emails yet.</p>`;

  const recent = await api("/api/emails?folder=spam&limit=6");
  $("#recentSpam").innerHTML = recent.items.length ? recent.items.map((m) => `
    <li data-id="${m.id}">
      <div class="mini-subj">${esc(m.subject)}</div>
      <div class="muted small">${fmtTime(m.received_at)} · confidence ${pct(m.confidence)}</div>
    </li>`).join("") : `<li class="muted">Nothing quarantined yet.</li>`;
}

// ---------- events ----------
document.addEventListener("click", (e) => {
  const navTarget = e.target.closest("[data-view]");
  if (navTarget) { e.preventDefault(); location.hash = navTarget.dataset.view; return; }

  const item = e.target.closest(".mail-item");
  if (item) { openEmail(Number(item.dataset.id)); return; }

  const action = e.target.closest("[data-action]");
  if (action) { moveEmail(Number(action.dataset.id), action.dataset.action); return; }

  const ex = e.target.closest("[data-example]");
  if (ex) {
    const x = EXAMPLES[ex.dataset.example];
    $("#fSender").value = x.sender; $("#fSubject").value = x.subject; $("#fBody").value = x.body;
    return;
  }

  const mini = e.target.closest(".mini-list li[data-id]");
  if (mini) {
    const id = Number(mini.dataset.id);
    location.hash = "spam";
    setTimeout(() => openEmail(id), 150);
  }
});

$("#checkForm").addEventListener("submit", classify);
$("#simBtn").addEventListener("click", simulate);
$("#refreshBtn").addEventListener("click", () => { loadList(); refreshCounts(); });
$("#prevPage").addEventListener("click", () => { state.page--; loadList(); });
$("#nextPage").addEventListener("click", () => { state.page++; loadList(); });

let searchTimer;
$("#search").addEventListener("input", (e) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => { state.q = e.target.value.trim(); state.page = 0; loadList(); }, 250);
});

window.addEventListener("hashchange", route);

checkHealth();
refreshCounts();
route();
setInterval(() => { checkHealth(); refreshCounts(); }, 30000);
