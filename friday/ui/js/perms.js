/* Friday panel — Phase 26: Auto / Ask / Off per action, per-contact / per-account / per-site overrides, the hourly
   cap, and the "Sending… Undo" toast for messages Friday sends automatically. Saving needs the PIN and goes through
   the panel process to the one-shot policy helper; this page never writes the policy itself. */
"use strict";

const PERM_CHOICES = [["auto", "Auto"], ["ask", "Ask"], ["off", "Off"]];
let permDraft = null;

function permSelect(value, onchange) {
  const s = el("select", "auto-w");
  for (const [v, l] of PERM_CHOICES) { const o = el("option", "", l); o.value = v; o.selected = v === value; s.append(o); }
  s.onchange = () => onchange(s.value);
  return s;
}

function overrideCard(title, hint, section, names) {
  const card = el("div", "card");
  card.append(el("h3", "", title), el("p", "muted", hint));
  const items = permDraft[section];
  for (const [k, v] of Object.entries(items)) {
    const row = el("div", "row");
    row.append(el("span", "grow", k), permSelect(v, (nv) => { items[k] = nv; }),
      btn("Remove", () => { delete items[k]; renderPerms(); }));
    card.append(row);
  }
  const input = el("input"); input.placeholder = section === "sites" ? "e.g. amizone.net" : "name";
  if (names && names.length) {
    const dl = el("datalist"); dl.id = "dl-" + section;
    for (const n of names) { const o = el("option"); o.value = n; dl.append(o); }
    card.append(dl); input.setAttribute("list", dl.id);
  }
  card.append(el("div", "row"), btn("Add", () => {
    const k = input.value.trim().toLowerCase() && input.value.trim();
    if (k) { items[k] = "ask"; renderPerms(); }
  }));
  card.lastChild.previousSibling.append(input);
  return card;
}

function renderPerms() {
  const p = permDraft, box = clear($("perm-table"));
  const cap = el("div", "card");
  cap.append(el("h3", "", "Limits"),
    el("p", "", `Automatic messages this hour: ${p.cap.used} of ${p.cap.limit}. WhatsApp: at most ${p.whatsapp_daily} a day.`));
  if (p.cap.paused) {
    cap.append(el("p", "warn", "The hourly limit was reached, so every message asks again."),
      btn("Allow automatic messages again", async () => { await api("/api/permissions/reset-cap", {}); loadPerms(); }, "primary"));
  }
  const acts = el("div", "card");
  acts.append(el("h3", "", "Actions"),
    el("p", "muted", "Auto only applies when you ask directly (orb, panel or your own Telegram messages). If a web page, " +
      "email, file or message Friday read leads to an action, Friday always asks."));
  for (const a of p.actions) {
    const row = el("div", "row");
    row.append(el("span", "grow", a.label), permSelect(a.value, (v) => { a.value = v; }));
    acts.append(row);
  }
  const fixed = el("div", "card");
  fixed.append(el("h3", "", "Fixed (not editable)"));
  for (const f of p.fixed) fixed.append(el("p", "muted", "— " + f));
  const pin = el("input"); pin.type = "password"; pin.inputMode = "numeric"; pin.maxLength = 4; pin.placeholder = "PIN";
  const save = el("div", "row");
  save.append(pin, btn("Save with PIN", async () => {
    if (!pyapi()) { toast("Open the panel from the orb to change permissions.", true); return; }
    const body = { hourly_auto_cap: p.cap.limit, actions: {}, contacts: p.contacts, accounts: p.accounts, sites: p.sites };
    for (const a of p.actions) body.actions[a.key] = a.value;
    const r = await pyapi().permissions_write(pin.value, body);
    pin.value = "";
    toast(r.ok ? "Permissions saved" : r.error, !r.ok);
    if (r.ok) loadPerms();
  }, "primary"));
  box.append(cap, acts,
    overrideCard("Per contact", "For example: WhatsApp to Ansh = Auto.", "contacts", p.contact_names),
    overrideCard("Per email account", "For example: email from academic = Ask.", "accounts", p.account_labels),
    overrideCard("Per site", "Forms and new pages on a site, for example amizone.net = Ask.", "sites", []),
    fixed, save);
}

async function loadPerms() {
  permDraft = await api("/api/permissions");
  renderPerms();
}

/* ---- "Sending… Undo" toasts ---- */
const sendingShown = new Set();
onState((s) => {
  for (const m of s.sending || []) {
    if (sendingShown.has(m.id)) continue;
    sendingShown.add(m.id);
    const t = el("div", "toast sending");
    t.append(el("span", "", `Sending to ${m.to}… ` + (m.text ? `“${String(m.text).slice(0, 120)}” ` : "")), btn("Undo", async () => {
      const r = await api("/api/sending/undo", { id: m.id });
      t.remove(); toast(r.ok ? "Not sent." : "Too late: it was already sent.", !r.ok);
    }, "primary"));
    $("toasts").append(t);
    setTimeout(() => t.remove(), Math.max(1000, (m.until * 1000) - Date.now() + 500));
  }
});
