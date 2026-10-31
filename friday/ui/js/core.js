/* Friday panel core: API, state polling, tabs, toasts, command palette, keyboard, theme, mini mode.
   Everything from the server is shown with textContent (never innerHTML), so page/mail text can't inject markup. */
"use strict";
const TOKEN = new URLSearchParams(location.search).get("t") || "";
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

/* ---- tabs ------------------------------------------------------------------------------------- */
function addTab(id, label, icon, onShow) { F.tabs.push({ id, label, icon, onShow }); }
function renderTabs() {
  const nav = clear($("tabs"));
  F.tabs.forEach((t, i) => {
    const b = el("button");
    b.setAttribute("role", "tab"); b.id = "tab-" + t.id; b.title = `${t.label} (Alt+${i + 1})`;
    b.setAttribute("aria-selected", String(t.id === F.current));
    b.append(el("span", "ico", t.icon), el("span", "lbl", t.label));
    if (t.id === "approvals") { const c = el("span", "count"); c.id = "approvals-count"; c.hidden = true; b.append(c); }
    b.onclick = () => show(t.id);
    nav.append(b);
  });
}
function show(id) {
  F.current = id;
  for (const t of F.tabs) {
    $("v-" + t.id).hidden = t.id !== id;
    const b = $("tab-" + t.id); if (b) b.setAttribute("aria-selected", String(t.id === id));
  }
  const tab = F.tabs.find((t) => t.id === id);
  if (tab && tab.onShow) tab.onShow();
  if (id === "chat") $("input").focus();
}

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
  const mood = s.paused ? "paused" : (s.pending.length || s.handoff) ? "attention" : s.busy ? "busy" : "";
  $("dot").className = "dot " + mood;
  $("mode-pill").textContent = s.mode_label || s.brain;
  $("status").textContent = s.paused ? "Paused" : s.busy ? "Working: " + s.task : "Ready";
  const c = $("approvals-count");
  if (c) { c.hidden = !s.pending.length; c.textContent = s.pending.length; }
  applyPrefs(s.prefs || {});
});

/* ---- theme & mini mode ---------------------------------------------------------------------------- */
let lastPrefs = "";
function applyPrefs(p) {
  const key = JSON.stringify(p);
  if (key === lastPrefs) return;
  lastPrefs = key;
  document.documentElement.dataset.theme = p["ui.theme"] || "dark";
  if (p["ui.accent"]) document.documentElement.style.setProperty("--accent", p["ui.accent"]);
  setMini(!!p["ui.mini"], false);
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
  const tabs = F.tabs.map((t, i) => ({ label: "Go to " + t.label, hint: "Alt+" + (i + 1), run: () => show(t.id) }));
  return tabs.concat(F.commands).filter((c) => !q || c.label.toLowerCase().includes(q));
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
  else if (e.altKey && /^[1-9]$/.test(e.key) && F.tabs[+e.key - 1]) { e.preventDefault(); show(F.tabs[+e.key - 1].id); }
  else if (e.altKey && e.key === "0" && F.tabs[9]) { e.preventDefault(); show(F.tabs[9].id); }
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
addCommand("Theme: dark", () => setPref("ui.theme", "dark"));
addCommand("Theme: light", () => setPref("ui.theme", "light"));
for (const [m, l] of [["claude", "Online: Claude"], ["gemini", "Online: Gemini"], ["local", "Local"], ["offline", "Offline"]])
  addCommand("Mode: " + l, () => setMode(m));
