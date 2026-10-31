/* Friday panel — Phase 29: the Focus tab. Start Do Not Disturb / Focus / Study (Pomodoro) / Sleep, see the countdown
   and what's being held back, the summary of the last session, focus time today and this week, the streak, and the
   allow-lists and app block list. */
"use strict";

function listField(label, key, values, hint) {
  const inp = el("input"); inp.value = (values || []).join(", "); inp.placeholder = hint;
  inp.onchange = () => setPref(key, inp.value);
  return field(label, inp);
}

function mmss(s) { const m = Math.floor(s / 60); return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`; }

async function loadFocus() {
  const d = await api("/api/quiet");
  const box = clear($("focus-body"));
  const now = el("div", "card");
  if (d.active) {
    const a = d.active;
    now.append(el("h3", "", `${a.label} — ${mmss(a.left)} left`));
    if (a.pomodoro) now.append(el("p", "num", `Pomodoro ${a.pomodoro.n} · ${a.pomodoro.phase} · ${a.pomodoro.done || 0} done`));
    now.append(el("p", "muted", `${a.held.length} notification(s) held back so far.`),
      btn("End now", async () => { const r = await api("/api/quiet", { stop: true }); toast(r.text); loadFocus(); }, "primary"));
  } else {
    now.append(el("h3", "", "Start a quiet mode"));
    const row = el("div", "row");
    for (const [mode, label] of Object.entries(d.modes)) {
      const mins = el("input"); mins.type = "number"; mins.min = 1; mins.max = 1440; mins.value = d.defaults[mode]; mins.className = "auto-w";
      const go = btn(label, async () => {
        const r = await api("/api/quiet", { mode, minutes: +mins.value }); toast(r.ok ? r.text : r.error, !r.ok); loadFocus();
      }, "primary");
      const cell = el("div", "row"); cell.append(go, mins, el("span", "muted", "min")); row.append(cell);
    }
    now.append(row);
  }
  const stats = el("div", "card");
  stats.append(el("h3", "", "Focus time"), el("p", "num", `Today ${Math.round(d.today)} min · this week ${Math.round(d.week)} min · streak ${d.streak} day(s)`));
  if (d.last) {
    const l = d.last;
    stats.append(el("p", "", `Last session: ${l.mode}, ${Math.round(l.minutes)} min, ${l.held.length} held back.`));
    const det = el("details"); det.append(el("summary", "", "What was held back"));
    for (const h of l.held) det.append(el("p", "muted", `${new Date(h.t * 1000).toLocaleTimeString()} ${h.title}: ${h.text}`));
    stats.append(det);
  }
  const log = el("details"); log.append(el("summary", "", "Session log"));
  for (const e of d.log) log.append(el("p", "num", `${e.day} ${e.mode} ${e.minutes} min${e.pomodoros ? ` · ${e.pomodoros} pomodoros` : ""}`));
  stats.append(log);
  const cfg = el("div", "card"); cfg.append(el("h3", "", "Allow-lists and blocking"));
  cfg.append(listField("Contacts that still get through", "quiet.allow_contacts", d.allow_contacts, "e.g. Ansh Mehta"),
    listField("Alerts that still get through", "quiet.allow_kinds", d.allow_kinds,
      "alarm, reminder, timer, amizone, amizone_danger, approval, handoff"),
    listField("Apps to minimise in Focus/Study", "quiet.block_apps", d.block_apps, "e.g. discord, steam"),
    listListNote());
  box.append(now, stats, cfg);
}

function listListNote() {
  return el("p", "muted", "Sites blocked during Focus and Study are the focus sites on the Home tab. Sleep lets only " +
    "alarms and danger-level Amizone alerts through. Windows' own Focus Assist is left alone (Friday may not change " +
    "Windows settings).");
}

addTab("focus", "Focus", "", loadFocus);
for (const [mode, label, mins] of [["dnd", "Do not disturb (1 h)", 60], ["focus", "Focus (50 min)", 50],
  ["study", "Study — Pomodoro (100 min)", 100], ["sleep", "Sleep", 480]]) {
  addCommand(label, async () => { const r = await api("/api/quiet", { mode, minutes: mins }); toast(r.ok ? r.text : r.error, !r.ok); });
}
addCommand("End quiet mode", async () => { const r = await api("/api/quiet", { stop: true }); toast(r.text); });
