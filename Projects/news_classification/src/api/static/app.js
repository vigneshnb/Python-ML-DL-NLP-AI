// Newsroom Router — front end for the news classification API.
// Polls /api/stats every few seconds; when new articles have been routed it
// refreshes the open feed and highlights the arrivals.

const COLORS = {
  world: "var(--c-world)", politics: "var(--c-politics)", sports: "var(--c-sports)",
  technology: "var(--c-technology)", science: "var(--c-science)",
  entertainment: "var(--c-entertainment)", automobile: "var(--c-automobile)",
};
const FALLBACK = ["#7a6f5c", "#4b7f6e", "#8a5a44", "#5b6b8f", "#9a6a2a"];
const PAGE = 40;

const state = {
  categories: [],
  feed: "all",          // "all" | "review" | <category>
  view: "list",
  q: "",
  items: [],
  offset: 0,
  lastId: 0,
  stats: null,
  fresh: new Set(),
};

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const color = (c) => COLORS[c] || FALLBACK[Math.abs([...c].reduce((a, ch) => a + ch.charCodeAt(0), 0)) % FALLBACK.length];
const pct = (x) => `${Math.round(x * 100)}%`;

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
    body: opts.body && typeof opts.body !== "string" ? JSON.stringify(opts.body) : opts.body,
  });
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).detail || msg; } catch {}
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return res.json();
}

function toast(msg, ms = 2600) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.add("hidden"), ms);
}

function ago(iso) {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString();
}

// ------------------------------------------------------------ sidebar & stats

function renderNav() {
  const s = state.stats || { by_category: {}, total: 0, needs_review: 0 };
  const row = (key, label, count, dot, extra = "") => `
    <button class="feed ${state.feed === key ? "on" : ""} ${extra}" data-feed="${esc(key)}">
      ${dot ? `<span class="dot" style="background:${dot}"></span>` : `<span class="dot" style="background:transparent;border:1.5px solid currentColor"></span>`}
      <span class="name">${esc(label)}</span><span class="count">${count}</span>
    </button>`;
  let html = row("all", "All news", s.total, null);
  html += row("review", "Needs review", s.needs_review, "var(--warn)", "review");
  html += `<div class="nav-sep"></div>`;
  for (const c of state.categories) html += row(c, c, s.by_category[c] || 0, color(c));
  $("#feedNav").innerHTML = html;
  $("#feedNav").querySelectorAll(".feed").forEach((b) => (b.onclick = () => setFeed(b.dataset.feed)));

  const total = s.total || 0;
  $("#mixBar").innerHTML = state.categories
    .map((c) => `<span title="${esc(c)}" style="width:${total ? ((s.by_category[c] || 0) / total) * 100 : 0}%;background:${color(c)}"></span>`)
    .join("");
  $("#mixLegend").innerHTML = state.categories
    .filter((c) => s.by_category[c])
    .sort((a, b) => (s.by_category[b] || 0) - (s.by_category[a] || 0))
    .map((c) => `<div><span>${esc(c)}</span><span>${pct((s.by_category[c] || 0) / total)}</span></div>`)
    .join("");
}

function renderKpis() {
  const s = state.stats;
  $("#kTotal").textContent = s.total.toLocaleString();
  $("#kReview").textContent = s.needs_review.toLocaleString();
  $("#kEdited").textContent = s.edited.toLocaleString();

  const live = s.replay.running || s.poller.running;
  $("#liveDot").classList.toggle("on", live);
  const bits = [];
  if (s.poller.running) bits.push(`RSS on${s.poller.next_poll_in != null ? ` · next ${fmtSecs(s.poller.next_poll_in)}` : ""}`);
  if (s.replay.running) bits.push(`replay ${s.replay.sent}${s.replay.live_accuracy != null ? ` · ${pct(s.replay.live_accuracy)} correct` : ""}`);
  $("#liveText").textContent = bits.join(" · ") || "auto-ingest off";

  const rb = $("#btnReplay");
  rb.textContent = s.replay.running ? "■ Stop replay" : "▶ Live replay";
  rb.classList.toggle("active", s.replay.running);
}

const fmtSecs = (n) => (n >= 60 ? `${Math.floor(n / 60)}m ${n % 60}s` : `${n}s`);

// ------------------------------------------------------------ feed views

function setFeed(feed) {
  state.feed = feed;
  state.offset = 0;
  $("#feedTitle").textContent = feed === "all" ? "All news" : feed === "review" ? "Needs review" : feed;
  if (state.view === "board" && feed !== "all") setView("list");
  renderNav();
  loadFeed();
}

function setView(v) {
  state.view = v;
  $("#viewList").classList.toggle("on", v === "list");
  $("#viewBoard").classList.toggle("on", v === "board");
  $("#listView").classList.toggle("hidden", v !== "list");
  $("#boardView").classList.toggle("hidden", v !== "board");
  $("#btnMore").classList.toggle("hidden", v !== "list" || state.items.length < state.offset);
  if (v === "board") {
    state.feed = "all";
    $("#feedTitle").textContent = "All feeds";
    renderNav();
  }
  loadFeed();
}

function feedQuery(extra = {}) {
  const p = new URLSearchParams();
  if (state.feed === "review") p.set("review", "true");
  else if (state.feed !== "all") p.set("category", state.feed);
  if (state.q) p.set("q", state.q);
  for (const [k, v] of Object.entries(extra)) p.set(k, v);
  return p.toString();
}

async function loadFeed(append = false) {
  if (state.view === "board") return loadBoard();
  const offset = append ? state.offset : 0;
  const rows = await api(`/api/news?${feedQuery({ limit: PAGE, offset })}`);
  state.items = append ? state.items.concat(rows) : rows;
  state.offset = offset + rows.length;
  $("#btnMore").classList.toggle("hidden", rows.length < PAGE);
  renderList();
}

function renderList() {
  const el = $("#listView");
  if (!state.items.length) {
    el.innerHTML = emptyState();
    return;
  }
  el.innerHTML = state.items.map(card).join("");
  bindCards(el);
}

function emptyState() {
  if (state.q) return `<div class="empty"><b>No matches</b>Nothing in this feed matches “${esc(state.q)}”.</div>`;
  if (state.feed === "review") return `<div class="empty"><b>All clear</b>No low-confidence articles waiting for an editor.</div>`;
  return `<div class="empty"><b>No news routed here yet</b>Add an article, import a CSV, turn on <i>Live replay</i>, or let the RSS sources poll.</div>`;
}

async function loadBoard() {
  const per = 25;
  const cols = await Promise.all(
    state.categories.map((c) => api(`/api/news?${new URLSearchParams({ category: c, limit: per, ...(state.q ? { q: state.q } : {}) })}`))
  );
  const s = state.stats?.by_category || {};
  $("#boardView").innerHTML = state.categories
    .map((c, i) => `
      <div class="col">
        <div class="col-head"><span class="dot" style="background:${color(c)}"></span>${esc(c)}<span class="n">${s[c] || 0}</span></div>
        <div class="col-body">${cols[i].length ? cols[i].map((a) => card(a, true)).join("") : `<div class="hint" style="padding:6px">Empty</div>`}</div>
      </div>`)
    .join("");
  bindCards($("#boardView"));
  $("#btnMore").classList.add("hidden");
}

function card(a, compact = false) {
  const fresh = state.fresh.has(a.id);
  const c = color(a.category);
  const opts = state.categories.map((x) => `<option value="${esc(x)}" ${x === a.category ? "selected" : ""}>${esc(x)}</option>`).join("");
  const alts = (a.alternatives || []).slice(1, 3).filter((x) => x.confidence >= 0.12)
    .map((x) => `${esc(x.category)} ${pct(x.confidence)}`).join(" · ");
  const title = a.url ? `<a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.headline)}</a>` : esc(a.headline);
  return `
  <article class="card ${fresh ? "fresh" : ""}" style="--cat:${c}" data-id="${a.id}">
    <div class="card-top">
      <span class="chip">${esc(a.category)}</span>
      <span class="conf" title="Model confidence (softmax of SVM scores)"><span class="conf-bar"><i style="width:${pct(a.confidence)}"></i></span>${pct(a.confidence)}</span>
      ${a.needs_review && !a.reviewed ? `<span class="flag">⚑ review</span>` : ""}
      ${a.edited ? `<span class="edited">model said ${esc(a.predicted_category)}</span>` : ""}
      <span>${esc(a.source)} · ${ago(a.received_at)}</span>
    </div>
    <h3>${title}</h3>
    ${a.body && a.body !== a.headline && !a.headline.startsWith(a.body.slice(0, 60)) ? `<p>${esc(a.body)}</p>` : ""}
    <div class="card-actions">
      <span class="lbl">Route to</span><select data-act="move">${opts}</select>
      ${a.needs_review && !a.reviewed ? `<button class="link ok" data-act="confirm">✓ Confirm</button>` : ""}
      <button class="link" data-act="delete" title="Remove from feeds">Delete</button>
      ${!compact && alts ? `<span class="alts">also: ${alts}</span>` : ""}
    </div>
  </article>`;
}

function bindCards(root) {
  root.querySelectorAll(".card").forEach((el) => {
    const id = Number(el.dataset.id);
    el.querySelector('[data-act="move"]').onchange = async (e) => {
      await api(`/api/news/${id}`, { method: "PATCH", body: { category: e.target.value } });
      toast(`Re-routed to ${e.target.value}`);
      refresh(true);
    };
    const conf = el.querySelector('[data-act="confirm"]');
    if (conf) conf.onclick = async () => {
      const cat = el.querySelector('[data-act="move"]').value;
      await api(`/api/news/${id}`, { method: "PATCH", body: { category: cat } });
      toast("Confirmed");
      refresh(true);
    };
    el.querySelector('[data-act="delete"]').onclick = async () => {
      await api(`/api/news/${id}`, { method: "DELETE" });
      el.remove();
      refresh(true);
    };
  });
}

// ------------------------------------------------------------ live refresh

async function refresh(force = false) {
  try {
    const s = await api("/api/stats");
    const grew = s.last_id > state.lastId;
    const newCount = state.lastId ? s.last_id - state.lastId : 0;
    if (state.lastId && grew) {
      const ids = [];
      for (let i = state.lastId + 1; i <= s.last_id; i++) ids.push(i);
      ids.forEach((i) => state.fresh.add(i));
      setTimeout(() => ids.forEach((i) => state.fresh.delete(i)), 2500);
    }
    state.stats = s;
    state.lastId = s.last_id;
    renderKpis();
    renderNav();
    if (force || grew) {
      if (state.view === "list" && state.offset > PAGE && !force) {
        // keep a long scrolled list stable; just pull the new rows in at the top
        const rows = await api(`/api/news?${feedQuery({ limit: 200 })}`);
        const known = new Set(state.items.map((x) => x.id));
        state.items = rows.filter((r) => !known.has(r.id)).concat(state.items);
        renderList();
      } else {
        await loadFeed();
      }
      if (grew && newCount > 0 && !force) toast(`${newCount} new article${newCount > 1 ? "s" : ""} classified & routed`);
    }
  } catch (e) {
    $("#liveText").textContent = "server offline";
    $("#liveDot").classList.remove("on");
  }
}

// ------------------------------------------------------------ modals

function openModal(id) { $("#" + id).classList.remove("hidden"); if (id === "sourcesModal") loadSources(); }
function closeModals() { document.querySelectorAll(".modal").forEach((m) => m.classList.add("hidden")); }

document.querySelectorAll("[data-open]").forEach((b) => (b.onclick = () => openModal(b.dataset.open)));
document.querySelectorAll("[data-close]").forEach((b) => (b.onclick = closeModals));
document.querySelectorAll(".modal").forEach((m) => (m.onclick = (e) => { if (e.target === m) closeModals(); }));
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModals(); });

function predictionHtml(r) {
  const c = color(r.category);
  return `
    <div class="pred-head" style="--cat:${c}">
      <span class="hint">Routes to</span><span class="big">${esc(r.category)}</span>
      <span class="hint">${pct(r.confidence)} confidence${r.needs_review ? ` · <span class="flag">⚑ will be flagged for review</span>` : ""}</span>
    </div>
    <div class="bars">${r.alternatives.map((a) => `
      <div class="bar-row"><span>${esc(a.category)}</span>
        <span class="track"><i style="width:${pct(a.confidence)};background:${color(a.category)}"></i></span>
        <span class="pct">${pct(a.confidence)}</span></div>`).join("")}
    </div>`;
}

$("#btnPreview").onclick = async () => {
  try {
    const r = await api("/api/classify", { method: "POST", body: { headline: $("#fHeadline").value, body: $("#fBody").value } });
    $("#preview").innerHTML = predictionHtml(r);
    $("#preview").classList.remove("hidden");
  } catch (e) { toast(e.message); }
};

$("#btnRoute").onclick = async () => {
  try {
    const r = await api("/api/news", {
      method: "POST",
      body: { headline: $("#fHeadline").value, body: $("#fBody").value, source: $("#fSource").value || "newsroom desk" },
    });
    if (r.duplicate) { toast("This story is already in the feeds"); return; }
    toast(`Routed to ${r.article.category}`);
    $("#fHeadline").value = ""; $("#fBody").value = "";
    $("#preview").classList.add("hidden");
    closeModals();
    refresh(true);
  } catch (e) { toast(e.message); }
};

$("#btnImport").onclick = async () => {
  const f = $("#csvFile").files[0];
  if (!f) return toast("Choose a CSV file first");
  const btn = $("#btnImport");
  btn.disabled = true; btn.textContent = "Classifying…";
  try {
    const r = await api("/api/news/import-csv", { method: "POST", body: { csv: await f.text(), source: $("#csvSource").value || "csv import" } });
    const routed = Object.entries(r.routed).sort((a, b) => b[1] - a[1])
      .map(([c, n]) => `<div class="bar-row"><span>${esc(c)}</span><span class="track"><i style="width:${(n / Math.max(1, r.created)) * 100}%;background:${color(c)}"></i></span><span class="pct">${n}</span></div>`).join("");
    $("#importResult").innerHTML = `<div class="pred-head"><span class="big" style="color:var(--ink)">${r.created}</span><span class="hint">new articles routed · ${r.duplicates} duplicates skipped · ${r.skipped} empty rows</span></div><div class="bars">${routed}</div>`;
    $("#importResult").classList.remove("hidden");
    refresh(true);
  } catch (e) { toast(e.message); }
  btn.disabled = false; btn.textContent = "Import & route";
};

// ------------------------------------------------------------ sources

async function loadSources() {
  const { sources, poller } = await api("/api/sources");
  $("#pollerStatus").textContent = poller.running
    ? `Poller running · every ${fmtSecs(poller.interval)}${poller.next_poll_in != null ? ` · next poll in ${fmtSecs(poller.next_poll_in)}` : ""}`
    : "Poller stopped — sources are only fetched when you press Poll now";
  $("#btnPoller").textContent = poller.running ? "Stop poller" : "Start poller";
  $("#btnPoller").dataset.running = poller.running ? "1" : "";

  $("#sourceList").innerHTML = sources.map((s) => {
    let st = "Not polled yet";
    if (s.last_polled) {
      st = s.last_ok
        ? `Polled ${ago(s.last_polled)} · ${s.last_items} items · ${s.last_new} new routed`
        : `Failed ${ago(s.last_polled)} — ${esc(s.last_error)}`;
    }
    return `
      <div class="src" data-id="${s.id}">
        <button class="switch ${s.enabled ? "on" : ""}" data-act="toggle" title="${s.enabled ? "Enabled" : "Disabled"}"></button>
        <div><div class="src-name">${esc(s.name)}</div><div class="src-url">${esc(s.url)}</div>
          <div class="src-status ${s.last_polled && !s.last_ok ? "err" : ""}">${st}</div></div>
        <div class="src-btns"><button class="btn" data-act="poll">Poll</button><button class="btn" data-act="remove">Remove</button></div>
      </div>`;
  }).join("") || `<div class="hint">No sources yet — add an RSS or Atom feed below.</div>`;

  $("#sourceList").querySelectorAll(".src").forEach((row) => {
    const id = Number(row.dataset.id);
    const s = sources.find((x) => x.id === id);
    row.querySelector('[data-act="toggle"]').onclick = async () => {
      await api(`/api/sources/${id}`, { method: "PATCH", body: { enabled: !s.enabled } });
      loadSources();
    };
    row.querySelector('[data-act="poll"]').onclick = async (e) => {
      e.target.disabled = true; e.target.textContent = "…";
      try {
        const r = await api(`/api/sources/${id}/poll`, { method: "POST" });
        toast(r.last_ok ? `${s.name}: ${r.last_new} new articles routed` : `${s.name}: ${r.last_error}`, 4000);
      } catch (err) { toast(err.message); }
      loadSources(); refresh();
    };
    row.querySelector('[data-act="remove"]').onclick = async () => {
      await api(`/api/sources/${id}`, { method: "DELETE" });
      loadSources();
    };
  });
}

$("#btnAddSource").onclick = async () => {
  try {
    await api("/api/sources", { method: "POST", body: { name: $("#sName").value, url: $("#sUrl").value.trim() } });
    $("#sName").value = ""; $("#sUrl").value = "";
    loadSources();
  } catch (e) { toast(e.message); }
};

$("#btnPoller").onclick = async () => {
  await api(`/api/poller/${$("#btnPoller").dataset.running ? "stop" : "start"}`, { method: "POST" });
  setTimeout(loadSources, 300);
  refresh();
};

$("#btnPollNow").onclick = async () => {
  const b = $("#btnPollNow");
  b.disabled = true; b.textContent = "Polling…";
  try { await api("/api/poller/poll-now", { method: "POST" }); } catch (e) { toast(e.message); }
  setTimeout(() => { b.disabled = false; b.textContent = "Poll now"; loadSources(); refresh(); }, 1500);
};

// ------------------------------------------------------------ toolbar

$("#btnReplay").onclick = async () => {
  try {
    if (state.stats?.replay.running) await api("/api/replay/stop", { method: "POST" });
    else { await api("/api/replay/start", { method: "POST", body: { interval: 2 } }); toast("Streaming articles from data/raw every 2 s"); }
    refresh();
  } catch (e) { toast(e.message); }
};

$("#viewList").onclick = () => setView("list");
$("#viewBoard").onclick = () => setView("board");
$("#btnMore").onclick = () => loadFeed(true);

let searchT;
$("#search").oninput = (e) => {
  clearTimeout(searchT);
  searchT = setTimeout(() => { state.q = e.target.value.trim(); loadFeed(); }, 250);
};

$("#exportLink").onclick = (e) => {
  e.preventDefault();
  const cat = !["all", "review"].includes(state.feed) ? `?category=${encodeURIComponent(state.feed)}` : "";
  window.location = `/api/export.csv${cat}`;
};

// ------------------------------------------------------------ boot

(async function boot() {
  state.categories = await api("/api/categories");
  await refresh(true);
  setInterval(refresh, 3000);
  setInterval(() => document.querySelectorAll(".card").length && state.view === "list" && renderList(), 60000);
})();
