/* Phase 51: wake word and double-clap workspace (Settings), demo mode (Settings), the study planner and the
   morning/evening brief times (Home). Text is always shown with textContent. */
"use strict";

async function r10Cards(p) {
  const s = await api("/api/listen"), wake = el("div", "card");
  wake.append(el("h3", "", "Wake word and double clap"),
    el("p", "secondary", `Both are off unless you turn them on, and paused in the Eco profile, while you're on a call or ` +
      `meeting, and in Focus, Do Not Disturb and Sleep. The wake phrase is “${s.phrase}” (a ready-made model: a custom ` +
      `“Hey Friday” needs training on a graphics card). Audio is never saved. The orb shows a blue dot while listening.`),
    field("Wake word (starts talking to Friday)", checkbox(s.wake_on, (v) => setPref("wake.enabled", v))),
    field("Double clap opens my workspace", checkbox(s.clap_on, (v) => setPref("clap.enabled", v))),
    el("p", "secondary", (s.listening ? "Listening now." : "Not listening now.") + (s.mic_busy ? " Another app is using the microphone." : "")));
  const ws = s.workspace, apps = el("input"), sites = el("input"), music = el("input");
  apps.value = (ws.apps || []).join(", "); sites.value = (ws.sites || []).join(", "); music.value = ws.music || "";
  music.placeholder = "https://… (optional)";
  const panelBox = checkbox(ws.panel !== false, () => {});
  wake.append(field("Apps", apps), field("Websites", sites), field("Music link", music), field("Open the Friday panel too", panelBox));
  const row = el("div", "row");
  row.append(btn("Save workspace", async () => {
    const split = (x) => x.value.split(",").map((v) => v.trim()).filter(Boolean);
    await setPref("clap.workspace", { apps: split(apps), sites: split(sites), music: music.value.trim(), panel: panelBox.checked });
    toast("Workspace saved");
  }, "primary"), btn("Open it now", async () => { await api("/api/workspace/test", {}); toast("Opening your workspace…"); }));
  wake.append(row);
  const demo = el("div", "card"), send = checkbox(false, () => {});
  demo.append(el("h3", "", "Demo mode"), el("p", "secondary", "A narrated tour under two minutes: opens an app, reads your attendance, " +
    "shows the bunk counter and makes a voice note. It is a dry run unless you tick the box: then the voice note goes only to your own WhatsApp (Message yourself)."),
    field("Send the voice note to myself", send),
    btn("Start the demo", async () => { const r = await api("/api/demo", { send: send.checked }); toast(r.reply); }, "primary"));
  return [wake, demo];
}

/* ---- Home: the study plan (drag a block onto another time) ------------------------------------------------- */
const PLAN = { day: "", data: null };
function slots(win) {
  const [a, b] = win.split("-").map((t) => { const [h, m] = t.split(":").map(Number); return h * 60 + m; });
  const out = []; for (let m = a; m < b; m += 30) out.push(`${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`);
  return out;
}
async function loadPlan() {
  const box = $("home-plan"); if (!box) return;
  const d = PLAN.data = await api("/api/planner"); PLAN.day = d.day;
  clear(box);
  const head = el("div", "row");
  head.append(el("span", "grow secondary", d.blocks.length ? `${d.blocks.length} study blocks today (${d.window}). Drag one to move it.`
    : "No plan yet. It uses your Amizone deadlines, your timetable and the exams you add."),
    btn(d.blocks.length ? "Plan again" : "Plan my day", async () => { await api("/api/planner/plan", { day: PLAN.day }); loadPlan(); }, "quiet"));
  box.append(head);
  const mins = (t) => { const [h, m] = t.split(":").map(Number); return h * 60 + m; };
  for (const t of slots(d.window)) {
    const row = el("div", "item plan-slot"); row.dataset.time = t;
    row.append(el("span", "meta num", t));
    for (const b of d.blocks.filter((x) => mins(x.start) >= mins(t) && mins(x.start) < mins(t) + 30)) {
      const chip = el("span", "body plan-block", `${b.start}–${b.end} ${b.title}`);
      chip.draggable = true; chip.dataset.id = b.id;
      chip.addEventListener("dragstart", (e) => e.dataTransfer.setData("text/plain", b.id));
      row.append(chip);
    }
    row.addEventListener("dragover", (e) => e.preventDefault());
    row.addEventListener("drop", async (e) => {
      e.preventDefault();
      const r = await api("/api/planner/move", { day: PLAN.day, id: e.dataTransfer.getData("text/plain"), start: row.dataset.time });
      if (!r.ok) toast(r.error, true); loadPlan();
    });
    box.append(row);
  }
  const ex = el("div", "row"), course = el("input"), date = el("input");
  course.placeholder = "Exam: course"; date.type = "date";
  ex.append(course, date, btn("Add exam", async () => {
    const r = await api("/api/planner/exam", { course: course.value, date: date.value }); toast(r.ok ? "Exam added" : r.error, !r.ok); if (r.ok) loadPlan();
  }, "quiet"));
  box.append(ex);
  for (const e of d.exams) box.append(line(`${e.course} exam`, "", e.date, null));
}
function briefTimes() {
  const box = $("home-brief-times"); if (!box || box.dataset.done) return; box.dataset.done = "1";
  const p = F.state.prefs || {}, m = el("input"), e = el("input"), speak = checkbox(!!p["brief.speak"], (v) => setPref("brief.speak", v));
  m.value = p["brief.morning"] ?? "08:00"; e.value = p["brief.evening"] ?? "21:00";
  for (const [i, k] of [[m, "brief.morning"], [e, "brief.evening"]]) { i.className = "auto-w num"; i.maxLength = 5; i.onchange = () => setPref(k, i.value.trim()); }
  box.append(el("label", "secondary", "Morning"), m, el("label", "secondary", "Evening"), e, el("label", "secondary", "Speak it"), speak);
}
onState(() => { if (F.current === "home") { briefTimes(); if (!PLAN.data) loadPlan(); } });
addCommand("Plan my day", async () => { await api("/api/planner/plan", {}); show("home"); loadPlan(); });
addCommand("Start the demo (dry run)", async () => { const r = await api("/api/demo", { send: false }); toast(r.reply); });
