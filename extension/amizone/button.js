/* Friday for Amizone: the Friday button (2026-12-06, user request).
 *
 * A small round button in the corner of every logged-in Amizone page. One click shares your Amizone with Friday on
 * this laptop (attendance, courses, results, timetable, assignments, read in a background tab) and brings Friday
 * forward on its Amizone tab, starting Friday if it isn't running. Hidden on the login page and on a human check.
 *
 * Only a real click counts (event.isTrusted): a page script can't press it. It reads nothing on the page except
 * whether a password box or a human check is showing (never what is typed), keeps its look in a closed shadow root,
 * writes text only with textContent, and talks only to this extension (two messages: "button" and "shareProgress").
 */
(() => {
  if (window.__fridayButton) return;
  window.__fridayButton = true;

  const CSS = `
    :host { all: initial; position: fixed; right: 20px; bottom: 20px; z-index: 2147483646; display: block;
            font: 13px/1.35 "Segoe UI", system-ui, sans-serif; }
    :host([data-hidden]) { display: none; }
    .orb { width: 52px; height: 52px; border-radius: 50%; border: 0; cursor: pointer; color: #fff;
           font: 700 22px/52px "Segoe UI", system-ui, sans-serif; text-align: center; padding: 0;
           background: radial-gradient(circle at 32% 30%, #ffd2a1, #ff9933 45%, #c2410c);
           box-shadow: 0 6px 18px rgba(194, 65, 12, .45); transition: transform .15s ease, box-shadow .15s ease; }
    .orb:hover { transform: scale(1.06); box-shadow: 0 8px 22px rgba(194, 65, 12, .55); }
    .orb:focus-visible { outline: 3px solid #1d4ed8; outline-offset: 3px; }
    .orb:disabled { cursor: progress; }
    :host([data-state="working"]) .orb { animation: pulse 1.2s ease-in-out infinite; }
    @keyframes pulse { 50% { box-shadow: 0 0 0 10px rgba(255, 153, 51, .18), 0 6px 18px rgba(194, 65, 12, .45); } }
    @media (prefers-reduced-motion: reduce) { :host([data-state="working"]) .orb { animation: none; } .orb { transition: none; } }
    .tip { position: absolute; right: 62px; bottom: 6px; width: max-content; max-width: 280px; padding: 8px 11px;
           border-radius: 10px; background: #1f2937; color: #f9fafb; box-shadow: 0 6px 18px rgba(0, 0, 0, .25); }
    .tip[hidden] { display: none; }
    :host([data-state="done"]) .tip { background: #14532d; }
    :host([data-state="error"]) .tip { background: #7f1d1d; }
  `;

  const host = document.createElement("div");
  host.id = "friday-amizone-button";
  host.dataset.state = "idle";
  const root = host.attachShadow({ mode: "closed" });
  const style = document.createElement("style");
  style.textContent = CSS;
  const tip = document.createElement("div");
  tip.className = "tip";
  tip.hidden = true;
  tip.setAttribute("role", "status");
  tip.setAttribute("aria-live", "polite");
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "orb";
  btn.textContent = "F";
  btn.title = "Friday: share my Amizone and open Friday";
  btn.setAttribute("aria-label", "Friday: share my Amizone with Friday and open Friday");
  root.append(style, tip, btn);

  let hideTimer = null;
  function show(state, text) {
    host.dataset.state = state;
    tip.textContent = text || "";
    tip.hidden = !text;
    btn.disabled = state === "working";
    clearTimeout(hideTimer);
    if (state === "done") hideTimer = setTimeout(() => { tip.hidden = true; host.dataset.state = "idle"; }, 8000);
  }

  /* Login page or Cloudflare check showing? Only whether they exist, never their contents. */
  function blocked() {
    const pw = document.querySelector("input[type=password]");
    if (pw && pw.offsetParent !== null) return true;
    const title = String(document.title || "").toLowerCase();
    return /just a moment|checking your browser|verify you are human|attention required/.test(title)
      || !!document.querySelector("#challenge-form, #cf-challenge-running, .cf-turnstile, iframe[src*='challenges.cloudflare.com']");
  }

  function place() {
    if (!document.body) return;
    if (!host.isConnected) document.body.append(host);
    host.toggleAttribute("data-hidden", blocked() && host.dataset.state !== "working");
  }

  const ask = (msg) => chrome.runtime.sendMessage(msg);
  const RELOADED = "Friday for Amizone was updated. Refresh this page, then click again.";

  async function poll() {
    let p;
    try { p = await ask({ cmd: "shareProgress" }); } catch (e) { show("error", RELOADED); return; }
    if (p && p.running) { show("working", p.line || "Sharing your Amizone with Friday…"); setTimeout(poll, 700); return; }
    show(p && p.ok ? "done" : "error", (p && p.line) || "Friday didn't answer.");
  }

  btn.addEventListener("click", async (e) => {
    if (!e.isTrusted || host.dataset.state === "working") return;     /* only the user's own click */
    show("working", "Waking Friday…");
    let r;
    try { r = await ask({ cmd: "button" }); } catch (err) { show("error", RELOADED); return; }
    if (!r || !r.ok) { show("error", (r && r.error) || "Friday's helper didn't answer."); return; }
    poll();
  });

  place();
  setInterval(place, 2000);           /* Amizone swaps pages in place; a cheap check keeps the button right */
})();
