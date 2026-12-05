/* Friday panel — Phase 27: the Amizone tab. Attendance with colour bars and a bunk counter per course, a what-if
   slider, marks, today's and the week's timetable, upcoming deadlines and notices. All text from the site is shown
   with textContent only. */
"use strict";

function bar(percent, level, threshold) {
  const w = el("div", "bar " + level);
  const fill = el("div", "fill"); fill.style.setProperty("--w", Math.min(100, percent) + "%");
  const mark = el("div", "mark"); mark.style.setProperty("--w", (threshold * 100) + "%");
  w.append(fill, mark);
  return w;
}

function whatIf(c) {
  const box = el("div", "whatif");
  const miss = el("input"); miss.type = "range"; miss.min = 0; miss.max = 20; miss.value = 0;
  const go = el("input"); go.type = "range"; go.min = 0; go.max = 20; go.value = 0;
  const out = el("span", "num");
  const upd = () => {
    const a = c.attended + +go.value, t = c.total + +go.value + +miss.value;
    out.textContent = `skip ${miss.value}, attend ${go.value} → ${(t ? 100 * a / t : 100).toFixed(1)}%`;
  };
  miss.oninput = upd; go.oninput = upd; upd();
  box.append(el("label", "", "Skip"), miss, el("label", "", "Attend"), go, out);
  return box;
}

async function loadAmizone() {
  const d = await api("/api/amizone");
  const box = clear($("amizone-body"));
  const st = d.status, top = el("div", "row");
  const when = st.last_sync ? new Date(st.last_sync * 1000).toLocaleString() : "never";
  top.append(el("span", "grow muted", `Last sync: ${when}` + (st.last_error ? ` · ${st.last_error}` : "") +
    (st.needs_user ? " · needs you to log in once" : "")),
    btn(st.running ? "Syncing…" : "Sync now", async () => { await api("/api/amizone/sync", {}); toast("Checking Amizone…"); }, "primary"));
  box.append(top);
  /* Phase 36: the extension is the main way in; extension-only mode needs no saved password */
  const src = el("div", "row"), sel = el("select");
  for (const [v, label] of [["both", "Extension + background scraper"], ["extension", "Extension only (no saved password)"]]) {
    const o = el("option", "", label); o.value = v; o.selected = d.mode === v; sel.append(o);
  }
  sel.onchange = async () => { const r = await setPref("amizone.mode", sel.value); if (r.ok) loadAmizone(); };
  sel.setAttribute("aria-label", "Where Amizone data comes from");
  src.append(el("span", "muted", "Data from"), sel, el("span", "grow muted", d.source ? `last: ${d.source}` : ""));
  box.append(src);
  if (d.mode === "extension" && d.set_up) box.append(el("p", "muted", "A login is still saved. To remove it: .venv\\Scripts\\python -m friday.amizone.setup --forget"));
  if (d.mode !== "extension" && !d.set_up) box.append(el("p", "muted", "Use the Friday for Amizone extension (Send all), or save a login for the background scraper: .venv\\Scripts\\python -m friday.amizone.setup"));

  const att = el("div", "card"); att.append(el("h3", "", "Attendance"));
  if (!d.courses.length) att.append(el("p", "muted", "No data yet."));
  for (const c of d.courses) {
    const row = el("div", "course");
    const head = el("div", "row");
    head.append(el("b", "", c.code), el("span", "grow muted", c.name || ""),
      el("span", "num", `${c.attended}/${c.total} · ${c.percent}%`));
    const bunk = c.must_attend ? el("span", "tag bad", `attend next ${c.must_attend}`) :
      el("span", "tag", `can miss ${c.can_miss}`);
    const thr = el("input"); thr.type = "number"; thr.min = 50; thr.max = 100; thr.value = Math.round(c.threshold * 100);
    thr.className = "auto-w"; thr.title = "Threshold %";
    thr.onchange = async () => { const r = await api("/api/amizone/threshold", { course: c.code, percent: +thr.value }); toast(r.text, !r.ok); loadAmizone(); };
    head.append(bunk, thr);
    const det = el("details"); det.append(el("summary", "", "What if…"), whatIf(c));
    row.append(head, bar(c.percent, c.level, c.threshold), det);
    att.append(row);
  }

  const due = el("div", "card"); due.append(el("h3", "", "Upcoming deadlines"));
  if (!d.upcoming.length) due.append(el("p", "muted", "Nothing due."));
  for (const a of d.upcoming) {
    const left = (a.due_t * 1000 - Date.now()) / 3600000;
    due.append(el("p", left < 24 ? "warn" : "", `${a.due} · ${a.code} ${a.kind}: ${a.title}`));
  }
  const tt = el("div", "card"); tt.append(el("h3", "", "Today"));
  if (!d.today.length) tt.append(el("p", "muted", "No classes today."));
  for (const r of d.today) tt.append(el("p", "num", `${r.start}–${r.end_}  ${r.code}  ${r.room || ""}`));
  const wk = el("details"); wk.append(el("summary", "", "This week"));
  for (const r of d.week) wk.append(el("p", "num", `${r.day} ${r.start}–${r.end_}  ${r.code}  ${r.room || ""}`));
  tt.append(wk);
  const mk = el("div", "card"); mk.append(el("h3", "", "Marks"));
  if (!d.marks.length) mk.append(el("p", "muted", "No marks yet."));
  for (const m of d.marks) mk.append(el("p", "", `${m.code} ${m.item}: ${m.score}/${m.max}`));
  const nt = el("div", "card"); nt.append(el("h3", "", "Notices"));
  if (!d.notices.length) nt.append(el("p", "muted", "No notices."));
  for (const n of d.notices) nt.append(el("p", "", `${n.date || ""} ${n.title}`));
  box.append(att, due, tt, mk, nt);
  if (typeof amizoneExtras === "function") amizoneExtras(d, box);      /* Phase 50: amizone2.js */
}
addTab("amizone", "Amizone", "", loadAmizone);
addCommand("Check Amizone now", async () => { await api("/api/amizone/sync", {}); toast("Checking Amizone…"); });
addCommand("Open Amizone tab", () => show("amizone"));
