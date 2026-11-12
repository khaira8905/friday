/* Friday for Amizone: background service worker (Phase 36).
 *
 * Talks to one thing only: Friday's native-messaging host on this laptop (com.friday.amizone). No network requests,
 * no remote code, no analytics. "Send all" steps through Amizone's own menu links in the user's current, logged-in
 * tab (Amizone loads each page into #Div_Partial in place), one page every few seconds.
 */
const HOST = "com.friday.amizone";
const ORIGIN = "https://s.amizone.net/";
const PAGES = [   /* the real menu links on s.amizone.net (assignments: by link text, if this Amizone has one) */
  { type: "attendance", href: "/Home", label: "Attendance (dashboard)" },
  { type: "courses", href: "/Academics/MyCourses", label: "My Courses" },
  { type: "results", href: "/Examination/Examination", label: "Results" },
  { type: "timetable", href: "/TimeTable/Home", label: "Time table" },
  { type: "assignments", text: "assign", label: "Assignments" }
];
const PAUSE_MS = 3000, LOAD_TIMEOUT_MS = 20000;

let progress = { running: false, line: "", done: [], last: null };

function native(msg) {
  return new Promise((resolve) => {
    chrome.runtime.sendNativeMessage(HOST, msg, (reply) => {
      if (chrome.runtime.lastError) resolve({ ok: false, error: "Friday's helper isn't set up on this PC (run "
        + "python -m friday.amizone.extension_setup): " + chrome.runtime.lastError.message });
      else resolve(reply || { ok: false, error: "no answer from Friday" });
    });
  });
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function amizoneTab(tabId) {
  const tab = await chrome.tabs.get(tabId);
  if (!tab.url || !tab.url.startsWith(ORIGIN)) throw new Error("Open Amizone (s.amizone.net) in this tab first.");
  return tab;
}

async function run(tabId, fn, args = []) {
  const [r] = await chrome.scripting.executeScript({ target: { tabId }, func: fn, args });
  return r ? r.result : null;
}

async function extract(tabId, pageType) {
  if (pageType) await run(tabId, (t) => { window.__fridayPageType = t; }, [pageType]);
  const [r] = await chrome.scripting.executeScript({ target: { tabId }, files: ["extract.js"] });
  return r ? r.result : null;
}

async function sendPage(tabId, pageType) {
  await amizoneTab(tabId);
  const page = await extract(tabId, pageType);
  if (!page) return { ok: false, error: "couldn't read this page" };
  const reply = await native(page);
  if (reply.ok && reply.changes) chrome.action.setBadgeText({ text: "new" });
  if (reply.ok) chrome.action.setBadgeBackgroundColor({ color: "#ff9933" });
  progress.last = { t: Date.now(), reply };
  return reply;
}

/* Click Amizone's own menu link and wait until #Div_Partial shows the new page. */
function clickMenu(href, textPart) {
  const links = [...document.querySelectorAll("a[href]")];
  const a = href ? links.find((l) => l.getAttribute("href") === href || l.getAttribute("href") === href + "/")
                 : links.find((l) => (l.textContent || "").toLowerCase().includes(textPart));
  if (!a) return { clicked: false };
  const box = document.getElementById("Div_Partial");
  window.__fridayBefore = box ? box.innerHTML.length + ":" + box.innerHTML.slice(0, 400) : null;
  a.click();
  return { clicked: true, partial: !!box };
}

function loaded() {
  const box = document.getElementById("Div_Partial");
  const busy = document.getElementById("lodingDiv");
  const spinning = busy && busy.offsetParent !== null && getComputedStyle(busy).display !== "none";
  if (!box || window.__fridayBefore === null) return document.readyState === "complete";
  const now = box.innerHTML.length + ":" + box.innerHTML.slice(0, 400);
  return !spinning && now !== window.__fridayBefore;
}

async function sendAll(tabId) {
  if (progress.running) return { ok: false, error: "already sending" };
  progress = { running: true, line: "Starting…", done: [], last: progress.last };
  try {
    await amizoneTab(tabId);
    for (const p of PAGES) {
      progress.line = `Opening ${p.label}…`;
      const c = await run(tabId, clickMenu, [p.href || "", p.text || ""]);
      if (!c || !c.clicked) { progress.done.push({ label: p.label, ok: false, note: "no such page on this Amizone" }); continue; }
      const end = Date.now() + LOAD_TIMEOUT_MS;
      await sleep(800);
      while (Date.now() < end && !(await run(tabId, loaded).catch(() => false))) await sleep(500);
      await sleep(1000);                                    /* let tables finish drawing */
      progress.line = `Sending ${p.label}…`;
      const reply = await sendPage(tabId, p.type).catch((e) => ({ ok: false, error: String(e.message || e) }));
      progress.done.push({ label: p.label, ok: !!reply.ok, counts: reply.counts || {}, stored: !!reply.stored,
        note: reply.error || reply.note || "" });
      if (!reply.ok && /isn't set up|host/i.test(reply.error || "")) break;
      await sleep(PAUSE_MS);                                /* gentle on Amizone */
    }
    const okN = progress.done.filter((d) => d.ok).length;
    const savedN = progress.done.filter((d) => d.stored).length;
    progress.line = `Done: ${okN} of ${progress.done.length} pages sent, ${savedN} saved by Friday`
      + (savedN < okN ? " (the rest are waiting for Friday to start)." : " ✓");
    return { ok: okN > 0, done: progress.done };
  } catch (e) {
    progress.line = String(e.message || e);
    return { ok: false, error: progress.line };
  } finally {
    progress.running = false;
  }
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (sender.id !== chrome.runtime.id || !msg || typeof msg.cmd !== "string") return false;
  const go = {
    sendPage: () => sendPage(msg.tabId).catch((e) => ({ ok: false, error: String(e.message || e) })),
    sendAll: () => { sendAll(msg.tabId); return Promise.resolve({ ok: true, started: true }); },
    progress: () => Promise.resolve(progress),
    status: () => native({ v: 1, kind: "status" }),
    seen: () => { chrome.action.setBadgeText({ text: "" }); return Promise.resolve({ ok: true }); }
  }[msg.cmd];
  if (!go) return false;
  go().then(reply);
  return true;   /* async reply */
});
