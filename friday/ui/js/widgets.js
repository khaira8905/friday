/* Friday panel — Phase 35: Home widgets you can add, remove, resize and drag into place. The layout is the
   `home.widgets` pref ([{id, w, h}], validated server-side). Data comes from /api/home, /api/amizone and /api/quiet,
   refreshed every 15 s while Home is open. */
"use strict";

const WIDGETS = {
  clock: "Clock", weather: "Weather", system: "System stats", attendance: "Amizone attendance", deadlines: "Deadlines",
  mail: "Unread mail", streak: "Focus streak", notes: "Quick notes", today: "Today's schedule", actions: "Recent actions",
};
/* Round 9b: the hero already shows the time and the vitals row shows weather and system, so the default widgets are
   the day's study picture; a saved layout is kept as it is. */
const DEFAULT_LAYOUT = [{ id: "attendance", w: 1, h: 1 }, { id: "deadlines", w: 1, h: 1 }, { id: "streak", w: 1, h: 1 }];
const W = { data: {}, editing: false, timer: 0, dragFrom: -1 };

function layout() { return (F.state.prefs || {})["home.widgets"] || DEFAULT_LAYOUT; }
function saveLayout(l) { setPref("home.widgets", l).then(() => setTimeout(renderWidgets, 50)); }

function widgetBody(id, d) {
  const h = d.home || {}, a = d.amizone || {}, q = d.quiet || {};
  const b = el("div", "wbody");
  if (id === "clock") { b.append(el("div", "big num", new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })),
    el("p", "muted", new Date().toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" }))); }
  else if (id === "weather") { const w = h.weather; b.append(w ? el("div", "big num", `${Math.round(w.temp)}°`) : el("p", "muted", "No weather (offline?)"),
    el("p", "muted", w ? `${w.place || ""} · feels ${Math.round(w.feels)}° · ${w.humidity}% humidity` : "")); }
  else if (id === "system") { b.append(el("p", "num", `CPU ${Math.round(h.cpu || 0)}%`), el("p", "num", `RAM ${h.ram ? h.ram.used_pct : "?"}% · ${h.ram ? h.ram.free_gb : "?"} GB free`),
    el("p", "num", h.battery && h.battery.percent !== null ? `Battery ${h.battery.percent}%${h.battery.charging ? " ⚡" : ""}` : "Battery n/a")); }
  else if (id === "attendance") { const cs = a.courses || []; if (!cs.length) b.append(el("p", "muted", "Amizone isn't synced yet."));
    for (const c of cs.slice(0, 6)) b.append(el("p", c.level === "ok" ? "num" : "num warn", `${c.code} ${c.percent}%`)); }
  else if (id === "deadlines") { const u = a.upcoming || []; if (!u.length) b.append(el("p", "muted", "Nothing due."));
    for (const x of u.slice(0, 5)) b.append(el("p", "", `${x.due} · ${x.code} ${x.title}`)); }
  else if (id === "mail") { const m = h.mail || []; if (!m.length) b.append(el("p", "muted", "No mail account connected."));
    for (const x of m) b.append(el("p", "", `${x.label}: ${x.unread ?? "?"} unread`)); }
  else if (id === "streak") { b.append(el("div", "big num", `${q.streak ?? 0}🔥`), el("p", "muted", `Today ${Math.round(q.today || 0)} min · week ${Math.round(q.week || 0)} min`)); }
  else if (id === "notes") { const t = el("textarea"); t.rows = 4; t.placeholder = "Quick note (kept on this PC)";
    t.value = (F.state.prefs || {})["home.scratch"] || ""; t.onchange = () => setPref("home.scratch", t.value); b.append(t); }
  else if (id === "today") { const s = h.schedules || []; const tt = a.today || [];
    for (const r of tt) b.append(el("p", "num", `${r.start} ${r.code}`)); for (const x of s.slice(0, 4)) b.append(el("p", "", `${x.name} · ${x.when}`));
    if (!tt.length && !s.length) b.append(el("p", "muted", "Nothing scheduled today.")); }
  else if (id === "actions") { for (const x of (h.actions || []).slice(0, 6)) b.append(el("p", "", `${x.tool} · ${x.decision}`)); }
  return b;
}

function renderWidgets() {
  let grid = $("widgets");
  if (!grid) { grid = el("div", "widget-grid"); grid.id = "widgets"; $("home-tiles").after(grid); }
  clear(grid);
  const l = layout();
  l.forEach((wd, i) => {
    if (!WIDGETS[wd.id]) return;
    const card = el("div", `card widget w${wd.w} h${wd.h}`);
    card.draggable = W.editing;
    const head = el("div", "row"); head.append(el("h3", "grow", WIDGETS[wd.id]));
    if (W.editing) {
      head.append(btn(["S", "M", "L"][wd.w - 1], () => { l[i] = { ...wd, w: wd.w % 3 + 1 }; saveLayout(l); }),
        btn(wd.h === 1 ? "↕" : "↥", () => { l[i] = { ...wd, h: wd.h === 1 ? 2 : 1 }; saveLayout(l); }),
        btn("×", () => { saveLayout(l.filter((_, j) => j !== i)); }));
      card.addEventListener("dragstart", () => { W.dragFrom = i; card.classList.add("dragging"); });
      card.addEventListener("dragover", (e) => e.preventDefault());
      card.addEventListener("drop", (e) => { e.preventDefault(); const n = [...l]; const [m] = n.splice(W.dragFrom, 1); n.splice(i, 0, m); saveLayout(n); });
    }
    card.append(head, widgetBody(wd.id, W.data));
    grid.append(card);
  });
  const bar = el("div", "row widget-bar");
  bar.append(btn(W.editing ? "Done" : "Edit widgets", () => { W.editing = !W.editing; renderWidgets(); }));
  if (W.editing) {
    const missing = Object.keys(WIDGETS).filter((k) => !l.some((x) => x.id === k));
    if (missing.length) bar.append(select([["", "Add a widget…"], ...missing.map((k) => [k, WIDGETS[k]])], "", (v) => { if (v) saveLayout([...l, { id: v, w: 1, h: 1 }]); }));
    bar.append(btn("Reset layout", () => saveLayout(DEFAULT_LAYOUT)));
  }
  grid.append(bar);
}

async function refreshWidgets() {
  if (F.current !== "home" || document.hidden) return;
  const [home, amizone, quiet] = await Promise.all([api("/api/home"), api("/api/amizone"), api("/api/quiet")]);
  W.data = { home, amizone, quiet };
  renderWidgets();
}
onState(() => { if (F.current === "home" && !W.timer) { refreshWidgets(); W.timer = setInterval(refreshWidgets, 15000); }
  if (F.current !== "home" && W.timer) { clearInterval(W.timer); W.timer = 0; } });
