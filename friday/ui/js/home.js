/* Home (Phase 47): one priority at the top, the next thing you need to know (an approval, an attendance danger, a
   deadline, a reminder soon, an attendance warning; otherwise a calm line), then quiet sections. The last data is cached
   in this browser so reopening paints at once; fresh data replaces it as it arrives. Plus the extra Ctrl+K sources. */
"use strict";
let homeTimer = null;
const HOME = { home: null, amizone: null };
try { Object.assign(HOME, JSON.parse(localStorage.getItem("friday.home") || "{}")); } catch (e) { /* no cache */ }

function when(t) {
  const d = new Date(t * 1000), now = new Date(), tm = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === now.toDateString()) return "today " + tm;
  const tm1 = new Date(now); tm1.setDate(now.getDate() + 1);
  if (d.toDateString() === tm1.toDateString()) return "tomorrow " + tm;
  return d.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" }) + " " + tm;
}
/* the single most important thing right now */
function priority(h, a) {
  const now = Date.now() / 1000, pending = F.state.pending || [];
  const courses = (a && a.courses) || [], due = ((a && a.upcoming) || []).filter((x) => x.due_t - now < 48 * 3600);
  const soon = ((h && h.reminders) || []).filter((r) => r.due - now < 3 * 3600);
  if (pending.length) return { tone: "warn", kicker: "Needs your OK", title: pending[0].title,
    text: pending.length > 1 ? `And ${pending.length - 1} more waiting.` : "Friday is waiting for your yes or no.", action: ["Review", () => show("inbox")] };
  const danger = courses.filter((c) => c.level === "danger").sort((x, y) => x.percent - y.percent)[0];
  if (danger) return { tone: "bad", kicker: "Attendance", title: `${danger.code} is at ${danger.percent}%`,
    text: `Below ${Math.round(danger.threshold * 100)}%. Attend the next ${danger.must_attend} class${danger.must_attend === 1 ? "" : "es"} to get back above it.`, action: ["Open Amizone", () => show("amizone")] };
  if (due.length) return { tone: "", kicker: "Due " + when(due[0].due_t), title: `${due[0].code} ${due[0].title}`.trim(),
    text: due.length > 1 ? `${due.length - 1} more due in the next two days.` : "", action: ["Open Amizone", () => show("amizone")] };
  if (soon.length) return { tone: "", kicker: "Reminder " + when(soon[0].due), title: soon[0].text, text: "", action: null };
  const warn = courses.filter((c) => c.level === "warning").sort((x, y) => x.percent - y.percent)[0];
  if (warn) return { tone: "warn", kicker: "Attendance", title: `${warn.code} is at ${warn.percent}%`,
    text: `You can miss ${warn.can_miss} more before it drops below ${Math.round(warn.threshold * 100)}%.`, action: ["Open Amizone", () => show("amizone")] };
  const next = ((a && a.today) || [])[0];
  return { tone: "", kicker: h ? `${h.date}` : "", title: "Nothing needs you right now",
    text: next ? `Next class: ${next.start} ${next.code}${next.room ? " in " + next.room : ""}.` : "Ask Friday anything, or press Ctrl+Alt+F to talk.",
    action: ["Ask Friday", () => show("chat")] };
}
function renderHero() {
  const box = clear($("home-hero"));
  box.classList.remove("skeleton-block");
  if (!HOME.home) { box.append(el("span", "skel w40"), el("span", "skel big"), el("span", "skel w60")); return; }
  const p = priority(HOME.home, HOME.amizone);
  box.append(el("div", "kicker " + p.tone, p.kicker), el("h2", "", p.title));
  if (p.text) box.append(el("p", "", p.text));
  if (p.action) { const r = el("div", "row"); r.append(btn(p.action[0], p.action[1], "primary")); box.append(r); }
}
function line(title, sub, meta, onclick) {
  const r = el("div", "item"), body = el("span", "body");
  body.append(el("span", "title", title)); if (sub) body.append(el("span", "sub", sub));
  r.append(body); if (meta) r.append(el("span", "meta", meta));
  if (onclick) { r.style.cursor = "pointer"; r.onclick = onclick; }
  return r;
}
function renderHome() {
  renderHero();
  const h = HOME.home, a = HOME.amizone || {};
  if (!h) return;
  const today = clear($("home-today"));
  for (const c of a.today || []) today.append(line(`${c.code} ${c.title || ""}`.trim(), c.room || "", c.start));
  for (const s of h.schedules || []) today.append(line(s.name, "", s.when));
  if (!today.children.length) today.append(el("p", "secondary", "No classes or schedules today."));
  const dl = clear($("home-deadlines"));
  for (const x of (a.upcoming || []).slice(0, 5)) dl.append(line(`${x.code} ${x.title}`.trim(), x.kind || "", when(x.due_t), () => show("amizone")));
  if (!dl.children.length) dl.append(el("p", "secondary", a.courses && a.courses.length ? "Nothing due soon." : "Amizone isn't synced yet. Open Amizone to connect it."));
  const at = clear($("home-attendance"));
  for (const c of (a.courses || []).slice().sort((x, y) => x.percent - y.percent).slice(0, 5)) {
    const r = line(c.code, c.level === "ok" ? `can miss ${c.can_miss}` : `attend next ${c.must_attend}`, c.percent + "%", () => show("amizone"));
    r.querySelector(".meta").classList.add("num", c.level === "danger" ? "bad" : c.level === "warning" ? "warn" : "x");
    at.append(r);
  }
  if (!at.children.length) at.append(el("p", "secondary", "No attendance yet."));
  $("home-briefing").textContent = h.briefing || "No briefing yet today. Brief me now gives mail, classes, deadlines and reminders in one go.";
  const rem = clear($("home-reminders"));
  for (const r of h.reminders || []) {
    const row = line(r.text, r.kind, when(r.due));
    row.append(btn("Cancel", async () => { await tool("reminder_cancel", { id: r.id }); loadHome(); }, "quiet"));
    rem.append(row);
  }
  if (!rem.children.length) rem.append(el("p", "secondary", "No reminders. Add one below or say “remind me to call Mum at 6”."));
  const v = clear($("home-vitals"));
  const vital = (label, value) => { const s = el("span", "", label + " "); s.append(el("b", "", value)); v.append(s); };
  vital("CPU", Math.round(h.cpu) + "%"); vital("RAM", Math.round(h.ram.used_pct) + "%");
  vital("free", h.ram.free_gb + " GB");
  if (h.battery.percent != null) vital("Battery", h.battery.percent + "%" + (h.battery.charging ? " charging" : ""));
  vital("Network", h.network.online ? "online" : "offline");
  if (h.weather && h.weather.temp != null) vital(h.weather.place, Math.round(h.weather.temp) + "°");
  const heavy = clear($("home-heavy"));
  for (const p of h.heavy || []) {
    const row = line(p.name, "", p.mb + " MB");
    row.append(btn("Close…", async () => { const r = await tool("close_app", { name: p.name.replace(/\.exe$/i, "") }); toast(r.text || r.error, !r.ok); }, "quiet"));
    heavy.append(row);
  }
  const acts = clear($("home-actions"));
  for (const x of h.actions || []) acts.append(line(x.tool, "", `${x.time} · ${x.decision}`));
  if (!acts.children.length) acts.append(el("p", "secondary", "Nothing yet. Everything Friday does is listed here and in Logs."));
  const prefs = F.state.prefs || {};
  if (document.activeElement !== $("home-brief-time")) $("home-brief-time").value = prefs["briefing.time"] || "";
  if (document.activeElement !== $("focus-hours")) $("focus-hours").value = prefs["focus.hours"] || "09:00-17:00";
  if (document.activeElement !== $("focus-sites")) $("focus-sites").value = (prefs["focus.sites"] || []).join(", ");
  $("focus-on").checked = !!prefs["focus.enabled"];
}
async function loadHome() {
  const [h, a] = await Promise.all([api("/api/home"), api("/api/amizone").catch(() => null)]);
  HOME.home = h; HOME.amizone = a;
  try { localStorage.setItem("friday.home", JSON.stringify({ home: h, amizone: a, t: Date.now() / 1000 })); } catch (e) { /* full or blocked */ }
  renderHome();
}
let heroKey = "";
onState((s) => { const k = (s.pending || []).map((p) => p.id).join(","); if (k !== heroKey) { heroKey = k; if (F.current === "home") renderHero(); } });
$("home-brief").onclick = async () => { const r = await tool("briefing", {}); $("home-briefing").textContent = r.text; };
$("home-brief-time").onchange = () => setPref("briefing.time", $("home-brief-time").value.trim());
$("rem-add").onclick = async () => {
  const r = await tool("reminder_add", { text: $("rem-text").value, when: $("rem-when").value });
  toast(r.text || r.error, !r.ok); if (r.ok) { $("rem-text").value = ""; $("rem-when").value = ""; loadHome(); }
};
$("focus-save").onclick = async () => {
  await setPref("focus.enabled", $("focus-on").checked);
  await setPref("focus.hours", $("focus-hours").value.trim() || "09:00-17:00");
  const r = await setPref("focus.sites", $("focus-sites").value);
  if (r.ok) toast("Focus mode saved");
};
addTab("home", "Home", "", () => {
  renderHome(); loadHome(); clearInterval(homeTimer);
  homeTimer = setInterval(() => { if (F.current === "home" && !document.hidden) loadHome(); else clearInterval(homeTimer); }, 15000);
});

/* ---- Ctrl+K extras: media keys, notes, clipboard, apps ------------------------------------------------ */
for (const [a, label] of [["play_pause", "Play / pause"], ["next", "Next track"], ["previous", "Previous track"],
                          ["volume_up", "Volume up"], ["volume_down", "Volume down"], ["mute", "Mute"]])
  addCommand("Media: " + label, () => tool("media_control", { action: a }));
addCommand("Clear clipboard history", () => api("/api/clipboard/clear", {}).then(() => toast("Clipboard history cleared")));
addCommand("Brief me now", () => { show("home"); $("home-brief").click(); });
let quickT = null;
$("palette-input").addEventListener("input", () => {
  clearTimeout(quickT);
  const q = $("palette-input").value.trim();
  if (q.length < 2) return;
  quickT = setTimeout(async () => {
    const r = await api("/api/quick?q=" + encodeURIComponent(q));
    F.quick = [].concat(
      r.apps.map((a) => ({ label: "Open " + a, hint: "app", run: () => tool("open_app", { name: a }).then((x) => toast(x.text || x.error, !x.ok)) })),
      r.notes.map((n) => ({ label: "Note: " + n.text.slice(0, 60), hint: "note", run: () => navigator.clipboard.writeText(n.text).then(() => toast("Note copied")) })),
      r.clipboard.map((c) => ({ label: "Clip: " + c.text.slice(0, 60), hint: "clipboard", run: () => navigator.clipboard.writeText(c.text).then(() => toast("Copied")) })));
    const g = await api("/api/search?q=" + encodeURIComponent(q));      /* Phase 35: global search */
    F.quick = F.quick.concat(
      g.settings.map((x) => ({ label: x.label, hint: "setting", run: () => show(x.tab) })),
      g.chat.map((m) => ({ label: (m.role === "user" ? "You: " : "Friday: ") + m.text.slice(0, 70), hint: "chat", run: () => show("chat") })),
      g.memories.map((m) => ({ label: "Memory: " + m.text.slice(0, 70), hint: "memory", run: () => show("memory") })),
      g.files.map((f) => ({ label: f.split(/[\\/]/).pop(), hint: "file", run: () => tool("open_path", { path: f }).then((x) => toast(x.text || x.error, !x.ok)) })),
      g.routines.map((r) => ({ label: "Routine: " + r.name, hint: "routine", run: () => show("routines") })));
    renderPalette();
  }, 150);
});

