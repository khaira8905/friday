/* Friday panel — Phase 32: window controls and the roomy layout.
   Maximise / Restore buttons by the kill switch, double-click the title bar, Win+Up / Win+Down, F11 full screen
   (header hidden for a focus view), native edge resizing for the frameless window, compact mode, and in a maximised
   window a two-column layout: the current view plus a live side panel (task timeline, approvals, quick stats). */
"use strict";

function setWindowState(st) {
  document.body.classList.toggle("maxed", !!st.maxed);
  document.body.classList.toggle("full", !!st.full);
  $("max-btn").hidden = !!(st.maxed || st.full);
  $("restore-btn").hidden = !(st.maxed || st.full);
  $("side").hidden = !(st.maxed || st.full);
  if (!$("side").hidden) renderSide(F.state);
}
window.setWindowState = setWindowState;

async function winCall(fn, ...args) {
  const api = pyapi();
  if (!api || !api[fn]) return;
  setWindowState(await api[fn](...args));
}

$("max-btn").onclick = () => winCall("maximize");
$("restore-btn").onclick = () => winCall("restore");
$("top").addEventListener("dblclick", (e) => { if (!e.target.closest("button")) winCall("toggle_max"); });
document.addEventListener("keydown", (e) => {
  if (e.key === "F11") { e.preventDefault(); winCall("fullscreen"); }
  else if (e.metaKey && e.key === "ArrowUp") { e.preventDefault(); winCall("maximize"); }
  else if (e.metaKey && e.key === "ArrowDown") { e.preventDefault(); winCall("restore"); }
});
addCommand("Maximise the panel", () => winCall("maximize"), "Win+Up");
addCommand("Restore the panel size", () => winCall("restore"), "Win+Down");
addCommand("Full-screen focus view", () => winCall("fullscreen"), "F11");

/* ---- edges: start Windows' own resize loop (the window is frameless) ---- */
for (const edge of ["l", "r", "t", "b", "tl", "tr", "bl", "br"]) {
  const d = el("div", "edge e-" + edge);
  d.addEventListener("mousedown", (e) => { if (e.button === 0 && pyapi()) { e.preventDefault(); pyapi().start_resize(edge); } });
  document.body.append(d);
}

/* ---- compact mode ---- */
function setCompact(on) { document.body.classList.toggle("compact", !!on); }
$("compact-btn").onclick = () => { const on = !document.body.classList.contains("compact"); setCompact(on); setPref("ui.compact", on); };
addCommand("Compact mode on/off", () => $("compact-btn").click());
onState((s) => setCompact((s.prefs || {})["ui.compact"]));

/* ---- the live side panel (maximised / full screen) ---- */
function renderSide(s) {
  const side = $("side");
  if (side.hidden || !s) return;
  clear(side);
  const tl = el("div", "card"); tl.append(el("h3", "", s.busy ? "Working on: " + (s.task || "") : "Timeline"));
  if (!(s.steps || []).length) tl.append(el("p", "muted", s.busy ? "Starting…" : "Nothing running."));
  for (const st of (s.steps || []).slice(-12)) tl.append(el("p", "num", `${st.tool} · ${st.decision}`));
  const ap = el("div", "card"); ap.append(el("h3", "", "Approvals"));
  if (!(s.pending || []).length) ap.append(el("p", "muted", "Nothing is waiting for you."));
  for (const p of s.pending || []) {
    const row = el("div", "row");
    row.append(el("span", "grow", p.title), btn("Approve", () => api("/api/confirm", { id: p.id, decision: "approve" }), "primary"),
      btn("Reject", () => api("/api/confirm", { id: p.id, decision: "reject" })));
    ap.append(row);
  }
  const w = el("div", "card"); w.append(el("h3", "", "Today"));
  w.append(el("p", "num", new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) + " · " + (s.mode_label || "")));
  if ((s.usage || {}).total !== undefined) w.append(el("p", "muted", `Brain calls today: ${s.usage.total}`));
  side.append(tl, ap, w);
}
onState(renderSide);
window.addEventListener("pywebviewready", () => winCall("window_state"));
