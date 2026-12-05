/* Phase 48: power profile (Eco / Balanced / Performance / Auto), the calm orb and the heat guard, shown at the top of
   Settings > Models & usage. Text from the server is shown with textContent only. */
"use strict";

async function powerCard() {
  const d = await api("/api/power");
  const card = el("div", "card"); card.id = "power-card";
  card.append(el("h3", "", "Power profile"));
  const seg = el("div", "seg"); seg.setAttribute("role", "radiogroup"); seg.setAttribute("aria-label", "Power profile");
  for (const [k, label] of [["auto", "Auto"], ["eco", "Eco"], ["balanced", "Balanced"], ["performance", "Performance"]]) {
    const b = btn(label, async () => { const r = await api("/api/power", { profile: k }); toast(r.reply, !r.ok); loadPower(); });
    b.setAttribute("role", "radio"); b.setAttribute("aria-checked", String(d.chosen === k)); seg.append(b);
  }
  const p = d.profiles[d.current];
  card.append(seg, el("p", "secondary", `Now: ${d.label}${d.on_battery ? " · on battery" : " · plugged in"}. ` +
    `Local models ${p.local ? "allowed" : "off unless you pick a local mode"} · Ollama ${p.threads} threads · orb ${d.orb_fps} fps · ` +
    `voice: ${p.voice === "sapi" ? "Windows" : p.voice} · speech model: ${p.whisper} · ` +
    `background jobs: ${p.jobs.length ? p.jobs.join(", ") : "paused"}${p.efficiency ? " · Efficiency mode" : ""}.`));
  if (d.cooling_until > 0) card.append(el("p", "warn", `Cooling down: Eco for ${Math.ceil(d.cooling_until / 60)} more minutes (${d.heat.last_reason || "high CPU"}).`));
  else if (d.heat && d.heat.system_cpu != null) card.append(el("p", "secondary", `Heat guard: Friday + Ollama ${d.heat.friday_cpu}% · ` +
    `laptop ${d.heat.system_cpu}%` + (d.heat.temp_c != null ? ` · CPU ${Math.round(d.heat.temp_c)} °C` : "") + "."));
  const prefs = F.state.prefs || {};
  card.append(field("Still orb (no animation at all)", checkbox(d.still, (v) => setPref("orb.still", v))),
    field("Clicking the orb opens", select([["quick", "Quick Ask"], ["panel", "The full panel"]], prefs["orb.click"] || "quick",
      (v) => setPref("orb.click", v))));
  return card;
}
async function loadPower() {
  const sec = $("v-mode"); if (!sec) return;
  const old = $("power-card"), card = await powerCard();
  if (old) old.replaceWith(card); else sec.prepend(card);
}
onState(() => { if (F.current === "mode" && !$("power-card")) loadPower(); });
addCommand("Power profile: Eco", () => api("/api/power", { profile: "eco" }).then((r) => toast(r.reply)));
addCommand("Power profile: Balanced", () => api("/api/power", { profile: "balanced" }).then((r) => toast(r.reply)));
addCommand("Power profile: Performance", () => api("/api/power", { profile: "performance" }).then((r) => toast(r.reply)));
addCommand("Power profile: Auto", () => api("/api/power", { profile: "auto" }).then((r) => toast(r.reply)));
