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

  const look = el("div", "card"); look.append(el("h3", "", "Look"));
  const THEMES = [["arc", "Arc Blue", "#38d6ff"], ["crimson", "Crimson", "#ff4a5a"], ["emerald", "Emerald", "#2ee59d"],
    ["amber", "Amber", "#ffb02e"], ["violet", "Violet", "#b98cff"], ["ice", "Ice", "#bfe6ff"], ["mono", "Mono", "#d6d6d6"]];
  const sw = el("div", "swatches"), current = p["ui.theme"] || "arc";
  const pick = async (name, accent) => {   // live preview first, then remember the choice (orb follows)
    const prev = await api("/api/theme?name=" + name + (accent ? "&accent=" + encodeURIComponent(accent) : ""));
    applyTheme(prev.theme);
    if (accent) await setPref("ui.accent", accent);
    await setPref("ui.theme", name);
    loadSettings();
  };
  for (const [name, label, color] of THEMES) {
    const b = btn("", () => pick(name), "swatch"); const i = el("i"); i.style.background = color;
    b.append(i, el("span", "", label)); b.setAttribute("aria-pressed", String(current === name)); sw.append(b);
  }
  const accent = el("input"); accent.type = "color"; accent.value = p["ui.accent"] || "#38d6ff";
  const custom = btn("", () => pick("custom", accent.value), "swatch"); custom.append(accent, el("span", "", "Custom"));
  custom.setAttribute("aria-pressed", String(current === "custom")); accent.onchange = () => pick("custom", accent.value);
  sw.append(custom);
  look.append(sw);
  look.append(field("Orb size", select([["small", "Small"], ["medium", "Medium"], ["large", "Large"]], p["orb.size"] || "medium",
    (v) => setPref("orb.size", v))));

  const voice = el("div", "card"); voice.append(el("h3", "", "Voice"));
  voice.append(field("Speech model", select([["base", "Whisper base (better)"], ["tiny", "Whisper tiny (lighter)"]],
    p["voice.whisper_model"] || "base", (v) => setPref("voice.whisper_model", v))));
  voice.append(field("Speak replies to voice requests", checkbox(p["voice.speak_replies"] !== false, (v) => setPref("voice.speak_replies", v))));

  const keys = el("div", "card"); keys.append(el("h3", "", "Hotkeys (restart Friday to apply)"));
  keys.append(field("Kill switch (fixed)", el("code", "", s.hotkeys.kill || "ctrl+shift+f12")));
  for (const [k, label] of [["push_to_talk", "Push to talk"], ["screen_question", "Screen question"]]) {
    const inp = el("input"); inp.value = p["hotkeys." + k] || s.hotkeys[k] || ""; inp.style.width = "160px";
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
  box.append(look, voice, keys, br, start, trust, conn, mail);
}
addTab("settings", "Settings", "⚙️", loadSettings);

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

/* ---- start ------------------------------------------------------------------------------------------- */
renderTabs();
show("chat");
poll();
