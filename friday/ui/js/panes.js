/* Panes: Mode & resources, Mail, Messages (contacts editor). */
"use strict";

/* ---- Mode & resources ---------------------------------------------------------------------------- */
const MODES = [["claude", "Online: Claude", "Your Claude Pro plan"], ["gemini", "Online: Gemini", "Free tier; no personal data"],
               ["local", "Local", "On this laptop (Ollama)"], ["offline", "Offline", "No internet at all"]];
function renderModes(current) {
  const box = $("modes");
  if (box.children.length === MODES.length) {        /* update in place: a rebuild every 2 s ate clicks mid-press */
    [...box.children].forEach((b, i) => b.setAttribute("aria-checked", String(MODES[i][0] === current)));
    const h = MODES.find((m) => m[0] === current);
    $("mode-note").textContent = h ? h[2] + ". Only you can switch modes." : "";
    return;
  }
  clear(box);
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
  renderLocalModels(r);
  if (document.activeElement !== $("ctx")) $("ctx").value = r.ctx;
  $("model-name").textContent = "Model: " + r.model + ". It loads only if free RAM ≥ budget + 1.5 GB (Qwen: 7.5 GB free), "
    + "unloads after 2 idle minutes, and Ollama itself stops after 5. " + (r.ollama === "stopped" ? "Ollama is stopped now." : "Ollama is running.");
  const u = clear($("usage"));
  const entries = Object.entries(r.usage || {});
  if (!entries.length) u.append(el("span", "muted", "No brain calls yet today."));
  for (const [model, n] of entries) u.append(el("span", "tag", `${model}: ${n}`));
}
$("budget").addEventListener("input", () => { $("budget-val").textContent = $("budget").value; });
/* Phase 37: Local: light (default) / tiny / Qwen (heavy), the context size, and models on disk with Remove */
function renderLocalModels(r) {
  const sel = $("local-model");
  if (document.activeElement === sel) return;
  const key = JSON.stringify(r.local_models) + r.model;
  if (sel.dataset.key === key) return;
  sel.dataset.key = key; clear(sel);
  for (const m of r.local_models || []) {
    const o = el("option", "", `${m.label} (${m.model}${m.heavy ? ", heavy: needs 7.5 GB free" : m.kind === "light" ? ", default" : ""})`);
    o.value = m.kind; o.selected = m.model === r.model; sel.append(o);
  }
}
$("local-model").addEventListener("change", async () => {
  const r = await api("/api/mode", { mode: "local " + $("local-model").value });
  toast(r.reply || "");
  $("local-model").dataset.key = ""; refreshResources(); loadModels();
});
$("ctx").addEventListener("change", async () => {
  const r = await setPref("local.ctx", +$("ctx").value);
  if (r.ok) toast("Context set to " + r.value + " tokens (used for the next local reply)");
});
async function loadModels(start = false) {
  const d = await api("/api/local/models" + (start ? "?start=1" : ""));
  const ul = clear($("models-list"));
  $("models-total").textContent = d.running ? d.total_gb + " GB" : "";
  $("models-note").textContent = d.running ? "Removing asks you first. You can download a model again later." : "";
  if (!d.running) {
    ul.append(el("li", "muted", "Ollama is stopped, so the list isn't available. "),
      btn("Show models (starts Ollama for 5 minutes)", () => loadModels(true)));
    return;
  }
  for (const m of d.models) {
    const li = el("li", "row");
    li.append(el("b", "", m.name), el("span", "muted grow", [m.label, m.params, m.quant, m.loaded ? "loaded now" : ""].filter(Boolean).join(" · ")),
      el("span", "num", m.size_gb + " GB"));
    const rm = btn("Remove…", async () => { const r = await tool("local_model_remove", { name: m.name }); if (!r.pending) toast(r.text || r.error); loadModels(); });
    if (m.current) { rm.disabled = true; rm.title = "In use by local mode"; }
    li.append(rm); ul.append(li);
  }
}
$("budget").addEventListener("change", async () => {
  const r = await setPref("local.ram_budget_gb", +$("budget").value);
  if (r.ok) toast("RAM budget set to " + r.value + " GB");
});
addTab("mode", "Mode", "🧠", () => {
  refreshResources(); loadModels(); clearInterval(resTimer);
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
