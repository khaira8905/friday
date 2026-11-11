/* Panes: Files, Memory, Routines (+ schedules), Logs (+ escalations). */
"use strict";

/* ---- Files ------------------------------------------------------------------------------------------ */
async function loadFiles() {
  const z = await api("/api/zones");
  const box = clear($("zones"));
  for (const p of z.read.concat(z.write)) {
    box.append(btn(p.split("\\").slice(-2).join("\\"), async () => {
      $("files-out").textContent = "…";
      const r = await tool("list_folder", { path: p });
      $("files-out").textContent = r.text || r.error;
    }));
  }
  const f = await api("/api/files/recent");
  const list = clear($("file-actions"));
  if (!f.actions.length) list.append(el("p", "muted", "No file actions yet."));
  for (const a of f.actions.slice(0, 15)) {
    const row = el("div", "list-item");
    row.append(el("div", "", `${a.tool}: ${a.args.src || a.args.path || ""}${a.args.dst ? " → " + a.args.dst : ""}`),
      el("span", "tag", a.decision));
    list.append(row);
  }
  $("undo-btn").disabled = !f.can_undo.length;
  $("undo-btn").textContent = f.can_undo.length ? "Undo: " + f.can_undo[0] : "Nothing to undo";
}
$("undo-btn").onclick = async () => { const r = await tool("undo", { count: 1 }); if (!r.pending) toast(r.text || r.error, !r.ok); };
addTab("files", "Files", "📁", loadFiles);

/* ---- Memory ------------------------------------------------------------------------------------------- */
async function loadQuarantine() {     // Phase 38: text the poisoning scan held back; only the user decides
  const r = await api("/api/quarantine");
  const box = clear($("quarantine"));
  if (!r.items || !r.items.length) return;
  const card = el("div", "card");
  card.append(el("h3", "", "Held for your review (" + r.items.length + ")"),
    el("p", "muted", "Friday did not save these: they look like instructions, not facts. Nothing here is ever used until you approve it."));
  for (const q of r.items) {
    const row = el("div", "list-item");
    const resolve = async (decision) => {
      const u = await api("/api/quarantine/resolve", { id: q.id, decision });
      toast(u.ok ? (decision === "approve" ? "Saved to memory" : "Deleted") : u.error, !u.ok); loadMemories();
    };
    row.append(el("div", "", q.text), el("small", "muted", "Why: " + q.reasons.join("; ")),
      el("small", "muted", q.created + (q.source ? " · from " + q.source : "")),
      btn("Delete", () => resolve("delete"), "danger"), btn("Save anyway", () => resolve("approve")));
    card.append(row);
  }
  box.append(card);
}
async function loadMemories() {
  loadQuarantine();
  const r = await api("/api/memories?q=" + encodeURIComponent($("mem-q").value || ""));
  const box = clear($("memories"));
  if (!r.memories.length) box.append(el("p", "muted", "No memories yet. Say 'remember that …'."));
  for (const m of r.memories) {
    const row = el("div", "list-item");
    const text = el("div", "", m.text);
    row.append(text, el("small", "muted", m.created),
      btn("Edit", async () => {
        const ta = el("textarea"); ta.value = m.text; ta.rows = 3; text.replaceWith(ta); ta.focus();
        ta.onkeydown = async (e) => {
          if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            const u = await api("/api/memory/update", { id: m.id, text: ta.value });
            toast(u.ok ? "Saved" : u.error, !u.ok); loadMemories();
          }
        };
      }),
      btn("Delete", async () => { await api("/api/memory/delete", { id: m.id }); toast("Deleted"); loadMemories(); }, "danger"));
    box.append(row);
  }
}
let memT = null;
$("mem-q").addEventListener("input", () => { clearTimeout(memT); memT = setTimeout(loadMemories, 250); });
addTab("memory", "Memory", "🧩", loadMemories);

/* ---- Routines and schedules ------------------------------------------------------------------------------ */
let schedData = [];
async function loadRoutines() {
  const r = await api("/api/routines");
  const box = clear($("routines"));
  if (!r.routines.length) box.append(el("p", "muted", "No routines yet. Record one above."));
  for (const rt of r.routines) {
    const card = el("div", "card");
    const ta = el("textarea"); ta.rows = 8; ta.value = rt.yaml; ta.hidden = true; ta.spellcheck = false;
    const row = el("div", "row");
    row.append(el("b", "grow", rt.name),
      btn("Run…", async () => { const x = await tool("run_routine", { name: rt.name, params: {} }); if (!x.pending) toast(x.text || x.error, !x.ok); }),
      btn("Edit steps", async () => {
        if (ta.hidden) { ta.hidden = false; return; }
        const s = await api("/api/routines/save", { name: rt.name, yaml: ta.value });
        toast(s.ok ? "Routine saved" : s.error, !s.ok);
      }));
    card.append(row, ta);
    box.append(card);
  }
  $("rec-stop").disabled = !r.recording;
  schedData = (await api("/api/schedules")).schedules;
  renderSchedules();
}
function renderSchedules() {
  const box = clear($("schedules"));
  schedData.forEach((s, i) => {
    const row = el("div", "sched-form");
    for (const [f, ph] of [["name", "name"], ["when", "every monday at 08:00"], ["task", "what to do"]]) {
      const inp = el("input"); inp.placeholder = ph; inp.value = s[f] || ""; inp.oninput = () => { s[f] = inp.value; };
      row.append(inp);
    }
    const on = el("input"); on.type = "checkbox"; on.checked = s.enabled !== false; on.title = "Enabled";
    on.onchange = () => { s.enabled = on.checked; };
    row.append(on, btn("✕", () => { schedData.splice(i, 1); renderSchedules(); }, "icon danger"));
    box.append(row);
  });
}
$("sched-add").onclick = () => { schedData.push({ name: "", when: "", task: "", enabled: true }); renderSchedules(); };
$("sched-save").onclick = async () => {
  const r = await api("/api/schedules/save", { schedules: schedData });
  toast(r.ok ? "Schedules saved" : r.error, !r.ok); if (r.ok) { schedData = r.schedules; renderSchedules(); }
};
$("rec-start").onclick = async () => {
  const r = await api("/api/routines/record", { name: $("rec-name").value.trim(), url: $("rec-url").value.trim() });
  toast(r.reply); loadRoutines();
};
$("rec-stop").onclick = async () => { const r = await api("/api/routines/record", { stop: true }); toast(r.reply); loadRoutines(); };
addTab("routines", "Routines", "🔁", loadRoutines);

/* ---- Logs -------------------------------------------------------------------------------------------------- */
async function loadLogs() {
  const r = await api("/api/logs?limit=200&q=" + encodeURIComponent($("log-q").value || ""));
  const box = clear($("logs"));
  box.append(el("p", "muted", `${r.total} matching entries (newest first)`));
  for (const x of r.records) {
    const row = el("div", "rec");
    row.append(el("span", "muted", x.time.slice(11, 19)), el("b", "", x.tool), el("span", "tag", x.decision),
      el("span", "", (x.result || "").slice(0, 200)));
    row.title = JSON.stringify(x.args);
    box.append(row);
  }
  const pf = await api("/api/perf");
  const perf = clear($("perf"));
  if (!pf.tools.length) perf.append(el("p", "muted", "No tool timings yet."));
  for (const t of pf.tools.slice(0, 25)) {
    const row = el("div", "rec");
    row.append(el("b", "", t.tool), el("span", "num", `${t.calls} calls`), el("span", "num", `avg ${t.avg_ms} ms`),
      el("span", "num", `p95 ${t.p95_ms} ms`), el("span", t.failed ? "tag" : "muted", `${t.failed} failed`));
    perf.append(row);
  }
  const e = await api("/api/escalations");
  const list = clear($("escalations"));
  if (!e.notes.length) list.append(el("p", "muted", "No escalation notes."));
  for (const n of e.notes) list.append(btn(n, async () => { $("esc-out").textContent = (await api("/api/escalations?name=" + encodeURIComponent(n))).text; }));
}
let logT = null;
$("log-q").addEventListener("input", () => { clearTimeout(logT); logT = setTimeout(loadLogs, 300); });
addTab("logs", "Logs", "📜", loadLogs);
