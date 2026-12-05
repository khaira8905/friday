/* Phase 50: the Amizone tab's live-extension cards: automatic sync times and the weekly summary, "Log in to Amizone",
   faculty feedback (Friday fills, you press Submit), and assignments you mark ungraded (drafts only for those).
   Text from the site is shown with textContent only. */
"use strict";

function syncCard(x) {
  const card = el("div", "card"); card.append(el("h3", "", "Automatic sync"));
  const link = x.connected ? "The extension is connected (live)." : x.seen ? "The extension isn't connected now (Chrome closed?)."
    : "The extension hasn't connected yet: load it in Chrome (chrome://extensions > Load unpacked > Friday\\extension\\amizone).";
  card.append(el("p", x.connected ? "secondary" : "warn", link + (x.last_sync ? ` Last sync through it: ${new Date(x.last_sync * 1000).toLocaleString()}.` : "")));
  if (x.problem === "logged_out") card.append(el("p", "warn", "Amizone logged you out at the last sync."));
  if (x.problem === "challenge") card.append(el("p", "warn", "Amizone showed a human check: finish it in Chrome."));
  const times = el("input"); times.value = x.times.join(", "); times.className = "auto-w num"; times.setAttribute("aria-label", "Sync times");
  const weekly = el("input"); weekly.value = x.weekly; weekly.className = "auto-w"; weekly.setAttribute("aria-label", "Weekly summary");
  card.append(field("Sync every day at (IST, comma separated)", times), field("Weekly summary (day and time)", weekly),
    field("Send the weekly summary", checkbox(x.weekly_on, (v) => api("/api/amizone/times", { weekly_on: v }))));
  const row = el("div", "row");
  row.append(btn("Save times", async () => {
    const r = await api("/api/amizone/times", { times: times.value, weekly: weekly.value });
    toast(r.ok ? "Saved. The extension's alarms follow within a minute." : r.error, !r.ok);
  }, "primary"), btn("Log in to Amizone", async () => { const r = await api("/api/amizone/login", {}); toast(r.text, !r.ok); }));
  card.append(row);
  if (x.weekly_text) { const det = el("details"); det.append(el("summary", "", "Last weekly summary"), el("pre", "out", x.weekly_text)); card.append(det); }
  return card;
}

function feedbackCard(x) {
  const card = el("div", "card"); card.append(el("h3", "", "Faculty feedback"),
    el("p", "secondary", "Choose a rating and comment for each faculty. Friday fills every pending form in Chrome and stops before Submit: you check and press it."));
  const last = Object.fromEntries((x.feedback_last || []).map((f) => [f.faculty, f]));
  const rows = [];
  for (const name of x.faculty) {
    const r = el("div", "row"), rate = select([["5", "5 Excellent"], ["4", "4 Very good"], ["3", "3 Good"], ["2", "2 Average"], ["1", "1 Poor"]],
      String((last[name] || {}).rating || 5), () => {});
    const c = el("input"); c.placeholder = "comment (optional)"; c.value = (last[name] || {}).comment || "";
    r.append(el("span", "grow", name), rate, c); rows.push([name, rate, c]); card.append(r);
  }
  if (!x.faculty.length) card.append(el("p", "secondary", "No faculty names yet: they come with the next sync of My Courses."));
  const same = checkbox(false, () => {});
  card.append(field("Same as last time", same), btn("Fill feedback forms…", async () => {
    const body = same.checked ? { same_as_last: true } : { forms: rows.map(([faculty, rate, c]) => ({ faculty, rating: +rate.value, comment: c.value })) };
    const r = await api("/api/amizone/feedback", body); toast(r.ok ? "Check the approval card: it shows every rating first." : r.error, !r.ok);
  }, "primary"));
  return card;
}

function assignmentsCard(d, x) {
  const card = el("div", "card"); card.append(el("h3", "", "Assignments"),
    el("p", "secondary", "Every assignment counts as graded. Tick “ungraded” only for practice work you know is ungraded; Friday writes a draft (marked Draft for review) only for those. Nothing is ever uploaded or submitted."));
  const marked = new Set(x.ungraded || []);
  for (const a of d.upcoming) {
    const r = el("div", "row"), on = marked.has(a.id);
    r.append(el("span", "grow", `${a.code} ${a.kind}: ${a.title} · due ${a.due}`),
      field("ungraded", checkbox(on, async (v) => { const res = await api("/api/amizone/ungraded", { id: a.id, on: v }); if (!res.ok) toast(res.error, true); loadAmizone(); })));
    if (on) r.append(btn("Write draft", async () => { await api("/api/amizone/draft", { id: a.id }); toast("Writing the draft… it will say where it saved it."); }));
    card.append(r);
  }
  if (!d.upcoming.length) card.append(el("p", "secondary", "No upcoming assignments."));
  return card;
}

function amizoneExtras(d, box) {
  if (!d.ext) return;
  box.insertBefore(syncCard(d.ext), box.children[2] || null);
  box.append(feedbackCard(d.ext), assignmentsCard(d, d.ext));
}
addCommand("Log in to Amizone", async () => { const r = await api("/api/amizone/login", {}); toast(r.text, !r.ok); });
