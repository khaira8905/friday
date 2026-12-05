/* Friday for Amizone: shared pieces (Phase 50 split of background.js). Talks to one thing only: Friday's native host on
 * this laptop. No network requests, no remote code, no analytics, no storage. */
export const HOST = "com.friday.amizone";
export const ORIGIN = "https://s.amizone.net";
export const PAGES = [   /* the real menu links on s.amizone.net (assignments and feedback: by link text) */
  { type: "attendance", href: "/Home", label: "Attendance (dashboard)" },
  { type: "courses", href: "/Academics/MyCourses", label: "My Courses" },
  { type: "results", href: "/Examination/Examination", label: "Results" },
  { type: "timetable", href: "/TimeTable/Home", label: "Time table" },
  { type: "assignments", text: "assign", label: "Assignments" }
];
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/* An Amizone URL from a path Friday sends; anything that would leave the Amizone origin is refused. */
export function amizoneUrl(path) {
  const p = String(path || "/Home");
  if (!/^\/[A-Za-z0-9/_\-.?=&%]*$/.test(p) || p.startsWith("//")) throw new Error("not an Amizone path");
  const u = new URL(p, ORIGIN);
  if (u.origin !== ORIGIN) throw new Error("not an Amizone page");
  return u.href;
}

export async function run(tabId, fn, args = []) {
  const [r] = await chrome.scripting.executeScript({ target: { tabId }, func: fn, args });
  return r ? r.result : null;
}

export async function inject(tabId, file) {
  const [r] = await chrome.scripting.executeScript({ target: { tabId }, files: [file] });
  return r ? r.result : null;
}

/* Wait until a tab has finished loading (or the timeout passes). */
export function tabLoaded(tabId, timeoutMs = 30000) {
  return new Promise((resolve) => {
    let done = false;
    const on = (id, info) => { if (id === tabId && info.status === "complete") finish(true); };
    const finish = (ok) => { if (done) return; done = true; chrome.tabs.onUpdated.removeListener(on); resolve(ok); };
    chrome.tabs.onUpdated.addListener(on);
    chrome.tabs.get(tabId).then((t) => { if (t.status === "complete") finish(true); }).catch(() => finish(false));
    setTimeout(() => finish(false), timeoutMs);
  });
}

/* Click Amizone's own menu link and wait until #Div_Partial shows the new page. */
export function clickMenu(href, textPart) {
  const links = [...document.querySelectorAll("a[href]")];
  const a = href ? links.find((l) => l.getAttribute("href") === href || l.getAttribute("href") === href + "/")
                 : links.find((l) => (l.textContent || "").toLowerCase().includes(textPart));
  if (!a) return { clicked: false };
  const box = document.getElementById("Div_Partial");
  window.__fridayBefore = box ? box.innerHTML.length + ":" + box.innerHTML.slice(0, 400) : null;
  a.click();
  return { clicked: true, partial: !!box };
}

export function loaded() {
  const box = document.getElementById("Div_Partial");
  const busy = document.getElementById("lodingDiv");
  const spinning = busy && busy.offsetParent !== null && getComputedStyle(busy).display !== "none";
  if (!box || window.__fridayBefore === null) return document.readyState === "complete";
  const now = box.innerHTML.length + ":" + box.innerHTML.slice(0, 400);
  return !spinning && now !== window.__fridayBefore;
}

export async function waitPartial(tabId, ms = 20000) {
  const end = Date.now() + ms;
  await sleep(800);
  while (Date.now() < end && !(await run(tabId, loaded).catch(() => false))) await sleep(500);
  await sleep(1000);                                    /* let tables finish drawing */
}
