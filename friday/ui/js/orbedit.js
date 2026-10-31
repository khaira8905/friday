/* Friday panel — Phase 28: theme swatches (16 themes + Custom with up to three colours) and the orb editor: size,
   opacity, speed, particle density, spike length, glow, ring count, intensity, fps cap, always on top, click-through,
   hide in full-screen apps, per-state colours, and saved presets. Every change is a validated pref; the orb follows. */
"use strict";

const ORB_STATES = ["idle", "listening", "thinking", "speaking", "approval", "browser", "error", "paused"];
const SLIDERS = [["orb.opacity", "Opacity", 0.3, 1, 0.05, 1], ["orb.speed", "Rotation speed", 0.2, 2, 0.05, 1],
  ["orb.density", "Particle density", 0, 2, 0.1, 1], ["orb.spike", "Spike length", 0.3, 2, 0.1, 1],
  ["orb.glow", "Glow strength", 0, 2, 0.1, 1], ["orb.rings", "Rings", 0, 3, 1, 3],
  ["orb.intensity", "Animation intensity", 0, 2, 0.1, 1], ["orb.fps", "FPS cap", 5, 30, 1, 30]];

function slider(key, label, lo, hi, step, def, p) {
  const r = el("input"); r.type = "range"; r.min = lo; r.max = hi; r.step = step; r.value = p[key] ?? def;
  const out = el("span", "num", String(r.value));
  let t = null;
  r.oninput = () => { out.textContent = r.value; clearTimeout(t); t = setTimeout(() => setPref(key, +r.value), 250); };
  const w = el("div", "row"); w.append(el("label", "grow", label), r, out);
  return w;
}

async function lookCard(p) {
  const look = el("div", "card"); look.append(el("h3", "", "Look"));
  const list = await api("/api/themes");
  const current = p["ui.theme"] || list.default;
  const pick = async (name, accent) => {    // live preview first, then remember the choice (the orb follows)
    const prev = await api("/api/theme?name=" + name + (accent ? "&accent=" + encodeURIComponent(accent) : ""));
    applyTheme(prev.theme);
    if (accent) await setPref("ui.accent", accent);
    await setPref("ui.theme", name);
    loadSettings();
  };
  const sw = el("div", "swatches");
  for (const t of list.themes) {
    const b = btn("", () => pick(t.name), "swatch"); const i = el("i"); i.style.background = t.accent;
    b.append(i, el("span", "", t.label)); b.title = "particles: " + t.particles;
    b.setAttribute("aria-pressed", String(current === t.name)); sw.append(b);
  }
  const custom = el("div", "row");
  const cols = ["ui.accent", "ui.accent2", "ui.accent3"].map((k, n) => {
    const c = el("input"); c.type = "color"; c.value = p[k] || ["#ff8a3d", "#7a5cff", "#2ee6d6"][n]; c.className = "auto-w";
    c.onchange = async () => { await setPref(k, c.value); if (n === 0) pick("custom", c.value); else loadSettings(); };
    return c;
  });
  custom.append(el("label", "grow", "Custom (up to 3 colours)"), ...cols,
    btn(current === "custom" ? "Using custom" : "Use custom", () => pick("custom", cols[0].value)));
  look.append(sw, custom);
  look.append(field("Orb size", select([["small", "Small"], ["medium", "Medium"], ["large", "Large"]], p["orb.size"] || "medium",
    (v) => setPref("orb.size", v))));
  return look;
}

function orbCard(p) {
  const card = el("div", "card"); card.append(el("h3", "", "Orb editor"));
  for (const s of SLIDERS) card.append(slider(s[0], s[1], s[2], s[3], s[4], s[5], p));
  card.append(field("Always on top", checkbox(p["orb.on_top"] !== false, (v) => setPref("orb.on_top", v))));
  card.append(field("Click-through (clicks pass to the window below)", checkbox(!!p["orb.click_through"], (v) => {
    setPref("orb.click_through", v);
    if (v) toast("Click-through is on: use the tray menu or Ctrl+K to open Friday, and turn it off here.");
  })));
  card.append(field("Hide in full-screen apps (games, videos)", checkbox(p["orb.hide_fullscreen"] !== false,
    (v) => setPref("orb.hide_fullscreen", v))));
  const sc = el("details"); sc.append(el("summary", "", "Per-state colours"));
  const colors = Object.assign({}, p["orb.state_colors"] || {});
  for (const st of ORB_STATES) {
    const c = el("input"); c.type = "color"; c.value = colors[st] || "#000000"; c.className = "auto-w";
    c.onchange = () => { colors[st] = c.value; setPref("orb.state_colors", colors); };
    const clearB = btn("Theme", () => { delete colors[st]; setPref("orb.state_colors", colors); loadSettings(); });
    const r = el("div", "row"); r.append(el("label", "grow", st + (colors[st] ? "" : " (theme)")), c, clearB); sc.append(r);
  }
  card.append(sc);
  const pr = el("div", "row"), name = el("input"); name.placeholder = "preset name"; name.className = "auto-w";
  const presets = Object.keys(p["orb.presets"] || {});
  const sel = select([["", "Load a preset…"], ...presets.map((n) => [n, n])], "", async (v) => {
    if (!v) return; const r = await api("/api/orb/preset", { load: v }); toast(r.ok ? "Loaded " + v : r.error, !r.ok); loadSettings();
  });
  pr.append(name, btn("Save preset", async () => {
    const r = await api("/api/orb/preset", { save: name.value }); toast(r.ok ? "Saved" : r.error, !r.ok); loadSettings();
  }), sel);
  card.append(pr);
  return card;
}
