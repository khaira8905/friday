/* Friday panel core: API, state polling, tabs, toasts, command palette, keyboard, theme, mini mode.
   Everything from the server is shown with textContent (never innerHTML), so page/mail text can't inject markup. */
"use strict";
/* Phase 38: the token comes from a <meta> tag only this page can read, never from the URL; the one-time ticket that
   opened the page is removed from the address bar and history at once. */
const TOKEN = (document.querySelector('meta[name="friday-token"]') || {}).content || "";
(() => {
  const p = new URLSearchParams(location.search);
  if (p.has("k") || p.has("t")) { p.delete("k"); p.delete("t"); const s = p.toString(); history.replaceState(null, "", location.pathname + (s ? "?" + s : "")); }
})();
const $ = (id) => document.getElementById(id);
const F = { state: {}, listeners: [], tabs: [], current: "chat", commands: [] };

async function api(path, body) {
  const opts = { headers: { "X-Friday-Token": TOKEN } };
  if (body !== undefined) { opts.method = "POST"; opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  const r = await fetch(path, opts);
  return r.json();
}
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = String(text);
  return e;
}
function btn(label, onclick, cls) { const b = el("button", cls || "", label); b.type = "button"; b.onclick = onclick; return b; }
function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); return node; }
function toast(text, bad) {
  const t = el("div", "toast" + (bad ? " bad" : ""), text);
  $("toasts").append(t);
  setTimeout(() => { t.style.opacity = "0"; t.style.transition = "opacity 200ms"; setTimeout(() => t.remove(), 220); }, 3800);
}
const pyapi = () => (window.pywebview && window.pywebview.api) || null;

/* ---- line icons (inline SVG, 16 px, 1.5 stroke; drawn for Friday) ------------------------------------ */
const ICONS = {
  home: "M3 11 12 4l9 7M5 10v10h14V10M10 20v-6h4v6", chat: "M4 5h16v11H9l-5 4z", approvals: "M5 12l4 4 10-10M4 4h16v16H4z",
  mode: "M12 3v4M12 17v4M3 12h4M17 12h4M12 8a4 4 0 1 1 0 8 4 4 0 0 1 0-8z", mail: "M3 6h18v12H3zM3 7l9 7 9-7",
  messages: "M4 4h12v9H8l-4 3zM10 16v2h7l3 3V9h-2", files: "M3 6h7l2 2h9v11H3z", memory: "M7 4h10v16H7zM10 8h4M10 12h4M10 16h4",
  history: "M12 7v5l3 2M4 12a8 8 0 1 0 2-5.3M4 4v3h3", inbox: "M4 13l2-8h12l2 8M4 13v6h16v-6M4 13h5l1 2h4l1-2h5",
  profile: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 20c1.5-4 4.5-5 8-5s6.5 1 8 5", general: "M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M14 4v4M8 10v4M16 16v4",
  notifications: "M6 9a6 6 0 1 1 12 0c0 6 2 7 2 7H4s2-1 2-7M10 20a2 2 0 0 0 4 0",
  focus: "M12 3a9 9 0 1 0 9 9M12 7a5 5 0 1 0 5 5M12 11a1 1 0 1 0 1 1M21 3l-9 9",
  amizone: "M2 9l10-5 10 5-10 5zM6 11v5c3 2 9 2 12 0v-5M22 9v6",
  routines: "M4 12a8 8 0 0 1 14-5l2-2v6h-6l2-2a5 5 0 1 0 1 6", logs: "M5 4h14v16H5zM8 8h8M8 12h8M8 16h5",
  settings: "M12 9a3 3 0 1 1 0 6 3 3 0 0 1 0-6zM12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1",
  design: "M12 3a9 9 0 1 0 0 18c1.4 0 2-.9 2-2 0-1.5-1-1.6-1-2.6 0-1 .8-1.4 2-1.4h2a4 4 0 0 0 4-4c0-4.4-4-8-9-8zM7.5 11h.01M10 7.5h.01M14.5 7.5h.01M17 11h.01",
  permissions: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z", guardian: "M14 6l4 4-8 8H6v-4zM12 8l4 4",
  palette: "M4 6h16M4 12h16M4 18h10", mini: "M4 8h16v8H4z", kill: "M6 6h12v12H6z", close: "M6 12h12",
  mic: "M12 3a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3zM5 11a7 7 0 0 0 14 0M12 18v3", send: "M4 12l16-8-6 16-2-7z",
  compact: "M4 7h16M4 12h16M4 17h16", max: "M5 5h14v14H5z", restore: "M8 8h11v11H8zM5 16V5h11",
  copy: "M9 9h11v11H9zM5 15V4h11", retry: "M4 12a8 8 0 1 0 2.5-5.8M4 4v4h4", speak: "M4 10v4h4l5 4V6l-5 4zM16 9a4 4 0 0 1 0 6M18.5 6.5a8 8 0 0 1 0 11",
  note: "M4 12h2M8 8v8M12 5v14M16 9v6M20 11v2", play: "M7 5l12 7-12 7z", pause: "M7 5h3v14H7zM14 5h3v14h-3z",
  spark: "M12 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2z", bell: "M6 9a6 6 0 1 1 12 0c0 6 2 7 2 7H4s2-1 2-7M10 20a2 2 0 0 0 4 0",
  check: "M5 12l4 4 10-10", clip: "M8 12l6-6a3 3 0 0 1 4 4l-8 8a5 5 0 0 1-7-7l7-7",
};
function icon(name, size = 16) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("width", size); svg.setAttribute("height", size);
  svg.setAttribute("fill", "none"); svg.setAttribute("stroke", "currentColor"); svg.setAttribute("stroke-width", "1.5");
  svg.setAttribute("stroke-linejoin", "round"); svg.setAttribute("stroke-linecap", "round"); svg.setAttribute("aria-hidden", "true");
  const p = document.createElementNS(ns, "path"); p.setAttribute("d", ICONS[name] || ICONS.chat); svg.append(p);
  return svg;
}
for (const [id, name] of [["mini-btn", "mini"], ["kill", "kill"], ["collapse", "close"], ["mic", "mic"], ["send", "send"],
  ["compact-btn", "compact"], ["max-btn", "max"], ["restore-btn", "restore"]]) {
  const b = $(id); if (b) { clear(b); b.append(icon(name)); }
}
/* motion is allowed: the window is visible and neither Windows nor the design editor asks for less of it */
const motionOn = () => !document.hidden && document.documentElement.dataset.motion !== "reduce" &&
  !matchMedia("(prefers-reduced-motion: reduce)").matches;
/* an empty state says what the place is for and offers one clear next step */
function empty(iconName, title, hint, actionLabel, action) {
  const box = el("div", "empty"), ico = el("span", "ico");
  ico.append(icon(iconName, 22)); box.append(ico, el("b", "", title), el("p", "", hint));
  if (actionLabel) box.append(btn(actionLabel, action, "primary"));
  return box;
}
/* numbers tick to their new value instead of jumping */
function tick(node, value, suffix = "") {
  const to = Number(value), from = Number(node.dataset.v || to);
  node.dataset.v = to;
  if (!isFinite(to) || from === to || !motionOn()) { node.textContent = value + suffix; return; }
  const t0 = performance.now(), dec = String(value).includes(".") ? 1 : 0;
  const step = (t) => { const k = Math.min(1, (t - t0) / 420); node.textContent = (from + (to - from) * k).toFixed(dec) + suffix; if (k < 1) requestAnimationFrame(step); };
  requestAnimationFrame(step);
}

/* ---- navigation (Phase 47): five screens in the sidebar; everything else is a section inside Settings ---------- */
const PRIMARY = ["home", "chat", "inbox", "amizone", "settings"];
const SECTIONS = [   /* id, label, group, extra search words */
  ["profile", "Profile & persona", "You", "name college preferences soul tone language persona"],
  ["general", "General", "You", "theme orb voice dictation heartbeat screen memory skills hotkeys browser startup trusted telegram gmail accounts"],
  ["design", "Appearance", "You", "theme colours light dark font density motion"],
  ["permissions", "Permissions", "Safety", "auto ask off pin policy rules"],
  ["mode", "Models & usage", "Brain", "claude gemini local offline ollama ram usage calls power profile eco balanced performance heat battery orb still"],
  ["messages", "Contacts", "People", "whatsapp telegram email contacts recent sends"],
  ["mail", "Mail", "People", "gmail search draft compose reply"],
  ["memory", "Memory", "Data", "memories quarantine notes"],
  ["routines", "Routines & schedules", "Automation", "record replay schedule"],
  ["focus", "Focus", "Automation", "dnd study sleep pomodoro block sites"],
  ["files", "Files", "Data", "undo zones folders"],
  ["notifications", "Notifications", "Data", "alerts held told"],
  ["history", "History", "Data", "commands favourites"],
  ["logs", "Logs", "Data", "audit latency escalations"],
  ["guardian", "Ask guardian", "Help", "claude code change friday"],
];
const isSection = (id) => SECTIONS.some((s) => s[0] === id);
function addTab(id, label, _legacyIcon, onShow) {
  const old = F.tabs.find((t) => t.id === id);
  if (old) { old.label = label; old.onShow = onShow; return; }
  F.tabs.push({ id, label, onShow });
}
function renderTabs() {
  const nav = clear($("tabs"));
  PRIMARY.forEach((id, i) => {
    const t = F.tabs.find((x) => x.id === id) || { id, label: id };
    const b = el("button");
    b.setAttribute("role", "tab"); b.id = "tab-" + id; b.title = `${t.label} (Alt+${i + 1})`;
    b.append(icon(id), el("span", "lbl", t.label));
    if (id === "inbox") { const c = el("span", "count"); c.id = "approvals-count"; c.hidden = true; b.append(c); }
    b.onclick = () => show(id === "settings" ? (F.section || "general") : id);
    nav.append(b);
  });
  markNav();
}
function markNav() {
  const top = isSection(F.current) ? "settings" : F.current;
  for (const id of PRIMARY) { const b = $("tab-" + id); if (b) b.setAttribute("aria-selected", String(id === top)); }
}
function renderSections(q = "") {
  const box = clear($("settings-sections")), words = q.toLowerCase().split(/\s+/).filter(Boolean);
  let group = "";
  for (const [id, label, g, extra] of SECTIONS) {
    const hay = (label + " " + g + " " + extra).toLowerCase();
    if (words.length && !words.every((w) => hay.includes(w))) continue;
    if (g !== group) { box.append(el("div", "group", g)); group = g; }
    const b = btn(label, () => show(id));
    b.prepend(icon(id), document.createTextNode(" ")); b.setAttribute("aria-current", String(id === F.current));
    box.append(b);
  }
  if (!box.children.length) box.append(el("p", "secondary", "No setting matches that."));
}
function show(id) {
  if (id === "approvals") id = "inbox";
  if (id === "settings") id = F.section || "general";
  const section = isSection(id);
  F.current = id;
  if (section) F.section = id;
  for (const p of PRIMARY) { const v = $("v-" + p); if (v) v.hidden = p !== (section ? "settings" : id); }
  for (const [s] of SECTIONS) { const v = $("v-" + s); if (v) v.hidden = s !== id; }
  markNav();
  if (section) renderSections($("settings-q").value);
  const tab = F.tabs.find((t) => t.id === id);
  $("screen-title").textContent = section ? "Settings" : (tab ? tab.label : id);
  clear($("screen-action"));
  if (tab && tab.onShow) tab.onShow();
  if (id === "chat") $("input").focus();
}
$("settings-q").addEventListener("input", () => renderSections($("settings-q").value));
$("settings-q").addEventListener("keydown", (e) => {
  if (e.key !== "Enter") return;
  const first = $("settings-sections").querySelector("button"); if (first) first.click();
});

/* ---- state polling -------------------------------------------------------------------------------- */
function onState(fn) { F.listeners.push(fn); }
async function poll() {
  try {
    const s = await api("/api/state");
    F.state = s;
    for (const fn of F.listeners) { try { fn(s); } catch (e) { console.error(e); } }
  } catch (e) { $("status").textContent = "Friday is not reachable."; }
}
(function loop() { poll().finally(() => setTimeout(loop, document.hidden ? 4000 : 900)); })();

onState((s) => {
  document.body.classList.remove("loading");          /* first real state: the skeleton stops breathing */
  const mood = s.paused ? "paused" : (s.pending.length || s.handoff) ? "attention" : s.busy ? "busy" : "";
  $("dot").className = "dot " + mood;
  $("mode-pill").textContent = s.mode_label || s.brain;
  const c = $("approvals-count");
  if (c) { c.hidden = !s.pending.length; c.textContent = s.pending.length; }
  applyPrefs(s.prefs || {});
  if (s.theme) applyTheme(s.theme);
});

/* ---- open requests (2026-11-06): the orb/tray/hotkey/Telegram reuse this window instead of opening another ---- */
let lastOpenSeq = null;
function applyOpenRequest(r) {
  if (!r) return;
  const first = lastOpenSeq === null;
  if (r.seq === lastOpenSeq) return;
  lastOpenSeq = r.seq;
  if (first && r.age > 15) return;                    /* an old request from before this page loaded */
  if (r.tab === "palette") openPalette();
  else if (r.tab) show(r.tab === "approvals" ? "inbox" : r.tab);
  if (r.focus && !pyapi()) {                           /* a browser tab: ask to come forward, flash the title */
    try { window.focus(); } catch (e) { /* the browser may refuse */ }
    if (document.hidden) {
      const title = document.title; let n = 0;
      const t = setInterval(() => { document.title = n++ % 2 ? title : "● Friday"; if (n > 8 || !document.hidden) { clearInterval(t); document.title = title; } }, 700);
    }
  }
}
onState((s) => applyOpenRequest(s.open_request));

/* ---- theme & mini mode ---------------------------------------------------------------------------- */
let lastPrefs = "";
function applyPrefs(p) {
  const key = JSON.stringify(p);
  if (key === lastPrefs) return;
  lastPrefs = key;
  document.documentElement.dataset.theme = p["ui.theme"] || "solar";
  setMini(!!p["ui.mini"], false);
}
let lastTheme = "";
function applyTheme(t) {   /* the same palette recolours the orb (server side) and the panel */
  const key = JSON.stringify(t); if (key === lastTheme) return; lastTheme = key;
  const r = document.documentElement.style;
  for (const [k, v] of Object.entries({ bg: t.bg, surface: t.surface || t.panel, raised: t.raised || t.surface, hover: t.hover || t.line,
    border: t.border || t.line, text: t.text, "text-2": t.text2 || t.muted, "text-3": t.text3 || t.muted, accent: t.accent,
    "on-accent": t.on_accent, ok: t.ok, warn: t.warn, bad: t.bad })) if (v) r.setProperty("--" + k, v);
  document.documentElement.dataset.mode = t.mode || "dark";      // Phase 33: light themes
}
function setMini(on, save = true) {
  document.body.classList.toggle("mini", on);
  if (pyapi()) pyapi().set_mini(on);
  if (on) show("chat");
  if (save) api("/api/prefs", { key: "ui.mini", value: on });
}
async function setPref(key, value) {
  const r = await api("/api/prefs", { key, value });
  if (!r.ok) toast(r.error || "Couldn't save", true);
  return r;
}

/* ---- command palette ------------------------------------------------------------------------------- */
function addCommand(label, run, hint) { F.commands.push({ label, run, hint: hint || "" }); }
let palSel = 0;
function openPalette() {
  $("palette").hidden = false; $("palette-input").value = ""; palSel = 0; renderPalette(); $("palette-input").focus();
}
function closePalette() { $("palette").hidden = true; }
function paletteItems() {
  const q = $("palette-input").value.toLowerCase().trim();
  const tabs = PRIMARY.map((id, i) => ({ label: "Go to " + ((F.tabs.find((t) => t.id === id) || {}).label || id), hint: "Alt+" + (i + 1), run: () => show(id) }))
    .concat(SECTIONS.map(([id, label]) => ({ label: "Settings: " + label, hint: "", run: () => show(id) })));
  const quick = q.length >= 2 ? (F.quick || []) : [];
  return tabs.concat(F.commands).filter((c) => !q || c.label.toLowerCase().includes(q)).concat(quick);
}
function renderPalette() {
  const list = clear($("palette-list"));
  paletteItems().forEach((c, i) => {
    const li = el("li", i === palSel ? "sel" : "");
    li.append(el("span", "", c.label), el("small", "", c.hint));
    li.onclick = () => { closePalette(); c.run(); };
    list.append(li);
  });
}
$("palette-input").addEventListener("input", () => { palSel = 0; renderPalette(); });
$("palette-input").addEventListener("keydown", (e) => {
  const items = paletteItems();
  if (e.key === "ArrowDown") { palSel = Math.min(palSel + 1, items.length - 1); renderPalette(); e.preventDefault(); }
  if (e.key === "ArrowUp") { palSel = Math.max(palSel - 1, 0); renderPalette(); e.preventDefault(); }
  if (e.key === "Enter" && items[palSel]) { closePalette(); items[palSel].run(); }
});
$("palette").addEventListener("click", (e) => { if (e.target === $("palette")) closePalette(); });

/* ---- keyboard --------------------------------------------------------------------------------------- */
document.addEventListener("keydown", (e) => {
  if (e.ctrlKey && e.key.toLowerCase() === "k") { e.preventDefault(); $("palette").hidden ? openPalette() : closePalette(); }
  else if (e.key === "Escape") { if (!$("palette").hidden) closePalette(); else if (pyapi()) pyapi().collapse(); }
  else if (e.altKey && /^[1-5]$/.test(e.key)) { e.preventDefault(); show(PRIMARY[+e.key - 1]); }
});

/* ---- header buttons and basic commands ---------------------------------------------------------- */
async function control(cmd, arg) { const r = await api("/api/control", { cmd, arg: arg || "" }); if (r.reply) toast(r.reply); poll(); }
async function setMode(mode) { const r = await api("/api/mode", { mode }); toast(r.reply, !r.ok); poll(); }
$("kill").onclick = () => control("kill");
$("collapse").onclick = () => (pyapi() ? pyapi().collapse() : null);
$("palette-btn").onclick = openPalette;
$("mini-btn").onclick = () => setMini(!document.body.classList.contains("mini"));
$("mode-pill").onclick = () => show("mode");
addCommand("Pause / resume", () => control(F.state.paused ? "resume" : "pause"));
addCommand("Kill switch: stop everything", () => control("kill"), "Ctrl+Shift+F12");
addCommand("Mini mode on/off", () => setMini(!document.body.classList.contains("mini")));
for (const t of ["graphite", "paper", "neon", "solar", "magma", "toxic", "nebula", "arctic", "bloodmoon", "holo", "monochrome", "arc", "crimson", "emerald",
  "amber", "violet", "ice", "mono"]) addCommand("Theme: " + t, () => setPref("ui.theme", t));
for (const [m, l] of [["claude", "Online: Claude"], ["gemini", "Online: Gemini"], ["local", "Local"], ["offline", "Offline"]])
  addCommand("Mode: " + l, () => setMode(m));
