/* Friday for Amizone: the live connection to Friday and the automatic sync schedule (Phase 50).
 *
 * While Chrome runs, the service worker keeps one native-messaging port open to Friday's host (an open port keeps an
 * MV3 worker alive). Friday sends commands over it; each answer goes back with the command's id:
 *   ping, schedule {times}, sync, open {path, active}, fill_login {username, password}, fill_feedback {forms},
 *   brief {path}
 * There is no command to submit, upload or click "Log in"/"Submit", and every page is on https://s.amizone.net.
 * Sync times (IST, default 17:00 and 23:00) are chrome.alarms, recreated every time the worker starts; a slot missed by
 * at most 30 minutes (Chrome was closed) runs once when the worker comes back.
 */
import { HOST, clickMenu, inject, run, waitPartial } from "./common.js";
import { backgroundSync, openAmizone, setSender } from "./sync.js";

const DEFAULT_TIMES = ["17:00", "23:00"];
const IST_MS = 330 * 60000;
const CATCH_UP_MS = 30 * 60000;
let port = null, rid = 0, backoff = 2000, caughtUp = false;
const waiting = new Map();
export const link = { connected: false, times: DEFAULT_TIMES.slice(), next: 0, status: {} };

function oneShot(msg) {
  return new Promise((resolve) => {
    chrome.runtime.sendNativeMessage(HOST, msg, (reply) => {
      if (chrome.runtime.lastError) resolve({ ok: false, error: "Friday's helper isn't set up on this PC (run "
        + "python -m friday.amizone.extension_setup): " + chrome.runtime.lastError.message });
      else resolve(reply || { ok: false, error: "no answer from Friday" });
    });
  });
}

/* Messages to Friday: over the live port when there is one (answers matched by rid), else one-shot. */
export function send(msg) {
  if (!port) return oneShot(msg);
  const id = "r" + (++rid);
  return new Promise((resolve) => {
    waiting.set(id, resolve);
    port.postMessage({ ...msg, rid: id });
    setTimeout(() => { if (waiting.delete(id)) resolve({ ok: false, error: "no answer from Friday's helper" }); }, 20000);
  });
}
setSender(send);

function post(obj) { if (port) port.postMessage(obj); }
export function event(name, detail) { post({ v: 1, kind: "event", event: name, detail: String(detail || "").slice(0, 300) }); }

const COMMANDS = {
  ping: async () => ({ ok: true, version: chrome.runtime.getManifest().version, times: link.times, next: link.next }),
  schedule: async (a) => { await setTimes(a.times); return { ok: true, times: link.times, next: link.next }; },
  sync: async () => backgroundSync(event),
  open: async (a) => { const o = await openAmizone(a.path || "/Home", !!a.active); return { ok: true, tab: o.tabId, state: o.state }; },
  fill_login: async (a) => {
    const o = await openAmizone("/", true);
    if (o.state.challenge) return { ok: false, handoff: "challenge", error: "Amizone is showing a human check" };
    if (!o.state.login) return { ok: true, already: true };            /* already logged in */
    return run(o.tabId, (u, p) => window.__friday.fillLogin(u, p), [String(a.username || ""), String(a.password || "")]);
  },
  fill_feedback: async (a) => {
    const o = await openAmizone(a.path || "/Home", true);
    if (o.state.challenge || o.state.login) return { ok: false, logged_out: !!o.state.login, handoff: o.state.challenge ? "challenge" : "" };
    if (!a.path) {                                        /* find the feedback page by its menu link */
      const c = await run(o.tabId, clickMenu, ["", "feedback"]);
      if (!c || !c.clicked) return { ok: false, error: "no feedback page on this Amizone" };
      await waitPartial(o.tabId);
      await inject(o.tabId, "actions.js");
    }
    return run(o.tabId, (f) => window.__friday.fillFeedback(f), [Array.isArray(a.forms) ? a.forms : []]);
  },
  brief: async (a) => {
    const o = await openAmizone(a.path || "/Home", false);
    try { return await run(o.tabId, () => window.__friday.brief()); }
    finally { chrome.tabs.remove(o.tabId).catch(() => {}); }
  }
};

async function onMessage(m) {
  if (m && m.rid && waiting.has(m.rid)) { const r = waiting.get(m.rid); waiting.delete(m.rid); r(m); return; }
  if (!m || m.kind !== "cmd" || typeof m.cmd !== "string" || !COMMANDS[m.cmd]) return;
  let out;
  try { out = (await COMMANDS[m.cmd](m.args || {})) || { ok: false }; }
  catch (e) { out = { ok: false, error: String(e.message || e) }; }
  const { ok, error, ...data } = out;
  post({ v: 1, kind: "result", id: String(m.id).slice(0, 40), ok: !!ok, error: String(error || "").slice(0, 300), data });
}

export function connect() {
  try { port = chrome.runtime.connectNative(HOST); } catch (e) { port = null; retry(); return; }
  link.connected = true;
  port.onMessage.addListener(onMessage);
  port.onDisconnect.addListener(() => {
    port = null; link.connected = false;
    for (const r of waiting.values()) r({ ok: false, error: "Friday's helper closed" });
    waiting.clear(); retry();
  });
  send({ v: 1, kind: "hello", version: chrome.runtime.getManifest().version }).then((r) => {
    if (!r || !r.ok) return;
    backoff = 2000; link.status = r.status || {};
    if (Array.isArray(r.times)) setTimes(r.times).then(catchUp); else catchUp();
  });
}
function retry() { setTimeout(connect, backoff); backoff = Math.min(backoff * 2, 300000); }

/* The next time an IST clock time comes round, as a UTC timestamp. */
export function nextIST(hhmm, now = Date.now()) {
  const [h, m] = hhmm.split(":").map(Number);
  const ist = new Date(now + IST_MS);
  const t = Date.UTC(ist.getUTCFullYear(), ist.getUTCMonth(), ist.getUTCDate(), h, m) - IST_MS;
  return t > now + 30000 ? t : t + 86400000;
}

export async function setTimes(times) {
  const clean = (Array.isArray(times) ? times : []).filter((t) => /^([01]\d|2[0-3]):[0-5]\d$/.test(t)).slice(0, 6);
  link.times = clean.length ? clean : DEFAULT_TIMES.slice();
  for (const a of await chrome.alarms.getAll()) {
    if (a.name.startsWith("sync@") && !link.times.includes(a.name.slice(5))) await chrome.alarms.clear(a.name);
  }
  for (const t of link.times) await chrome.alarms.create("sync@" + t, { when: nextIST(t), periodInMinutes: 1440 });
  link.next = Math.min(...link.times.map((t) => nextIST(t)));
}

/* Chrome was closed at a sync time: run that sync once if it was missed by at most 30 minutes. */
function catchUp() {
  if (caughtUp) return;
  caughtUp = true;
  const now = Date.now(), last = (link.status.last_sync || 0) * 1000;
  const missed = link.times.some((t) => { const slot = nextIST(t, now) - 86400000; return now - slot <= CATCH_UP_MS && last < slot; });
  if (missed) backgroundSync(event);
}

chrome.alarms.onAlarm.addListener((a) => { if (a.name.startsWith("sync@")) backgroundSync(event); });
