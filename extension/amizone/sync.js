/* Friday for Amizone: reading Amizone pages for Friday (Phase 36 "Send this page" / "Send all"; Phase 50 the automatic
 * sync in a background tab). Pages go to Friday's native host; nothing goes anywhere else. */
import { ORIGIN, PAGES, amizoneUrl, clickMenu, inject, run, sleep, tabLoaded, waitPartial } from "./common.js";

export const PAUSE_MS = 3000;
export let progress = { running: false, line: "", done: [], last: null };
let sender = null;            /* port.js sets this: the live port if Friday is connected, else one-shot messages */

export function setSender(fn) { sender = fn; }
export const native = (msg) => sender(msg);

async function amizoneTab(tabId) {
  const tab = await chrome.tabs.get(tabId);
  if (!tab.url || !tab.url.startsWith(ORIGIN + "/")) throw new Error("Open Amizone (s.amizone.net) in this tab first.");
  return tab;
}

async function extract(tabId, pageType) {
  if (pageType) await run(tabId, (t) => { window.__fridayPageType = t; }, [pageType]);
  return inject(tabId, "extract.js");
}

export async function sendPage(tabId, pageType) {
  await amizoneTab(tabId);
  const page = await extract(tabId, pageType);
  if (!page) return { ok: false, error: "couldn't read this page" };
  const reply = await native(page);
  if (reply.ok && reply.changes) chrome.action.setBadgeText({ text: "new" });
  if (reply.ok) chrome.action.setBadgeBackgroundColor({ color: "#ff9933" });
  progress.last = { t: Date.now(), reply };
  return reply;
}

export async function sendAll(tabId) {
  if (progress.running) return { ok: false, error: "already sending" };
  progress = { running: true, line: "Starting…", done: [], last: progress.last };
  try {
    await amizoneTab(tabId);
    for (const p of PAGES) {
      progress.line = `Opening ${p.label}…`;
      const c = await run(tabId, clickMenu, [p.href || "", p.text || ""]);
      if (!c || !c.clicked) { progress.done.push({ label: p.label, ok: false, note: "no such page on this Amizone" }); continue; }
      await waitPartial(tabId);
      progress.line = `Sending ${p.label}…`;
      const reply = await sendPage(tabId, p.type).catch((e) => ({ ok: false, error: String(e.message || e) }));
      progress.done.push({ label: p.label, ok: !!reply.ok, counts: reply.counts || {}, stored: !!reply.stored,
        note: reply.error || reply.note || "" });
      if (!reply.ok && /isn't set up|host/i.test(reply.error || "")) break;
      await sleep(PAUSE_MS);                              /* gentle on Amizone */
    }
    const okN = progress.done.filter((d) => d.ok).length;
    const savedN = progress.done.filter((d) => d.stored).length;
    progress.line = `Done: ${okN} of ${progress.done.length} pages sent, ${savedN} saved by Friday`
      + (savedN < okN ? " (the rest are waiting for Friday to start)." : " ✓");
    return { ok: okN > 0, pages: okN, saved: savedN };
  } catch (e) {
    progress.line = String(e.message || e);
    return { ok: false, error: progress.line };
  } finally {
    progress.running = false;
  }
}

/* Open an Amizone page in a tab (background unless `active`), wait for it, and load the page actions into it. */
export async function openAmizone(path, active = false) {
  const tab = await chrome.tabs.create({ url: amizoneUrl(path), active: !!active });
  await tabLoaded(tab.id);
  await inject(tab.id, "actions.js");
  const st = await run(tab.id, () => window.__friday.state());
  return { tabId: tab.id, state: st || {} };
}

/* The automatic sync: a background tab, never in the user's way. A login page or a human check is handed to the user
 * (the tab stays open for a human check so they can finish it); nothing is retried behind their back. */
export async function backgroundSync(event) {
  if (progress.running) return { ok: false, error: "already syncing" };
  event("sync_started", "");
  let tabId = null;
  try {
    const opened = await openAmizone("/Home", false);
    tabId = opened.tabId;
    if (opened.state.challenge || (opened.state.captcha && !opened.state.login)) {
      event("challenge", "Amizone is showing a human check in a background tab");
      tabId = null;                                       /* keep the tab: the user completes it */
      return { ok: false, handoff: "challenge" };
    }
    if (opened.state.login) {
      event("logged_out", "Amizone asked for a login");
      return { ok: false, logged_out: true };
    }
    const r = await sendAll(opened.tabId);
    event("sync_done", `${r.pages || 0} pages, ${r.saved || 0} saved`);
    return r;
  } catch (e) {
    event("sync_failed", String(e.message || e).slice(0, 200));
    return { ok: false, error: String(e.message || e) };
  } finally {
    if (tabId !== null) chrome.tabs.remove(tabId).catch(() => {});
  }
}
