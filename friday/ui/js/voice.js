"use strict";
/* Phase 39: Settings > Speech. Natural voice (Kokoro, built-in voices only) with preview; Windows voice as fallback. */

async function voiceCard(p) {
  const card = el("div", "card"); card.append(el("h3", "", "Speech"));
  const v = await api("/api/voices");
  const label = (x) => [x.id, x.name + " · " + x.group];
  const en = v.kokoro.filter((x) => x.lang !== "hi"), hi = v.kokoro.filter((x) => x.lang === "hi");
  const cur = { voice: p["voice.kokoro_voice"] || "af_heart", hi: p["voice.kokoro_voice_hi"] || "hf_alpha",
    mix: p["voice.kokoro_mix"] || "" };

  card.append(field("Voice engine", select([["kokoro", "Natural (Kokoro, on this laptop)"], ["sapi", "Windows voice"]],
    p["voice.engine"] || "kokoro", (x) => setPref("voice.engine", x))));

  if (!v.installed) {
    const note = el("p", "muted", "The natural voice is not installed yet (120 MB, downloaded once from GitHub and " +
      "checked before use). Until then Friday uses the Windows voice.");
    const b = btn("Download natural voice", async () => {
      const r = await api("/api/voice/install", {});
      if (!r.ok) return toast(r.error, true);
      b.disabled = true;
      const poll = setInterval(async () => {
        const s = (await api("/api/voices")).install;
        note.textContent = s.error ? "Download failed: " + s.error : "Downloading… " + s.progress;
        if (!s.running) { clearInterval(poll); if (!s.error) loadSettings(); else b.disabled = false; }
      }, 1000);
    }, "primary");
    card.append(note, b);
  } else {
    if (v.fallback) card.append(el("p", "muted", "The natural voice failed (" + v.fallback + "), so the Windows voice is in use. Preview tries it again."));
    card.append(field("English voice", select(en.map(label), cur.voice, (x) => { cur.voice = x; setPref("voice.kokoro_voice", x); })));
    card.append(field("Hindi voice", select(hi.map(label), cur.hi, (x) => { cur.hi = x; setPref("voice.kokoro_voice_hi", x); })));
    card.append(field("Blend English voice with", select([["", "No blend"], ...en.map(label)], cur.mix,
      (x) => { cur.mix = x; setPref("voice.kokoro_mix", x); })));
    const pct = slider("voice.kokoro_mix_percent", "Blend amount (%)", 0, 100, 5, 0, p);
    const speed = slider("voice.speed", "Speed", 0.5, 2, 0.1, 1, p);
    const val = (row) => +row.querySelector("input").value;
    const play = async (voice, mix) => {
      const r = await api("/api/voice/preview", { voice, mix, mix_percent: mix ? val(pct) : 0, speed: val(speed) });
      if (!r.ok) toast(r.error, true);
      else if (r.engine !== "kokoro") toast("Playing with the Windows voice (engine is set to Windows voice)");
    };
    const row = el("div", "row");
    row.append(btn("Preview English", () => play(cur.voice, cur.mix)), btn("Preview Hindi", () => play(cur.hi, "")),
      btn("Stop", () => api("/api/voice/stop", {})));
    card.append(pct, speed, row);
  }
  card.append(field("Stop talking when I start speaking", checkbox(p["voice.barge_in"] !== false, (x) => setPref("voice.barge_in", x))));
  card.append(el("p", "muted", "Pressing push-to-talk always stops Friday mid-sentence. The voice model loads when " +
    "Friday speaks and unloads after 3 idle minutes."));

  card.append(el("h3", "", "Windows voice (fallback)"));
  card.append(field("Voice", select([["", "Windows default"], ...v.voices.map((x) => [x, x])], p["voice.tts_voice"] || "",
    (x) => setPref("voice.tts_voice", x))));
  card.append(slider("voice.rate", "Speed", 100, 300, 5, 185, p));
  card.append(el("p", "muted", "Wake word: not available. Friday listens only while you hold push-to-talk " +
    "(an always-on microphone and wake-word model would break the RAM budget and keep the mic open)."));
  return card;
}
