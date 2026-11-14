/* Friday's state drives the panel's motion (Round 9b).
   body[data-state] = idle | thinking | speaking | listening | attention | paused; neon.css hangs the header shimmer,
   the aurora drift, the Home orb and the amber Approvals pulse on it. While Friday speaks or listens, /api/live is
   sampled 8 times a second for the loudness, which feeds the header waveform and the Home orb. Nothing is sampled,
   and no timer runs, in any other state or while the window is hidden. */
"use strict";

const LIVE = { timer: 0, bars: [], hist: [] };
const STATE_WORDS = { idle: "idle", thinking: "thinking", speaking: "speaking", listening: "listening",
  attention: "waiting for your approval", paused: "paused" };
for (let i = 0; i < 18; i++) { const b = el("i"); $("wave").append(b); LIVE.bars.push(b); }

function panelState(s) {
  if (s.paused) return "paused";
  if (s.recording) return "listening";
  if (s.speaking) return "speaking";
  if ((s.pending || []).length || s.handoff) return "attention";
  return s.busy ? "thinking" : "idle";
}

async function sampleLevel() {
  if (document.hidden) return;
  let r;
  try { r = await api("/api/live"); } catch (e) { return; }
  LIVE.hist.push(r.level);
  if (LIVE.hist.length > LIVE.bars.length) LIVE.hist.shift();
  const off = LIVE.bars.length - LIVE.hist.length;
  LIVE.bars.forEach((b, i) => b.style.setProperty("--h", (0.12 + 0.88 * (i >= off ? LIVE.hist[i - off] : 0)).toFixed(2)));
  document.body.style.setProperty("--lvl", r.level.toFixed(2));
  if (!r.speaking && !r.recording) poll();              /* it ended between two state polls */
}

onState((s) => {
  const st = panelState(s), live = st === "speaking" || st === "listening";
  if (document.body.dataset.state !== st) document.body.dataset.state = st;
  $("status").textContent = s.paused ? "Paused" : s.busy ? "Working: " + (s.task || "") :
    st === "attention" ? "Waiting for your OK" : st === "idle" ? "Ready" : "Friday is " + STATE_WORDS[st];
  $("wave").hidden = !live;
  if (live && !LIVE.timer) LIVE.timer = setInterval(sampleLevel, 125);
  if (!live && LIVE.timer) {
    clearInterval(LIVE.timer); LIVE.timer = 0; LIVE.hist = [];
    LIVE.bars.forEach((b) => b.style.removeProperty("--h"));
    document.body.style.removeProperty("--lvl");
  }
  const tab = $("tab-inbox");
  if (tab) tab.classList.toggle("waiting", (s.pending || []).length > 0);
});
