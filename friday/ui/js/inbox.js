/* Phase 47: Inbox. One feed, newest first: what needs you (approval cards, rendered by chat.js into #approvals), unread
   mail, messages Friday sent, and everything Friday told you. Filters: All, Needs you, Mail, Messages, Alerts. */
"use strict";

const INBOX = { filter: "all", data: null, timer: 0 };
const FILTERS = [["all", "All"], ["needs", "Needs you"], ["mail", "Mail"], ["message", "Messages"], ["alert", "Alerts"]];
const KIND_ICON = { mail: "mail", message: "messages", alert: "notifications" };

function dayLabel(t) {
  const d = new Date(t * 1000), today = new Date();
  const y = new Date(); y.setDate(today.getDate() - 1);
  if (d.toDateString() === today.toDateString()) return "Today";
  if (d.toDateString() === y.toDateString()) return "Yesterday";
  return d.toLocaleDateString([], { weekday: "long", day: "numeric", month: "short" });
}
function inboxRow(it) {
  const row = el("div", "item"), lead = el("span", "lead"), body = el("span", "body");
  lead.append(icon(KIND_ICON[it.kind] || "notifications"));
  body.append(el("span", "title", it.title || "(no title)"));
  if (it.text) body.append(el("span", "sub", it.text.slice(0, 200)));
  const meta = el("span", "meta", (it.held ? "held · " : "") + (it.sub ? it.sub + " · " : "") +
    new Date(it.t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }));
  row.append(lead, body, meta);
  const ACTIONS = { amizone_login: "/api/amizone/login" };             /* Phase 50: one button, a fixed list */
  if (it.action && ACTIONS[it.action.do]) {
    row.append(btn(it.action.label || "Open", async (e) => {
      e.stopPropagation(); const r = await api(ACTIONS[it.action.do], {}); toast(r.text || r.error || "Done", !r.ok);
    }, "quiet"));
  }
  if (it.kind === "mail") { row.style.cursor = "pointer"; row.title = "Open in Mail"; row.onclick = () => show("mail"); }
  return row;
}
function renderFilters() {
  const box = clear($("inbox-filters")), d = INBOX.data || { counts: {}, pending: 0 };
  for (const [k, label] of FILTERS) {
    const b = btn(label, () => { INBOX.filter = k; renderInbox(); });
    b.setAttribute("role", "tab"); b.setAttribute("aria-selected", String(INBOX.filter === k));
    const n = k === "needs" ? (F.state.pending || []).length : k === "all" ? 0 : (d.counts || {})[k] || 0;
    if (n) b.append(el("span", "n", n));
    box.append(b);
  }
}
function renderInbox() {
  if (!$("v-inbox")) return;
  renderFilters();
  const f = INBOX.filter, pending = (F.state.pending || []).length;
  $("approvals").hidden = !(f === "all" || f === "needs");
  const list = clear($("inbox-list"));
  if (!INBOX.data) { for (let i = 0; i < 5; i++) list.append(el("span", "skel w" + (i % 2 ? "60" : "80"))); return; }
  if (f === "needs") {
    if (!pending) list.append(empty("approvals", "Nothing needs you", "When Friday wants a yes for something risky, " +
      "the exact message, form or file shows up here first.", "Back to chat", () => show("chat")));
    return;
  }
  const d = INBOX.data;
  const items = d.items.filter((it) => f === "all" || it.kind === f);
  if (f === "mail") {
    if (!d.mail_accounts.length) {
      list.append(empty("mail", "No mail account connected", "Connect Gmail and unread mail from every account lands here.",
        "Connect Gmail", () => show("general")));
      return;
    }
    const bar = el("div", "row");
    bar.append(el("span", "grow secondary", d.mail_error || (d.mail_checked ? "Unread, checked " +
      new Date(d.mail_checked * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "Checking…")),
      btn("Search or write mail", () => show("mail"), "quiet"));
    list.append(bar);
  }
  if (!items.length && !(f === "all" && pending)) {
    const what = { all: ["Your inbox is clear", "Mail, messages Friday sends and everything it tells you show up here, newest first."],
      message: ["No messages sent yet", "Ask in chat: “message Ansh on WhatsApp that I'm running late”."],
      alert: ["No alerts", "Reminders, Amizone alerts and heartbeat notes appear here."],
      mail: ["No unread mail", "Unread mail from your accounts appears here."] }[f];
    list.append(empty(KIND_ICON[f] || "inbox", what[0], what[1], f === "message" ? "Open chat" : "", () => show("chat")));
    return;
  }
  let day = "";
  for (const it of items.slice(0, 120)) {
    const dl = dayLabel(it.t);
    if (dl !== day) { list.append(el("div", "day", dl)); day = dl; }
    list.append(inboxRow(it));
  }
}
async function loadInbox() {
  try { INBOX.data = await api("/api/inbox"); } catch (e) { return; }
  renderInbox();
}
addTab("inbox", "Inbox", "", () => {
  loadInbox(); clearInterval(INBOX.timer);
  INBOX.timer = setInterval(() => { if (F.current === "inbox" && !document.hidden) loadInbox(); else clearInterval(INBOX.timer); }, 15000);
});
onState((s) => {
  const c = $("approvals-count");
  if (c) { c.hidden = !s.pending.length; c.textContent = s.pending.length; }
  if (F.current === "inbox") renderFilters();
});
addCommand("Inbox: what needs me", () => { INBOX.filter = "needs"; show("inbox"); });
