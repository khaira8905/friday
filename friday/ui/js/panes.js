/* Panes: Mode & resources, Mail, Messages (contacts editor). */
"use strict";

/* ---- Mode & resources ---------------------------------------------------------------------------- */
const MODES = [["claude", "Online: Claude", "Your Claude Pro plan"], ["gemini", "Online: Gemini", "Free tier; no personal data"],
               ["local", "Local", "On this laptop (Ollama)"], ["offline", "Offline", "No internet at all"]];
function renderModes(current) {
  const box = clear($("modes"));
  for (const [key, label, hint] of MODES) {
    const b = btn(label, () => setMode(key));
    b.setAttribute("role", "radio"); b.setAttribute("aria-checked", String(current === key)); b.title = hint;
    box.append(b);
  }
  const hint = MODES.find((m) => m[0] === current);
  $("mode-note").textContent = hint ? hint[2] + ". Only you can switch modes." : "";
}
let resTimer = null;
async function refreshResources() {
  const r = await api("/api/resources");
  renderModes(r.mode);
  const total = r.total_gb * 1024 || 1;
  const set = (id, val, max, label) => { $("m-" + id).style.width = Math.min(100, (val / max) * 100) + "%"; $("t-" + id).textContent = label; };
  set("friday", r.friday.ram_mb, 600, r.friday.ram_mb + " MB");
  set("local", r.local_model_mb, (r.budget_gb || 4) * 1024, r.local_model_mb ? r.local_model_mb + " MB" : "not loaded");
  set("free", r.free_gb * 1024, total, r.free_gb + " / " + r.total_gb + " GB");
  set("cpu", r.friday.cpu, 100, r.friday.cpu + " %");
  if (document.activeElement !== $("budget")) { $("budget").value = r.budget_gb; $("budget-val").textContent = r.budget_gb; }
  if (document.activeElement !== $("local-model")) $("local-model").value = r.model === "qwen3:8b" ? "strong" : "light";
  $("model-name").textContent = "Model: " + r.model + ". Friday refuses to load it unless free RAM ≥ budget + 1.5 GB; it unloads after 3 idle minutes.";
  const u = clear($("usage"));
  const entries = Object.entries(r.usage || {});
  if (!entries.length) u.append(el("span", "muted", "No brain calls yet today."));
  for (const [model, n] of entries) u.append(el("span", "tag", `${model}: ${n}`));
}
$("budget").addEventListener("input", () => { $("budget-val").textContent = $("budget").value; });
$("local-model").addEventListener("change", async () => {
  const model = { light: "lfm3:1.7b", strong: "qwen3:8b" }[$("local-model").value];
  const r = await setPref("local.model", model);
  if (r.ok) toast("Local model: " + model + (F.state.mode === "local" ? "" : " (used when you pick Local)"));
  refreshResources();
});
$("budget").addEventListener("change", async () => {
  const r = await setPref("local.ram_budget_gb", +$("budget").value);
  if (r.ok) toast("RAM budget set to " + r.value + " GB");
});
addTab("mode", "Mode", "🧠", () => {
  refreshResources(); clearInterval(resTimer);
  resTimer = setInterval(() => { if (F.current === "mode" && !document.hidden) refreshResources(); else clearInterval(resTimer); }, 2000);
});

/* ---- Mail ------------------------------------------------------------------------------------------ */
async function tool(name, args) {
  const r = await api("/api/tool", { name, args: args || {} });
  if (r.pending) toast(r.text);
  return r;
}
async function mailRun(name, args) {
  $("mail-out").textContent = "Working…";
  const r = await tool(name, args);
  $("mail-out").textContent = r.text || r.error || "";
}
const mailAccount = () => ($("mail-account").value === "both" ? "" : $("mail-account").value);
async function loadMailAccounts() {
  const r = await api("/api/gmail/accounts?unread=1");
  const sel = $("mail-account"), keep = sel.value;
  clear(sel).append(Object.assign(el("option", "", "Both"), { value: "both" }));
  const counts = [];
  for (const a of r.accounts) {
    sel.append(Object.assign(el("option", "", `${a.label} (${a.email || "?"})`), { value: a.label }));
    counts.push(`${a.label}: ${a.unread === null ? "?" : a.unread} unread`);
  }
  sel.value = [...sel.options].some((o) => o.value === keep) ? keep : "both";
  $("mail-unread").textContent = r.accounts.length ? counts.join(" · ") : "No Gmail account connected (Settings → Add account).";
}
$("mail-summary").onclick = () => mailRun("gmail_summary", { account: mailAccount() });
$("mail-search").onclick = () => mailRun("gmail_search", { query: $("mail-q").value || "is:unread", account: mailAccount() });
$("mail-q").addEventListener("keydown", (e) => { if (e.key === "Enter") $("mail-search").click(); });
function mailArgs() {
  const a = { to: $("mail-to").value.trim(), subject: $("mail-subject").value.trim(), body: $("mail-body").value };
  const reply = $("mail-reply").value.trim(); if (reply) a.reply_to_message_id = reply;
  if (mailAccount()) a.account = mailAccount();   // replies still go out from the receiving account
  return a;
}
$("mail-draft").onclick = async () => { const r = await tool("gmail_draft", mailArgs()); toast(r.text || r.error, !r.ok); };
$("mail-send").onclick = async () => { const r = await tool("gmail_send", mailArgs()); if (!r.pending) toast(r.text || r.error, !r.ok); };
addTab("mail", "Mail", "✉️", loadMailAccounts);
addCommand("Mail: inbox summary", () => { show("mail"); $("mail-summary").click(); });

/* ---- Messages ---------------------------------------------------------------------------------------- */
let contactsData = [];
async function loadMessages() {
  const s = await api("/api/messages/recent");
  const box = clear($("sends"));
  if (!s.sends.length) box.append(el("p", "muted", "No messages sent yet."));
  for (const m of s.sends.slice(0, 20)) {
    const a = m.args || {};
    const row = el("div", "list-item");
    row.append(el("div", "", `${m.tool.replace("_send", "").replace("send_", "")} → ${a.contact || a.to || ""}: ${a.text || a.body || ""}`),
      el("span", "tag", m.decision), el("small", "muted", m.time.slice(5, 16).replace("T", " ")));
    box.append(row);
  }
  contactsData = (await api("/api/contacts")).contacts;
  renderContacts();
}
function renderContacts() {
  const box = clear($("contacts"));
  const head = el("div", "grid-form muted");
  for (const h of ["Name", "Nicknames", "WhatsApp name", "Telegram @", "Email", "From account", ""]) head.append(el("small", "", h));
  box.append(head);
  contactsData.forEach((c, i) => {
    const row = el("div", "grid-form");
    for (const f of ["name", "nicknames", "whatsapp", "telegram", "email", "email_account"]) {
      const inp = el("input"); inp.value = Array.isArray(c[f]) ? c[f].join(", ") : (c[f] || ""); inp.dataset.f = f;
      inp.oninput = () => { c[f] = f === "nicknames" ? inp.value.split(",").map((x) => x.trim()).filter(Boolean) : inp.value; };
      row.append(inp);
    }
    row.append(btn("✕", () => { contactsData.splice(i, 1); renderContacts(); }, "icon danger"));
    box.append(row);
  });
}
$("contact-add").onclick = () => { contactsData.push({ name: "", nicknames: [] }); renderContacts(); };
$("contacts-save").onclick = async () => {
  const r = await api("/api/contacts", { contacts: contactsData.filter((c) => (c.name || "").trim()) });
  toast(r.ok ? "Contacts saved" : r.error, !r.ok);
  if (r.ok) { contactsData = r.contacts; renderContacts(); }
};
addTab("messages", "Messages", "📨", loadMessages);
