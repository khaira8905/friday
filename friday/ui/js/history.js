/* Friday panel — Phase 30: command history with favourites (one click re-runs), the notification centre, opening a
   tab from the orb's quick-action ring, and the remaining settings editors (voice, Amizone alerts, trusted domains,
   routines) so nothing needs a file opened by hand. */
"use strict";

/* ---- open the tab the orb ring asked for ---- */
onState((s) => {
  const want = (s.prefs || {})["ui.tab"];
  if (want && F.tabs.some((t) => t.id === want)) { show(want); setPref("ui.tab", ""); }
});

/* ---- History ---- */
async function loadHistory() {
  const d = await api("/api/history");
  const box = clear($("history-body"));
  const run = async (text) => { await api("/api/history/run", { text }); toast("Sent: " + text); show("chat"); };
  const row = (text, fav) => {
    const r = el("div", "row list-item");
    r.append(el("span", "grow", text), btn("Run", () => run(text), "primary"),
      btn(fav ? "★" : "☆", async () => { await api("/api/history/fav", { text, on: !fav }); loadHistory(); }));
    return r;
  };
  const favs = el("div", "card"); favs.append(el("h3", "", "Favourites"));
  if (!d.favourites.length) favs.append(el("p", "muted", "Star a command below to keep it here."));
  for (const f of d.favourites) favs.append(row(f, true));
  const hist = el("div", "card"); hist.append(el("h3", "", "Recent commands"));
  if (!d.history.length) hist.append(el("p", "muted", "Nothing yet."));
  for (const h of d.history.slice(0, 60)) hist.append(row(h.text, d.favourites.includes(h.text)));
  box.append(favs, hist);
}
addTab("history", "History", "", loadHistory);

/* ---- Notifications ---- */
async function loadNotes() {
  const q = $("notes-q").value || "", kind = $("notes-kind").value || "", held = $("notes-held").checked ? "1" : "";
  const d = await api(`/api/notifications?q=${encodeURIComponent(q)}&kind=${encodeURIComponent(kind)}&held=${held}`);
  const sel = $("notes-kind"), cur = sel.value;
  clear(sel).append(Object.assign(el("option", "", "All kinds"), { value: "" }));
  for (const k of d.kinds) { const o = el("option", "", k); o.value = k; o.selected = k === cur; sel.append(o); }
  const box = clear($("notes-list"));
  if (!d.items.length) box.append(el("p", "muted", "Nothing here."));
  for (const n of d.items) {
    const r = el("div", "rec");
    r.append(el("span", "muted num", new Date(n.t * 1000).toLocaleString()), el("b", "", n.title),
      el("span", "tag", n.held ? "held" : (n.kind || "info")), el("span", "", n.text));
    box.append(r);
  }
}
addTab("notifications", "Notifications", "", loadNotes);
let notesT = null;
$("notes-q").addEventListener("input", () => { clearTimeout(notesT); notesT = setTimeout(loadNotes, 250); });
$("notes-kind").onchange = loadNotes; $("notes-held").onchange = loadNotes;
$("notes-clear").onclick = async () => { await api("/api/notifications/clear", {}); loadNotes(); };

/* ---- more settings (called from loadSettings) ---- */
async function moreSettings(p) {
  const out = [];
  const voice = el("div", "card"); voice.append(el("h3", "", "Speech"));
  const vs = (await api("/api/voices")).voices;
  voice.append(field("Voice", select([["", "Windows default"], ...vs.map((v) => [v, v])], p["voice.tts_voice"] || "",
    (v) => setPref("voice.tts_voice", v))));
  voice.append(slider("voice.rate", "Speed", 100, 300, 5, 185, p));
  voice.append(el("p", "muted", "Wake word: not available. Friday listens only while you hold push-to-talk " +
    "(an always-on microphone and wake-word model would break the RAM budget and keep the mic open)."));
  const amz = el("div", "card"); amz.append(el("h3", "", "Amizone alerts"));
  amz.append(slider("amizone.sync_hours", "Sync every (hours)", 1, 24, 1, 3, p),
    slider("amizone.warn_percent", "Warning below (%)", 50, 100, 1, 80, p),
    slider("amizone.danger_percent", "Danger below (%)", 50, 100, 1, 75, p));
  const off = el("input"); off.value = (p["amizone.alert_offsets_h"] || [72, 24, 3]).join(", ");
  off.onchange = () => setPref("amizone.alert_offsets_h", off.value);
  amz.append(field("Remind before a deadline (hours)", off));
  const tr = el("div", "card"); tr.append(el("h3", "", "Trusted sites (open without asking)"));
  const doms = (await api("/api/trusted")).domains;
  for (const [d, why] of Object.entries(doms)) {
    const r = el("div", "row"); r.append(el("span", "grow", d), el("span", "muted", why),
      btn("Remove", async () => { await api("/api/trusted", { remove: d }); loadSettings(); }));
    tr.append(r);
  }
  const nd = el("input"); nd.placeholder = "example.com";
  const addr = el("div", "row"); addr.append(nd, btn("Add", async () => {
    const r = await api("/api/trusted", { add: nd.value }); toast(r.ok ? "Added" : r.error, !r.ok); loadSettings();
  }));
  tr.append(addr);
  const ro = el("div", "card"); ro.append(el("h3", "", "Edit a routine"));
  const names = ((await api("/api/routines")).routines || []).map((r) => r.name);
  const ta = el("textarea"); ta.rows = 10; ta.spellcheck = false;
  let cur = "";
  ro.append(field("Routine", select([["", "Choose…"], ...names.map((n) => [n, n])], "", async (v) => {
    cur = v; ta.value = v ? (await api("/api/routines/text?name=" + encodeURIComponent(v))).text || "" : "";
  })), ta, btn("Save routine", async () => {
    if (!cur) return; const r = await api("/api/routines/save", { name: cur, text: ta.value }); toast(r.ok ? "Saved" : r.error, !r.ok);
  }, "primary"));
  out.push(voice, amz, tr, ro);
  return out;
}

/* ---- round 7: system alerts show as a toast (they no longer go into the chat thread) ---- */
let lastNotice = null;
onState((s) => {
  const n = s.notice;
  if (!n) return;
  if (lastNotice === null) { lastNotice = n.t; return; }          // don't replay old ones when the panel opens
  if (n.t > lastNotice) { lastNotice = n.t; toast(`${n.title}: ${n.text}`.slice(0, 220)); }
});

/* ---- Phase 35: undo for settings and theme edits ---- */
async function undoSetting() {
  const r = await api("/api/prefs/undo", {});
  toast(r.ok ? `Undid the change to ${r.key} (${r.left} more to undo)` : "Nothing to undo.", !r.ok);
  if (r.ok && F.current === "design") loadDesign();
  if (r.ok && F.current === "settings") loadSettings();
}
addCommand("Undo last setting / theme change", undoSetting, "Ctrl+Z");
document.addEventListener("keydown", (e) => {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test((document.activeElement || {}).tagName || "");
  if (e.ctrlKey && !e.shiftKey && e.key.toLowerCase() === "z" && !typing && ["settings", "design"].includes(F.current)) {
    e.preventDefault(); undoSetting();
  }
});
