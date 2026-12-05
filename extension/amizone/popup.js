/* Friday for Amizone popup (Phase 36). No storage permission: the last-sync time comes from Friday itself. */
const $ = (id) => document.getElementById(id);
let tabId = null;

function fmt(t) {
  if (!t) return "never";
  const s = (Date.now() / 1000 - t);
  if (s < 90) return "just now";
  if (s < 5400) return Math.round(s / 60) + " min ago";
  if (s < 129600) return Math.round(s / 3600) + " h ago";
  return new Date(t * 1000).toLocaleString();
}

function counts(c) {
  const parts = Object.entries(c || {}).map(([k, n]) => `${n} ${k}`);
  return parts.length ? parts.join(", ") : "nothing readable";
}

function showReply(r) {
  if (!r) return;
  if (!r.ok) { $("status").textContent = r.error || "failed"; return; }
  if (r.note) { $("status").textContent = r.note; return; }
  const where = r.queued ? (r.friday_running === false ? " (Friday isn't running; it will read it when it starts)"
                                                        : " (queued for Friday)") : "";
  $("status").textContent = (r.stored ? "Reached Friday and saved ✓ " : "Sent: ") + counts(r.counts)
    + (r.changes ? `, ${r.changes} changes` : "") + where;
  if (r.status && r.status.last_sync) $("last").textContent = fmt(r.status.last_sync);
}

function msg(cmd, extra = {}) { return chrome.runtime.sendMessage({ cmd, tabId, ...extra }); }

async function poll() {
  const p = await msg("progress");
  if (p.line) $("status").textContent = p.line;
  const ul = $("done"); ul.textContent = "";
  for (const d of p.done || []) {
    const li = document.createElement("li");
    li.className = d.ok ? "ok" : "bad";
    li.textContent = `${d.label}: ` + (d.ok ? counts(d.counts) + (d.stored ? " · saved ✓" : " · waiting") : (d.note || "failed"));
    ul.append(li);
  }
  $("send-all").disabled = $("send-page").disabled = p.running || tabId === null;
  if (p.running) setTimeout(poll, 600);
  else refreshStatus();
}

function showLink(r) {
  const d = $("link");
  if (!r || !r.ok) { d.className = "bad"; d.textContent = "Not connected. " + ((r && r.error) || "No answer from Friday's helper."); return; }
  d.className = r.friday_running ? "ok" : "warn";
  d.textContent = r.friday_running ? "Connected. Friday is running."
    : "Helper works, but Friday isn't running. Pages will wait until you start Friday.";
  if (r.next) d.textContent += ` Next automatic sync: ${new Date(r.next).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`
    + (r.live ? " (live link on)." : " (live link off).");   /* Phase 50 */
}

async function refreshStatus() {
  const r = await msg("status");
  showLink(r);
  if (r && r.ok) $("last").textContent = fmt(r.status && r.status.last_sync);
  else if (r && r.error && $("status").textContent === "–") $("status").textContent = r.error;
}

(async function init() {
  msg("seen");
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const onAmizone = tab && tab.url && tab.url.startsWith("https://s.amizone.net/");
  tabId = onAmizone ? tab.id : null;
  $("where").textContent = onAmizone ? "This tab is Amizone." : "Open s.amizone.net and log in, then click the icon again.";
  $("send-page").onclick = async () => {
    $("status").textContent = "Sending…";
    showReply(await msg("sendPage"));
  };
  $("send-all").onclick = async () => { await msg("sendAll"); poll(); };
  poll();
})();
