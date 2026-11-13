/* The voice-note bubble (Round 9b): a play button, a waveform and the time. Used in chat replies, on the approval
   card (hear it before it is sent) and in the Settings list.
   The bars start as a stand-in shape derived from the note's id; once the audio is fetched they become the note's
   real loudness (decoded here with Web Audio). While it plays the bars fill left to right and the current bar lifts;
   clicking the bars seeks. One note plays at a time. If this browser can't decode the file it plays on the speakers
   through Friday instead. */
"use strict";

const VN = { current: null, bars: 44 };

function vnClock(sec) { const s = Math.max(0, Math.round(sec || 0)); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); }
function vnStandIn(id, n) {
  let h = 2166136261; const out = [];
  for (const c of String(id)) h = Math.imul(h ^ c.charCodeAt(0), 16777619);
  for (let i = 0; i < n; i++) { h = Math.imul(h ^ (h >>> 13), 1274126177); out.push(0.22 + ((h >>> 8) % 100) / 140); }
  return out;
}
function vnPeaks(buffer, n) {
  const d = buffer.getChannelData(0), size = Math.max(1, Math.floor(d.length / n)), out = [];
  let top = 0.001;
  for (let i = 0; i < n; i++) {
    let p = 0;
    for (let j = i * size, e = Math.min(d.length, j + size); j < e; j += 8) p = Math.max(p, Math.abs(d[j]));
    out.push(p); top = Math.max(top, p);
  }
  return out.map((p) => Math.max(0.12, p / top));
}

function voiceNotePlayer(id, seconds) {
  const box = el("span", "vn"), play = el("button", "play"), bars = el("span", "bars"), time = el("time", "", vnClock(seconds));
  play.type = "button"; play.title = "Play"; play.setAttribute("aria-label", "Play voice note"); play.append(icon("play", 14));
  const items = vnStandIn(id, VN.bars).map((h) => { const b = el("i"); b.style.height = Math.round(h * 100) + "%"; bars.append(b); return b; });
  box.append(play, bars, time);
  let audio = null, raf = 0, loading = null;
  const total = () => (audio && isFinite(audio.duration) && audio.duration) || seconds || 0;
  const setIcon = (name) => { clear(play).append(icon(name, 14)); play.title = name === "play" ? "Play" : "Pause"; };
  const paint = () => {
    const playing = audio && !audio.paused, k = total() ? audio.currentTime / total() : 0, at = Math.min(VN.bars - 1, Math.floor(k * VN.bars));
    items.forEach((b, i) => { b.classList.toggle("on", k > 0 && i <= at); b.classList.toggle("now", playing && i === at); });
    time.textContent = vnClock(k > 0 ? audio.currentTime : total());
    if (playing) raf = requestAnimationFrame(paint);
  };
  const load = () => loading || (loading = (async () => {
    const r = await api("/api/voicenote/audio?id=" + encodeURIComponent(id));
    if (!r.ok) { toast(r.error || "That voice note was deleted. Make it again to hear it.", true); loading = null; return false; }
    const bytes = Uint8Array.from(atob(r.b64), (c) => c.charCodeAt(0));
    audio = new Audio(URL.createObjectURL(new Blob([bytes], { type: r.mime })));
    audio.onplay = () => { box.classList.add("playing"); setIcon("pause"); cancelAnimationFrame(raf); paint(); };
    audio.onpause = () => { box.classList.remove("playing"); setIcon("play"); paint(); };
    audio.onended = () => { audio.currentTime = 0; paint(); };
    audio.onerror = () => { api("/api/voicenote/play", { id }); toast("Playing it on the speakers"); };
    try {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const buf = await ctx.decodeAudioData(bytes.buffer.slice(0));
      vnPeaks(buf, VN.bars).forEach((h, i) => { items[i].style.height = Math.round(h * 100) + "%"; });
      box.dataset.wave = "real"; ctx.close();
    } catch (e) { /* keep the stand-in shape; playback has its own fallback */ }
    return true;
  })());
  play.onclick = async () => {
    if (!(await load())) return;
    if (!audio.paused) { audio.pause(); return; }
    if (VN.current && VN.current !== audio) VN.current.pause();
    VN.current = audio;
    audio.play().catch(() => audio.onerror());
  };
  bars.onclick = async (e) => {
    if (!(await load()) || !total()) return;
    const r = bars.getBoundingClientRect();
    audio.currentTime = total() * Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)); paint();
  };
  box.load = load;
  return box;
}
