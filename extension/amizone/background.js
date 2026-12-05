/* Friday for Amizone: background service worker (Phase 36, split into modules in Phase 50).
 *
 * Talks to one thing only: Friday's native-messaging host on this laptop (com.friday.amizone). No network requests,
 * no remote code, no analytics, no storage. The popup's "Send this page" / "Send all" work as before (sync.js); the
 * live link to Friday, its commands and the automatic sync times are in port.js.
 */
import { connect, link, send, setTimes } from "./port.js";
import { progress, sendAll, sendPage } from "./sync.js";

setTimes(link.times);             /* alarms are recreated every time the worker starts (defaults until Friday says) */
connect();                        /* the live port to Friday; reconnects with backoff if Friday's helper is missing */

chrome.runtime.onStartup.addListener(() => {});      /* Chrome started: the worker wakes, the lines above run */

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (sender.id !== chrome.runtime.id || !msg || typeof msg.cmd !== "string") return false;
  const go = {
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
