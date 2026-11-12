/* Chat: history, streaming replies, live task timeline, voice, attachments, handoff banner; Approvals tab. */
"use strict";
let lastId = 0, attachments = [];
const URL_RX = /(https?:\/\/[^\s<>"')]+)/g;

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
function addMessage(m) {
  const d = el("div", "msg " + (m.role === "user" ? "user" : "friday"));
  linkify(d, m.text);
  if (m.channel && m.channel !== "desktop") d.append(el("small", "", m.channel));
  $("messages").append(d);
}
function scrollDown() { const box = $("messages"); box.scrollTop = box.scrollHeight; }
function renderAttachments() {
  const box = clear($("attachments"));
  for (const a of attachments.concat(F.state.files || [])) box.append(el("span", "chip", "📎 " + a.split("\\").pop()));
}

onState(async (s) => {
  if (s.last_id > lastId) {
    const r = await api("/api/messages?since=" + lastId);
    for (const m of r.messages) { if (m.id > lastId) { addMessage(m); lastId = m.id; } }
    const st = document.querySelector(".msg.streaming"); if (st) st.remove();
    scrollDown();
  }
  // streaming reply
  let st = document.querySelector(".msg.streaming");
  if (s.partial && s.busy) {
    if (!st) { st = el("div", "msg friday streaming"); $("messages").append(st); }
    if (st.textContent !== s.partial) { st.textContent = s.partial; scrollDown(); }
  } else if (st) st.remove();
  // live timeline
  $("timeline").hidden = !(s.busy && s.steps && s.steps.length);
  const ol = clear($("steps"));
  for (const step of (s.steps || [])) {
    const li = el("li"); li.append(el("b", "", step.tool), document.createTextNode(` · ${step.decision} — ${step.result}`));
    ol.append(li);
  }
  // handoff, mic, attachments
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

/* ---- Approvals ------------------------------------------------------------------------------------ */
let approvalsKey = "";
function renderApprovals(pending) {
  const key = pending.map((p) => p.id).join(",");
  if (key === approvalsKey) return;
  const before = approvalsKey ? approvalsKey.split(",") : [];
  const arrived = pending.some((p) => !before.includes(p.id));
  approvalsKey = key;
  const box = clear($("approvals"));
  if (!pending.length) box.append(el("p", "muted", "Nothing is waiting for you."));
  for (const p of pending) box.append(approvalCard(p));
  if (arrived) {
    toast("Friday needs your approval");
    if (!document.body.classList.contains("mini")) show("approvals");
  }
}
function approvalCard(p) {
  const card = el("div", "card approval");
  card.append(el("b", "", p.title), el("small", "muted", `  ${p.tool} · from ${p.origin}${p.channel ? " · " + p.channel : ""}`));
  if (p.payload && p.payload.From) {   // big, so mail never leaves from the wrong account
    card.append(el("div", "muted", "From"), el("div", "from", p.payload.From));
  }
  const table = el("table");
  if (p.payload && p.payload["Voice note"]) card.append(voiceNotePlayer(p.payload["Voice note"]));   // hear it before it goes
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

addTab("chat", "Chat", "💬", () => scrollDown());
addTab("approvals", "Approvals", "✅");
addCommand("Talk (push to talk)", () => api("/api/voice", {}), "Ctrl+Alt+F");
