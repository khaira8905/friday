/* Chat: history, streaming replies with a typing cursor, a live task timeline whose steps animate in as they happen,
   message actions (copy, retry, speak, send as voice note), voice-note bubbles, attachments, handoff; Approvals tab. */
"use strict";
let lastId = 0, attachments = [];
const URL_RX = /(https?:\/\/[^\s<>"')]+)/g;
const TRY = ["What's my attendance?", "Brief me", "Remind me to call Mum at 6", "Send me a voice note on WhatsApp saying this is a test"];

function linkify(node, text) {
  let last = 0;
  for (const m of text.matchAll(URL_RX)) {
    node.append(document.createTextNode(text.slice(last, m.index)));
    const a = el("a", "", m[0]);
    a.onclick = (e) => { e.preventDefault(); api("/api/open_url", { url: m[0] }); };
    node.append(a);
    last = m.index + m[0].length;
  }
  node.append(document.createTextNode(text.slice(last)));
}
function act(name, title, run) {
  const b = el("button"); b.type = "button"; b.title = title; b.setAttribute("aria-label", title); b.append(icon(name, 14)); b.onclick = run;
  return b;
}
function ask(text) { $("input").value = text; autosize(); $("input").focus(); }
function messageActions(m) {
  const box = el("span", "msg-acts");
  box.append(act("copy", "Copy", () => navigator.clipboard.writeText(m.text).then(() => toast("Copied"))));
  if (m.role === "user") box.append(act("retry", "Ask again", () => api("/api/chat", { text: m.text, attachments: [] }).then(poll)));
  else {
    if ((F.state.features || []).includes("voice")) box.append(act("speak", "Read it aloud", async () => {
      const r = await api("/api/voice/say", { text: m.text }); if (!r.ok) toast(r.error, true); }));
    box.append(act("note", "Send this as a voice note", () => {
      ask(`Send  a voice note saying "${m.text.slice(0, 400)}"`); $("input").setSelectionRange(5, 5); toast("Type who it goes to, then press Enter"); }));
  }
  return box;
}
function addMessage(m) {
  const empty = document.querySelector(".chat-empty"); if (empty) empty.remove();
  const d = el("div", "msg " + (m.role === "user" ? "user" : "friday"));
  linkify(d, m.text);
  if (m.voice_note) {
    const p = voiceNotePlayer(m.voice_note.id, m.voice_note.seconds);
    if (Date.now() / 1000 - (m.time || 0) < 120) p.load();        // a fresh note shows its real waveform at once
    d.append(p);
  }
  const when = m.time ? new Date(m.time * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";
  const meta = [when, m.channel && m.channel !== "desktop" ? m.channel : "", m.voice_note ? m.voice_note.voice + " voice" : "",
    m.brain || ""].filter(Boolean);   /* Phase 49: which brain answered */
  if (meta.length) d.append(el("small", "", meta.join(" · ")));
  d.append(messageActions(m));
  $("messages").append(d);
}
function scrollDown() { const box = $("messages"); box.scrollTop = box.scrollHeight; }
function renderAttachments() {
  const box = clear($("attachments"));
  for (const a of attachments.concat(F.state.files || [])) { const c = el("span", "chip"); c.append(icon("clip", 12), " " + a.split("\\").pop()); box.append(c); }
}
function chatEmpty() {
  if (lastId || document.querySelector(".chat-empty")) return;
  const box = empty("spark", "Ask Friday anything", "Type below, press Ctrl+Alt+F to talk, or try one of these:");
  box.classList.add("chat-empty");
  const chips = el("div", "chips");
  for (const t of TRY) chips.append(btn(t, () => ask(t)));
  box.append(chips); $("messages").append(box);
}

/* the reply types itself in: the first text appears at once, later text catches up a few characters per frame */
function streamInto(node, text) {
  const cur = node.textContent;
  if (!cur || !text.startsWith(cur) || !motionOn()) { node.textContent = text; scrollDown(); return; }
  node.dataset.to = text;
  if (node._typing) return;
  const step = () => {
    const to = node.dataset.to || "", now = node.textContent;
    if (!node.isConnected || now.length >= to.length) { node._typing = 0; return; }
    node.textContent = to.slice(0, now.length + Math.max(1, Math.ceil((to.length - now.length) / 12)));
    scrollDown(); node._typing = requestAnimationFrame(step);
  };
  node._typing = requestAnimationFrame(step);
}
/* the timeline keeps the steps it already shows, so each new one slides in once */
let stepsTask = "";
function renderSteps(s) {
  const steps = s.busy ? (s.steps || []) : [], ol = $("steps");
  $("timeline").hidden = !steps.length;
  if (s.task !== stepsTask || steps.length < ol.children.length) { clear(ol); stepsTask = s.task; }
  for (let i = ol.children.length; i < steps.length; i++) {
    const li = el("li"), body = el("div");
    body.append(el("b", "", steps[i].tool), el("small", "", `${steps[i].decision} · ${steps[i].result}`));
    li.append(body); if (/den|reject|refus/.test(steps[i].decision)) li.classList.add("denied");
    ol.append(li);
  }
  [...ol.children].forEach((li, i) => li.classList.toggle("live", i === steps.length - 1));
  const n = new Set(steps.map((x) => x.tool)).size, last = steps[steps.length - 1];
  $("tl-head").textContent = `Working · ${n} tool${n === 1 ? "" : "s"}` + (last ? ` · ${last.tool}` : "");
}

onState(async (s) => {
  if (s.last_id > lastId) {
    const r = await api("/api/messages?since=" + lastId);
    for (const m of r.messages) { if (m.id > lastId) { addMessage(m); lastId = m.id; } }
    const st = document.querySelector(".msg.streaming"); if (st) st.remove();
    scrollDown();
  }
  chatEmpty();
  let st = document.querySelector(".msg.streaming");
  if (s.partial && s.busy) {
    if (!st) { st = el("div", "msg friday streaming"); $("messages").append(st); }
    if ((st.dataset.to || st.textContent) !== s.partial) streamInto(st, s.partial);
  } else if (st) st.remove();
  renderSteps(s);
  $("handoff").hidden = !s.handoff;
  if (s.handoff) $("handoff-text").textContent = "Your turn: " + s.handoff.instruction + ", then press Continue.";
  $("mic").hidden = !(s.features || []).includes("voice");
  $("mic").classList.toggle("recording", !!s.recording);
  for (const name of (s.screens || [])) if (!attachments.includes(name)) attachments.push(name);
  renderAttachments();
  renderApprovals(s.pending || []);
});

async function send() {
  const text = $("input").value.trim();
  if (!text) return;
  $("input").value = ""; autosize();
  const sent = attachments; attachments = []; renderAttachments();
  await api("/api/chat", { text, attachments: sent });
  poll();
}
function autosize() { const t = $("input"); t.style.height = "auto"; t.style.height = Math.min(t.scrollHeight, 140) + "px"; }
$("composer").addEventListener("submit", (e) => { e.preventDefault(); send(); });
$("input").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
$("input").addEventListener("input", autosize);
$("mic").onclick = () => api("/api/voice", {}).then(poll);
$("handoff-go").onclick = () => control("continue");
$("tl-toggle").onclick = () => {                      /* tool steps: one compact line that expands (DESIGN.md) */
  const open = $("steps").hidden;
  $("steps").hidden = !open; $("tl-toggle").setAttribute("aria-expanded", String(open));
};

/* ---- Approvals ------------------------------------------------------------------------------------ */
let approvalsKey = null;
function renderApprovals(pending) {
  const key = pending.map((p) => p.id).join(",");
  if (key === approvalsKey) return;
  const before = approvalsKey ? approvalsKey.split(",") : [];
  const arrived = pending.some((p) => !before.includes(p.id));
  approvalsKey = key;
  const box = clear($("approvals"));
  for (const p of pending) box.append(approvalCard(p));
  if (typeof renderInbox === "function") renderInbox();
  if (arrived) {
    toast("Friday needs your approval");
    if (!document.body.classList.contains("mini")) show("inbox");
  }
}
function approvalCard(p) {
  const card = el("div", "approval");
  card.append(el("div", "needs", "Needs your OK"), el("b", "", p.title),
    el("small", "secondary", `  ${p.tool} · from ${p.origin}${p.channel ? " · " + p.channel : ""}`));
  if (p.payload && p.payload.From) {   // big, so mail never leaves from the wrong account
    card.append(el("div", "muted", "From"), el("div", "from", p.payload.From));
  }
  const table = el("table");
  if (p.payload && p.payload["Voice note"]) {          // hear exactly what will be sent before it goes
    const pl = voiceNotePlayer(p.payload["Voice note"], parseFloat(p.payload.Length) || 0); pl.load(); card.append(pl);
  }
  for (const [k, v] of Object.entries(p.payload || {})) {
    if (k === "From" || k === "Voice note") continue;
    const tr = el("tr"); tr.append(el("td", "", k), el("td", "", typeof v === "string" ? v : JSON.stringify(v, null, 1)));
    table.append(tr);
  }
  const edit = el("textarea"); edit.rows = 6; edit.hidden = true; edit.value = JSON.stringify(p.args, null, 2);
  const decide = async (decision, args) => {
    const r = await api("/api/confirm", { id: p.id, decision, args });
    toast(r.ok ? (decision === "reject" ? "Rejected" : "Approved") : "That request is no longer waiting", !r.ok);
    poll();
  };
  const row = el("div", "row");
  row.append(btn("Approve", () => decide("approve"), "primary"),
    btn("Edit", () => {
      if (edit.hidden) { edit.hidden = false; return; }
      try { decide("edit", JSON.parse(edit.value)); } catch (e) { toast("That isn't valid JSON", true); }
    }),
    btn("Reject", () => decide("reject"), "danger"));
  card.append(table, edit, row);
  return card;
}

addTab("chat", "Chat", "", () => scrollDown());
addCommand("Talk (push to talk)", () => api("/api/voice", {}), "Ctrl+Alt+F");
