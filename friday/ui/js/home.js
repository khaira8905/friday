/* Home dashboard (Phase 24) and the extra Ctrl+K sources: notes, clipboard, apps, media. */
"use strict";
let homeTimer = null;

function tile(label, value, sub) {
  const t = el("div", "card tile");
  const v = el("div", "readout"); v.textContent = value;
  t.append(el("h3", "", label), v);
  if (sub) t.append(el("div", "muted", sub));
  return t;
}

async function loadHome() {
  const h = await api("/api/home");
  const tiles = clear($("home-tiles"));
  const w = h.weather;
  tiles.append(tile("Time", h.now, h.date),
    tile("Weather", w && w.temp != null ? `${Math.round(w.temp)}°C` : "—",
      w && w.temp != null ? `${w.place} · feels ${Math.round(w.feels)}° · ${Math.round(w.min)}–${Math.round(w.max)}°` : "offline or unavailable"),
    tile("Battery", h.battery.percent == null ? "—" : h.battery.percent + "%", h.battery.charging ? "charging" : "on battery"),
    tile("RAM", h.ram.used_pct + "%", h.ram.free_gb + " GB free"), tile("CPU", Math.round(h.cpu) + "%", ""),
    tile("Network", h.network.online ? "online" : "offline", `↓ ${h.network.down_kbps} KB/s · ↑ ${h.network.up_kbps} KB/s`),
    tile("Approvals", String(h.pending), h.pending ? "waiting for you" : "nothing waiting"));
  for (const m of h.mail) tiles.append(tile("Mail · " + m.label, m.backend.toUpperCase(), m.email));
  $("home-briefing").textContent = h.briefing || "No briefing yet today.";
  const rem = clear($("home-reminders"));
  if (!h.reminders.length) rem.append(el("p", "muted", "Nothing scheduled."));
  for (const r of h.reminders) {
    const row = el("div", "list-item");
    row.append(el("div", "", `${new Date(r.due * 1000).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" })} · ${r.kind} · ${r.text}`),
      btn("Cancel", async () => { await tool("reminder_cancel", { id: r.id }); loadHome(); }));
    rem.append(row);
  }
  const sch = clear($("home-schedules"));
  if (!h.schedules.length) sch.append(el("p", "muted", "No schedules."));
  for (const s of h.schedules) sch.append(el("div", "list-item", `${s.name} · ${s.when}`));
  const acts = clear($("home-actions"));
  for (const a of h.actions) { const r = el("div", "rec"); r.append(el("span", "", a.time), el("b", "", a.tool), el("span", "tag", a.decision), el("span", "")); acts.append(r); }
  const heavy = clear($("home-heavy"));
  for (const p of h.heavy) {
    const row = el("div", "list-item"); row.append(el("div", "", `${p.name} · ${p.mb} MB`),
      btn("Close…", async () => { const r = await tool("close_app", { name: p.name.replace(/\.exe$/i, "") }); toast(r.text || r.error, !r.ok); }, "danger"));
    heavy.append(row);
  }
  const prefs = F.state.prefs || {};
  $("focus-on").checked = !!prefs["focus.enabled"];
  if (document.activeElement !== $("focus-hours")) $("focus-hours").value = prefs["focus.hours"] || "09:00-17:00";
  if (document.activeElement !== $("focus-sites")) $("focus-sites").value = (prefs["focus.sites"] || []).join(", ");
  if (document.activeElement !== $("home-brief-time")) $("home-brief-time").value = prefs["briefing.time"] || "";
}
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
  loadHome(); clearInterval(homeTimer);
  homeTimer = setInterval(() => { if (F.current === "home" && !document.hidden) loadHome(); else clearInterval(homeTimer); }, 5000);
});
F.tabs.unshift(F.tabs.pop());   // Home is the first tab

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

/* ---- Phase 31: service health (circuit breakers) and the offline queue, on the Home tab ---- */
async function loadServices() {
  const d = await api("/api/services");
  let box = $("home-services");
  if (!box) { box = el("div", "card"); box.id = "home-services"; $("v-home").append(box); }
  clear(box).append(el("h3", "", "Services"));
  const row = el("div", "tiles");
  for (const s of d.services) {
    const t = el("div", "tile");
    t.append(el("span", "muted", s.service), el("b", s.state === "closed" ? "" : "warn",
      s.state === "closed" ? "ok" : s.state === "open" ? `paused ${Math.ceil(s.retry_in / 60)} min` : "trying again"));
    if (s.last_error) t.title = s.last_error;
    row.append(t);
  }
  box.append(row);
  if (d.queue.length) box.append(el("p", "warn", `${d.queue.length} message(s)/alert(s) waiting to be sent when Friday is back online.`));
}
onState(() => { if (F.current === "home" && !loadServices._t) { loadServices._t = setTimeout(() => { loadServices._t = 0; loadServices(); }, 5000); } });
