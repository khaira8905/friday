/* Friday for Amizone: background service worker (Phase 36, split into modules in Phase 50).
 *
 * Talks to one thing only: Friday's native-messaging host on this laptop (com.friday.amizone). No network requests,
 * no remote code, no analytics, no storage. The popup's "Send this page" / "Send all" work as before (sync.js); the
 * live link to Friday, its commands and the automatic sync times are in port.js.
 */
import { ORIGIN } from "./common.js";
import { connect, link, send, setTimes } from "./port.js";
import { backgroundSync, progress, sendAll, sendPage } from "./sync.js";

setTimes(link.times);             /* alarms are recreated every time the worker starts (defaults until Friday says) */
connect();                        /* the live port to Friday; reconnects with backoff if Friday's helper is missing */

chrome.runtime.onStartup.addListener(() => {});      /* Chrome started: the worker wakes, the lines above run */

/* The Friday button on Amizone pages (button.js, 2026-12-06): wake Friday (the host shows its Amizone tab, starting
 * Friday if needed), then read every Amizone page in a background tab and hand them to Friday. */
const PAGE_CMDS = ["button", "shareProgress"];        /* all an Amizone page's content script may ask for */
let share = { running: false, line: "", ok: null };
const tellFriday = (name, detail) => send({ v: 1, kind: "event", event: name, detail: String(detail || "").slice(0, 300) });

function shareLine(r) {
  if (r.ok) return `Shared with Friday ✓ ${r.pages || 0} pages` + ((r.saved || 0) < (r.pages || 0) ? " (Friday reads the rest as it starts)." : ".");
  if (r.logged_out) return "Log in to Amizone first, then click again.";
  if (r.handoff === "challenge") return "Amizone is showing a human check in a new tab. Finish it there, then click again.";
  return r.error || "Sharing didn't work.";
}

async function shareFromButton() {
  if (share.running || progress.running) return { ok: false, error: "Already sharing with Friday…" };
  share = { running: true, line: "Waking Friday…", ok: null };
  const woke = await send({ v: 1, kind: "wake" });
  if (!woke || !woke.ok) {
    share = { running: false, ok: false, line: (woke && woke.error) || "Friday's helper didn't answer." };
    return { ok: false, error: share.line };
  }
  share.line = woke.friday_running ? "Friday is open. Reading your Amizone…" : "Starting Friday. Reading your Amizone…";
  backgroundSync(tellFriday).then((r) => {
    if (r.ok) tellFriday("shared", `${r.pages || 0} pages, ${r.saved || 0} saved`);
    share = { running: false, ok: !!r.ok, line: shareLine(r) };
  }).catch((e) => { share = { running: false, ok: false, line: String((e && e.message) || e) }; });
  return { ok: true, started: !!woke.started };
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (sender.id !== chrome.runtime.id || !msg || typeof msg.cmd !== "string") return false;
  if (sender.tab) {                                   /* from a page (button.js), not the popup: two commands only */
    const onAmizone = sender.frameId === 0 && String(sender.url || "").startsWith(ORIGIN + "/");
    if (!onAmizone || !PAGE_CMDS.includes(msg.cmd)) return false;
  }
  const go = {
    button: () => shareFromButton(),
    shareProgress: () => Promise.resolve({ running: share.running, ok: share.ok,
      line: share.running && progress.running ? progress.line : share.line }),
    sendPage: () => sendPage(msg.tabId).catch((e) => ({ ok: false, error: String(e.message || e) })),
    sendAll: () => { sendAll(msg.tabId); return Promise.resolve({ ok: true, started: true }); },
    progress: () => Promise.resolve(progress),
    status: () => send({ v: 1, kind: "status" }).then((r) => ({ ...r, live: link.connected, next: link.next, times: link.times })),
    seen: () => { chrome.action.setBadgeText({ text: "" }); return Promise.resolve({ ok: true }); }
  }[msg.cmd];
  if (!go) return false;
  go().then(reply);
  return true;   /* async reply */
});
