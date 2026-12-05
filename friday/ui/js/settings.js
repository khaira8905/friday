/* Settings, Permissions (PIN-protected helper), Ask guardian; then start the app. */
"use strict";

function field(label, input) { const w = el("div", "row"); const l = el("label", "grow", label); w.append(l, input); return w; }
function select(options, value, onchange) {
  const s = el("select");
  for (const [v, l] of options) { const o = el("option", "", l); o.value = v; o.selected = v === value; s.append(o); }
  s.onchange = () => onchange(s.value);
  return s;
}
function checkbox(checked, onchange) { const c = el("input"); c.type = "checkbox"; c.checked = !!checked; c.style.width = "auto"; c.onchange = () => onchange(c.checked); return c; }

async function loadSettings() {
  const s = await api("/api/settings/status");
  const p = s.prefs || {};
  const box = clear($("settings"));

  const look = await lookCard(p), orbc = orbCard(p);   // Phase 28: themes + orb editor (orbedit.js)

  const voice = el("div", "card"); voice.append(el("h3", "", "Voice"));
  voice.append(field("Speech model", select([["base", "Whisper base (better)"], ["tiny", "Whisper tiny (lighter)"]],
    p["voice.whisper_model"] || "base", (v) => setPref("voice.whisper_model", v))));
  voice.append(field("Speak replies to voice requests", checkbox(p["voice.speak_replies"] !== false, (v) => setPref("voice.speak_replies", v))));
  /* Phase 41: dictation (hold the key, speak, release: typed into the app you're in; never in password fields) */
  voice.append(el("h3", "", "Dictation"),
    field("Hold a key to dictate into any app", checkbox(p["dictation.enabled"] !== false, (v) => setPref("dictation.enabled", v))),
    field("Key (restart Friday to apply)", select(["right ctrl", "left ctrl", "right alt", "right shift", "caps lock", "scroll lock", "pause", "insert"]
      .map((k) => [k, k]), p["dictation.key"] || "right ctrl", (v) => setPref("dictation.key", v))),
    field("Clean up", select([["off", "Off: type exactly what was heard"], ["rules", "Remove filler words, fix capitals"],
      ["brain", "Ask the brain to tidy it (never Gemini)"]], p["dictation.cleanup"] || "off", (v) => setPref("dictation.cleanup", v))),
    field("Hindi words", select([["roman", "Roman Hinglish"], ["devanagari", "Devanagari"]], p["dictation.script"] || "roman",
      (v) => setPref("dictation.script", v))));

  const keys = el("div", "card"); keys.append(el("h3", "", "Hotkeys (restart Friday to apply)"));
  keys.append(field("Kill switch (fixed)", el("code", "", s.hotkeys.kill || "ctrl+shift+f12")));
  for (const [k, label] of [["quick_ask", "Quick Ask"], ["push_to_talk", "Push to talk"], ["screen_question", "Screen question"], ["panel", "Open panel + Ctrl+K"]]) {
    const inp = el("input"); inp.value = p["hotkeys." + k] || s.hotkeys[k] || (k === "quick_ask" ? "alt+space" : ""); inp.style.width = "160px";
    inp.onchange = () => setPref("hotkeys." + k, inp.value);
    keys.append(field(label, inp));
  }

  const br = el("div", "card"); br.append(el("h3", "", "Browser"));
  br.append(field("Default browser", select([["chrome", "Chrome"], ["brave", "Brave"]], p["browser.default"] || "chrome",
    (v) => setPref("browser.default", v))));
  br.append(el("p", "muted", s.brave ? "Brave found: " + s.brave : "Brave isn't installed (Chrome will be used)."));

  const start = el("div", "card"); start.append(el("h3", "", "Start at logon"));
  start.append(field("Start Friday when I log on", checkbox(s.startup, async (v) => {
    const r = await api("/api/startup", { on: v }); toast(r.ok ? (r.startup ? "Friday will start at logon" : "Logon start removed") : r.text, !r.ok);
  })));

  const trust = el("div", "card"); trust.append(el("h3", "", "Trusted sites (open without asking)"));
  const ta = el("textarea"); ta.rows = 6; ta.value = Object.keys(s.trusted || {}).sort().join("\n");
  trust.append(ta, btn("Save trusted sites", async () => {
    const r = await api("/api/trusted", { domains: ta.value.split(/\s+/).filter(Boolean) }); toast(r.ok ? "Saved" : r.error, !r.ok);
  }));

  const conn = el("div", "card"); conn.append(el("h3", "", "Connections"));
  const t = s.telegram;
  conn.append(el("p", "", "Telegram: " + (t.running ? "on" : t.token && t.user && t.pin ? "set up (restart to switch on)" :
    "not set up — run: .venv\\Scripts\\python -m friday.telegram.setup") + (t.locked ? " · LOCKED after wrong PINs" : "")));
  const mail = el("div", "card"); mail.append(el("h3", "", "Gmail accounts"));
  const list = await api("/api/gmail/accounts");
  if (!list.accounts.length) mail.append(el("p", "muted", "No Gmail account connected yet."));
  for (const a of list.accounts) {
    const row = el("div", "list-item");
    row.append(el("div", "", `${a.label} — ${a.email || "?"}${a.default ? "  (default for sending)" : ""}`));
    if (!a.default) row.append(btn("Make default", async () => { await api("/api/gmail/default", { label: a.label }); loadSettings(); }));
    row.append(btn("Disconnect", async () => {
      const r = await api("/api/gmail/disconnect", { label: a.label });
      toast(r.ok ? `${a.label} disconnected (token deleted from the vault)` : r.error, !r.ok); loadSettings();
    }, "danger"));
    mail.append(row);
  }
  const lab = el("input"); lab.placeholder = "label, e.g. academic"; lab.style.width = "180px";
  mail.append(field("Add account", lab), btn("Add account…", async () => {
    const r = await api("/api/gmail/add", { label: lab.value.trim() });
    toast(r.ok ? "The setup window opened: sign in there, then restart Friday" : r.error, !r.ok);
  }, "primary"));
  box.append(look, orbc, voice, await skillsCard(), await heartbeatCard(), await screenMemoryCard(), keys, br, start, trust, conn, mail, ...(await moreSettings(p)), ...(await r10Cards(p)));   // Phase 30, Phase 51
}
addTab("general", "General", "", loadSettings);
addTab("settings", "Settings", "");

/* Phase 43: the persona (SOUL.md) and the skills Friday learned (each one was approved on a card). */
async function personaCard() {
  const s = await api("/api/soul"), card = el("div", "card");
  card.append(el("h3", "", "Persona (SOUL.md)"), el("p", "muted", "Name, tone, chattiness, language and words to avoid. " +
    "Added to every brain prompt as style only; it can't change the rules or make replies Devanagari."));
  const ta = el("textarea"); ta.rows = 8; ta.maxLength = s.max; ta.value = s.text;
  if (s.problems.length) card.append(el("p", "warn", "This file is being ignored: it looks like hidden instructions. Rewrite it in plain words."));
  card.append(ta, btn("Save persona", async () => { const r = await api("/api/soul", { text: ta.value }); toast(r.ok ? "Saved" : r.error, !r.ok); }, "primary"));
  return card;
}
async function skillsCard() {
  const d = await api("/api/skills"), card = el("div", "card");
  card.append(el("h3", "", "Skills"));
  if (!d.skills.length) card.append(empty("spark", "No skills yet", "After a task that takes several steps, say “save that as a skill”. " +
    "You'll see the steps and approve them first."));
  for (const s of d.skills) {
    const row = el("div", "list-item"), body = el("div");
    body.append(el("b", "", s.name), el("div", "muted", (s.ok ? "" : "Held: failed the safety scan. ") + s.when),
      el("small", "muted", (s.tools.join(", ") || "no tools") + " · " + s.steps.length + " steps"));
    row.append(body, btn("Remove", async () => { const r = await api("/api/skill/delete", { name: s.name }); toast(r.ok ? "Moved to the Recycle Bin" : r.error, !r.ok); if (r.ok) loadSettings(); }, "danger"));
    card.append(row);
  }
  return card;
}

/* Phase 45: screen memory (opt-in). */
async function screenMemoryCard() {
  const s = await api("/api/screenmem"), card = el("div", "card");
  card.append(el("h3", "", "Screen memory"), el("p", "muted", "Off unless you turn it on. When on, Friday notes which app " +
    "and window you're in, and reads the active window's text every few minutes on this PC, so you can ask " +
    "“what was that link I saw in class yesterday?”. Encrypted, deleted after the days below, never sent to Gemini; " +
    "only matching snippets go to Claude. Password managers, banking, payment and private windows are never recorded."));
  const t = s.today || {};
  card.append(field("Record my screen", checkbox(s.enabled, async (v) => { await setPref("screenmem.enabled", v); loadSettings(); })),
    field("Read the window every (minutes)", select([1, 2, 5, 10].map((m) => [String(m), String(m)]), String(Math.round(s.ocr_minutes)),
      (v) => setPref("screenmem.ocr_minutes", +v))),
    field("Keep for (days)", select([1, 3, 7, 14, 30].map((d) => [String(d), String(d)]), String(Math.round(s.keep_days)),
      (v) => setPref("screenmem.keep_days", +v))));
  const ex = el("input"); ex.value = (s.exclude || []).join(", "); ex.placeholder = "apps or words in window titles, comma separated";
  ex.onchange = () => setPref("screenmem.exclude", ex.value);
  card.append(field("Never record", ex), el("p", "muted", `${s.recording ? "Recording now" : s.paused ? "Paused" : "Not recording"} · ` +
    `${s.rows} entries · ${s.disk_kb} KB on disk · today ${t.ocr || 0} snapshots, ${(t.cpu_s || 0).toFixed(1)} s CPU · pause with ${s.hotkey}`));
  const row = el("div", "row");
  row.append(btn(s.paused ? "Resume" : "Pause", async () => { await api("/api/screenmem/pause", {}); loadSettings(); }),
    btn("Delete everything recorded", async () => { const r = await api("/api/screenmem/clear", {}); toast(r.ok ? "Screen memory cleared" : r.error, !r.ok); loadSettings(); }, "danger"));
  card.append(row);
  return card;
}

/* Phase 42: the heartbeat. HEARTBEAT.md is the user's own instructions; Friday can only notify or suggest. */
async function heartbeatCard() {
  const h = await api("/api/heartbeat"), card = el("div", "card");
  card.append(el("h3", "", "Heartbeat"), el("p", "muted", `Every ${h.minutes} minutes Friday reads what you write here and ` +
    "decides whether to tell you anything. It can only notify or suggest; it never acts. Paused in Do Not Disturb, Focus and Sleep."));
  const ta = el("textarea"); ta.rows = 7; ta.maxLength = h.max; ta.value = h.text;
  const st = el("p", "muted", (h.paused ? "Not running now: " + h.paused + ". " : "") + `Checks today: ${h.today} of ${h.cap}.` +
    (h.last.message ? ` Last message (${h.last.at}): ${h.last.message}` : ""));
  if (h.problems.length) st.textContent = "This file is being ignored because it looks like hidden instructions. Rewrite it in plain words.";
  card.append(field("On", checkbox(h.enabled, (v) => setPref("heartbeat.enabled", v))),
    field("Every (minutes)", select([10, 15, 30, 60, 120].map((m) => [String(m), String(m)]), String(Math.round(h.minutes)),
      (v) => setPref("heartbeat.minutes", +v))), ta, st);
  const row = el("div", "row");
  row.append(btn("Save", async () => { const r = await api("/api/heartbeat", { text: ta.value }); toast(r.ok ? "Saved" : r.error, !r.ok); }, "primary"),
    btn("Run now", async (e) => {
      e.target.disabled = true; const r = await api("/api/heartbeat/run", {}); e.target.disabled = false;
      toast(r.ok ? (r.said || "Checked: nothing to tell you right now.") : r.error, !r.ok);
    }));
  card.append(row);
  return card;
}

/* ---- Permissions ----------------------------------------------------------------------------------- */
async function loadPolicy() {
  loadPerms();
  const p = await api("/api/policy");
  const box = clear($("policy-summary"));
  const tiers = el("div", "card");
  for (const [tier, label] of [["auto", "Runs without asking"], ["confirm", "Asks you first"], ["never", "Never allowed"]]) {
    tiers.append(el("h3", "", label));
    const wrap = el("div"); for (const t of p.tiers[tier]) wrap.append(el("span", "tag", t)); tiers.append(wrap);
  }
  const zones = el("div", "card");
  for (const [k, v] of Object.entries(p.zones)) {
    zones.append(el("h3", "", "Zones: " + k));
    const wrap = el("div"); for (const z of v) wrap.append(el("span", "tag", z)); zones.append(wrap);
  }
  const gem = el("div", "card"); gem.append(el("h3", "", "Never sent to Gemini"));
  const gw = el("div"); for (const t of p.gemini_blocked) gw.append(el("span", "tag", t)); gem.append(gw);
  box.append(tiers, zones, gem);
  if (document.activeElement !== $("policy-text")) $("policy-text").value = p.text;
}
$("policy-save").onclick = async () => {
  if (!pyapi()) { toast("Open the panel from the orb to edit permissions.", true); return; }
  const r = await pyapi().policy_write($("policy-pin").value, $("policy-text").value);
  $("policy-pin").value = "";
  toast(r.ok ? "policy.yaml saved (backup kept as policy.yaml.bak)" : r.error, !r.ok);
  if (r.ok) loadPolicy();
};
addTab("permissions", "Permissions", "🛡️", loadPolicy);

/* ---- Ask guardian ------------------------------------------------------------------------------------- */
$("guardian-go").onclick = async () => {
  if (!pyapi()) { toast("Open the panel from the orb to use this.", true); return; }
  const r = await pyapi().ask_guardian($("guardian-text").value);
  toast(r.ok ? "Opening Claude Code in the Friday folder…" : r.error, !r.ok);
};
addTab("guardian", "Ask guardian", "🛠️");
addCommand("Ask guardian (change Friday's code)", () => show("guardian"));
addCommand("Settings", () => show("settings"));
addCommand("Search settings", () => { show("settings"); $("settings-q").focus(); });

/* ---- start ------------------------------------------------------------------------------------------- */
renderTabs();
show("chat");
poll();
