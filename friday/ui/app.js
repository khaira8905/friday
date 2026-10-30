// Friday orb + chat panel. All text from Friday is inserted with textContent (never innerHTML).
"use strict";
const T = new URLSearchParams(location.search).get("t");
const H = { "X-Friday-Token": T, "Content-Type": "application/json" };
const $ = (id) => document.getElementById(id);
let mode = "orb", lastId = 0, state = {}, attachments = [], pendingKey = "", editing = null;

async function api(path, body) {
  const opts = body === undefined ? { headers: H } : { method: "POST", headers: H, body: JSON.stringify(body) };
  const r = await fetch(path, opts);
  return r.json();
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

// ---- mode switching (called from Python too) ----------------------------------------------
window.fridaySetMode = (m) => {
  mode = m;
  document.body.classList.toggle("panel-mode", m === "panel");
  document.body.classList.toggle("orb-mode", m !== "panel");
  if (m === "panel") { $("input").focus(); scrollDown(); }
};
window.fridayAttach = (name) => {
  if (!attachments.includes(name)) attachments.push(name);
  renderAttachments();
};
if (new URLSearchParams(location.search).get("mode") === "panel") fridaySetMode("panel");
const expand = () => (window.pywebview ? pywebview.api.expand() : fridaySetMode("panel"));
const collapse = () => (window.pywebview ? pywebview.api.collapse() : fridaySetMode("orb"));

// ---- controls ---------------------------------------------------------------------------
async function control(cmd, arg) { await api("/api/control", { cmd, arg: arg || "" }); poll(); }
$("core").onclick = expand;
$("collapse").onclick = collapse;
$("kill").onclick = () => control("kill");
$("pause").onclick = () => control(state.paused ? "resume" : "pause");
$("continue").onclick = () => control("continue");
$("brain").onchange = (e) => control("brain", e.target.value);
$("mic").onclick = () => api("/api/voice", {}).then(poll);
$("tab-memory").onclick = () => {
  const show = $("memory-view").hidden;
  $("memory-view").hidden = !show;
  $("messages").hidden = show;
  $("tab-memory").textContent = show ? "Chat" : "Memory";
  if (show) loadMemories();
};
$("memory-q").oninput = () => loadMemories();

$("composer").onsubmit = async (e) => {
  e.preventDefault();
  const text = $("input").value.trim();
  if (!text) return;
  $("input").value = "";
  autosize();
  const sent = attachments;
  attachments = [];
  renderAttachments();
  await api("/api/chat", { text, attachments: sent });
  poll();
};
$("input").onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("composer").requestSubmit(); }
};
$("input").oninput = autosize;
function autosize() { const i = $("input"); i.style.height = "auto"; i.style.height = Math.min(i.scrollHeight, 110) + "px"; }
function scrollDown() { const m = $("messages"); m.scrollTop = m.scrollHeight; }

// ---- messages -----------------------------------------------------------------------------
const URL_RX = /(https?:\/\/[^\s<>"')\]]+)/g;
function linkify(text, parent) {
  let last = 0;
  for (const m of text.matchAll(URL_RX)) {
    parent.append(text.slice(last, m.index));
    const a = el("a", "", m[0]);
    a.href = "#";
    a.onclick = (ev) => { ev.preventDefault(); api("/api/open_url", { url: m[0] }); };
    parent.append(a);
    last = m.index + m[0].length;
  }
  parent.append(text.slice(last));
}
function addMessage(m) {
  const d = el("div", "msg " + (m.role === "user" ? "user" : "friday"));
  linkify(m.text, d);
  const when = new Date(m.time * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  d.append(el("span", "meta", (m.channel && m.channel !== "desktop" ? `via ${m.channel} · ` : "") + when));
  $("messages").append(d);
}

// ---- confirmations -------------------------------------------------------------------------
function renderPending(list) {
  const key = list.map((p) => p.id).join(",");
  if (key === pendingKey) return;
  pendingKey = key;
  const box = $("pending");
  box.textContent = "";
  for (const p of list) box.append(editing && editing.id === p.id ? editCard(p) : card(p));
}
function card(p) {
  const c = el("div", "card");
  c.append(el("h4", "", "Approve? " + p.title));
  c.append(el("div", "origin", `asked by ${p.origin || "Friday"}${p.channel ? " · " + p.channel : ""}`));
  const t = el("table");
  for (const [k, v] of Object.entries(p.payload || {})) {
    const tr = el("tr");
    tr.append(el("td", "", k));
    const td = el("td");
    td.append(el("pre", "", typeof v === "string" ? v : JSON.stringify(v, null, 1)));
    tr.append(td);
    t.append(tr);
  }
  c.append(t);
  const row = el("div", "row");
  const rej = el("button", "danger", "Reject");
  const edit = el("button", "", "Edit");
  const ok = el("button", "ok", "Approve");
  rej.onclick = () => decide(p.id, "reject");
  ok.onclick = () => decide(p.id, "approve");
  edit.onclick = () => { editing = { id: p.id }; pendingKey = ""; renderPending(state.pending || []); };
  row.append(rej, edit, ok);
  c.append(row);
  return c;
}
function editCard(p) {
  const c = el("div", "card");
  c.append(el("h4", "", "Edit, then approve: " + p.title));
  const fields = {};
  const t = el("table");
  for (const [k, v] of Object.entries(p.args || {})) {
    const tr = el("tr");
    tr.append(el("td", "", k));
    const ta = el("textarea");
    ta.value = typeof v === "string" ? v : JSON.stringify(v);
    fields[k] = { ta, json: typeof v !== "string" };
    const td = el("td");
    td.append(ta);
    tr.append(td);
    t.append(tr);
  }
  c.append(t);
  const row = el("div", "row");
  const cancel = el("button", "", "Cancel");
  const ok = el("button", "ok", "Approve edited");
  cancel.onclick = () => { editing = null; pendingKey = ""; renderPending(state.pending || []); };
  ok.onclick = () => {
    const args = {};
    try {
      for (const [k, f] of Object.entries(fields)) args[k] = f.json ? JSON.parse(f.ta.value) : f.ta.value;
    } catch (e) { $("status").textContent = "Invalid value: " + e.message; return; }
    decide(p.id, "edit", args);
  };
  row.append(cancel, ok);
  c.append(row);
  return c;
}
async function decide(id, decision, args) {
  editing = null;
  pendingKey = "";
  await api("/api/confirm", { id, decision, args: args || null });
  poll();
}

// ---- state ----------------------------------------------------------------------------------
function renderState(s) {
  const pending = (s.pending || []).length;
  document.body.classList.toggle("busy", !!s.busy);
  document.body.classList.toggle("paused", !!s.paused);
  document.body.classList.toggle("attention", pending > 0 || !!s.handoff);
  $("badge-pending").hidden = pending === 0;
  $("badge-pending").textContent = pending;
  $("badge-gemini").hidden = s.brain !== "gemini";
  $("brain").value = s.brain;
  $("brain").className = s.brain === "gemini" ? "gemini" : "";
  $("pause").textContent = s.paused ? "Resume" : "Pause";
  $("mic").hidden = !(s.features || []).includes("voice");
  $("mic").classList.toggle("recording", !!s.recording);
  $("status").textContent = s.paused ? "Paused" : s.busy ? "Working: " + s.task : "";
  const u = $("usage");
  u.textContent = "";
  const counts = Object.assign({ haiku: 0, sonnet: 0 }, s.usage || {});
  for (const [model, n] of Object.entries(counts)) {
    const warn = (s.usage_warn || {})[model] || 50;
    const span = el("span", n >= warn * 0.8 ? "heavy" : "", `${model} ${n}`);
    const meter = el("span", "meter");
    const fill = el("i");
    fill.style.width = Math.min(100, (100 * n) / warn) + "%";
    meter.append(fill);
    span.append(meter);
    u.append(span);
  }
  $("handoff").hidden = !s.handoff;
  if (s.handoff) $("handoff-text").textContent = "Your turn: " + s.handoff.instruction + ", then press Continue.";
  renderPending(s.pending || []);
}

async function loadMemories() {
  const q = encodeURIComponent($("memory-q").value);
  const r = await api("/api/memories?q=" + q);
  const list = $("memory-list");
  list.textContent = "";
  if (r.error || !r.memories) { list.append(el("div", "", "Memory is not available yet.")); return; }
  for (const m of r.memories) {
    const row = el("div", "mem");
    const span = el("span", "", m.text);
    span.append(el("small", "", (m.tags ? m.tags + " · " : "") + m.created));
    const del = el("button", "danger", "Delete");
    del.onclick = async () => { await api("/api/memory/delete", { id: m.id }); loadMemories(); };
    row.append(span, del);
    list.append(row);
  }
}

function renderAttachments() {
  const box = $("attachments");
  box.textContent = "";
  for (const a of attachments) box.append(el("span", "chip", "📎 " + a));
}

async function poll() {
  try {
    state = await api("/api/state");
    renderState(state);
    for (const s of state.screens || []) window.fridayAttach(s);
    if (state.last_id > lastId) {
      const r = await api("/api/messages?since=" + lastId);
      for (const m of r.messages) { addMessage(m); lastId = Math.max(lastId, m.id); }
      scrollDown();
    }
  } catch (e) { $("status").textContent = "Friday is not reachable."; }
}
(function loop() { poll().finally(() => setTimeout(loop, mode === "panel" ? 1000 : 2000)); })();
