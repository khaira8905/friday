/* Friday panel — Phase 33: design settings applied as CSS variables, and the Design tab: theme gallery (light, dark,
   orb themes, saved), Auto (follows Windows light/dark), the orb's own theme, a colour picker per token with contrast
   warnings, typography, shape, motion, background, live preview, and saved themes (save, duplicate, rename, delete,
   export, import). */
"use strict";

function applyDesign(d) {
  if (!d) return;
  const r = document.documentElement, st = r.style;
  st.setProperty("--font", `"${d.font_text}", "Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif`);
  st.setProperty("--font-mono", `"${d.font_mono}", "Cascadia Mono", Consolas, monospace`);
  st.setProperty("--fs", d.base_size + "px"); st.setProperty("--lh", d.line_height);
  st.setProperty("--ls", d.letter_spacing + "px"); st.setProperty("--hw", d.heading_weight);
  st.setProperty("--radius", d.radius + "px"); st.setProperty("--bw", d.border + "px");
  st.setProperty("--shadow", d.shadow); st.setProperty("--speed", d.motion_speed);
  st.setProperty("--t", `${Math.round(180 / d.motion_speed)}ms cubic-bezier(.2, .7, .2, 1)`);
  Object.assign(r.dataset, { mono: d.mono_readouts ? "on" : "off", glass: d.glass ? "on" : "off", density: d.density,
    shape: d.radius >= 6 ? "round" : "sharp", motion: d.reduce_motion ? "reduce" : "on", effects: d.effects ? "on" : "off",
    intensity: d.motion_intensity });
  document.body.dataset.bg = d.background;
}
let lastDesign = "";
onState((s) => { const k = JSON.stringify(s.design); if (k !== lastDesign) { lastDesign = k; applyDesign(s.design); } });

let D = null, draft = null, checkT = null;

function previewTokens(t) {   /* live: recolour the panel with the draft before anything is saved */
  applyTheme({ ...F.state.theme, bg: t.bg, panel: t.surface, surface: t.surface, line: t.line, text: t.text, muted: t.muted,
    accent: t.accent, accent2: t.glow, glow: t.glow, ok: t.ok, warn: t.warn, bad: t.bad, mode: draft.mode });
  clearTimeout(checkT);
  checkT = setTimeout(async () => {
    const r = await api("/api/design/check", { tokens: t });
    const w = clear($("design-warn"));
    for (const p of r.problems) w.append(el("p", "", "⚠ " + p));
    if (!r.problems.length) w.append(el("p", "pass", "✓ All text passes WCAG AA contrast."));
  }, 250);
}

function swatchBtn(key, label, color, active) {
  const b = btn("", async () => { await setPref("ui.theme", key); loadDesign(); }, "swatch");
  const i = el("i"); i.style.background = color; b.append(i, el("span", "", label));
  b.setAttribute("aria-pressed", String(active)); return b;
}

function setting(key, label, input) { const w = el("div", "row"); w.append(el("label", "grow", label), input); return w; }
function saveSetting(k, v) {
  D.settings[k] = v; applyDesign(D.settings);
  clearTimeout(saveSetting.t); saveSetting.t = setTimeout(() => setPref("design.settings", D.settings), 300);
}
function rangeSetting(k, label, lo, hi, step) {
  const r = el("input"); r.type = "range"; r.min = lo; r.max = hi; r.step = step; r.value = D.settings[k];
  const out = el("span", "num", String(r.value));
  r.oninput = () => { out.textContent = r.value; saveSetting(k, +r.value); };
  const w = setting(k, label, r); w.append(out); return w;
}
function pickSetting(k, label, options) { return setting(k, label, select(options.map((o) => [o, o]), D.settings[k], (v) => saveSetting(k, v))); }
function boolSetting(k, label) { return setting(k, label, checkbox(D.settings[k], (v) => saveSetting(k, v))); }

async function loadDesign() {
  D = await api("/api/design");
  const fonts = (await api("/api/fonts")).fonts;
  draft = { label: "My theme", mode: (D.builtin.find((b) => b.key === D.shown) || {}).mode || "dark", tokens: { ...D.tokens } };
  const box = clear($("design-body"));

  const gal = el("div", "card"); gal.append(el("h3", "", "Themes"));
  for (const [title, list] of [["Light", D.builtin.filter((t) => t.mode === "light")], ["Dark", D.builtin.filter((t) => t.mode === "dark")]]) {
    gal.append(el("p", "muted", title)); const sw = el("div", "swatches");
    for (const t of list) sw.append(swatchBtn(t.key, t.label, t.tokens.accent, D.current === t.key)); gal.append(sw);
  }
  gal.append(el("p", "muted", "Orb themes (dark)")); const so = el("div", "swatches");
  for (const t of D.orb_themes) so.append(swatchBtn(t.key, t.label, t.accent, D.current === t.key)); gal.append(so);
  if (Object.keys(D.custom).length) {
    gal.append(el("p", "muted", "Saved")); const sc = el("div", "swatches");
    for (const [k, t] of Object.entries(D.custom)) sc.append(swatchBtn(k, t.label, t.tokens.accent, D.current === k)); gal.append(sc);
  }
  const all = [...D.builtin.map((t) => [t.key, t.label]), ...Object.entries(D.custom).map(([k, t]) => [k, t.label])];
  const auto = el("div", "row design-save");
  auto.append(btn(D.current === "auto" ? "Auto: on" : "Auto (follow Windows)", async () => { await setPref("ui.theme", "auto"); loadDesign(); }),
    el("span", "muted", "light:"), select(all, D.auto.light, (v) => setPref("ui.auto_light", v)),
    el("span", "muted", "dark:"), select(all, D.auto.dark, (v) => setPref("ui.auto_dark", v)));
  gal.append(auto, setting("orb", "Orb theme", select([["follow", "Follow the panel"], ...all, ...D.orb_themes.map((t) => [t.key, t.label])],
    D.orb_theme, (v) => setPref("orb.theme", v))));

  const ed = el("div", "card"); ed.append(el("h3", "", "Colours"));
  const grid = el("div", "token-grid");
  for (const k of D.tokens_list) {
    const c = el("input"); c.type = "color"; c.value = draft.tokens[k];
    const hex = el("span", "hex", draft.tokens[k]);
    c.oninput = () => { draft.tokens[k] = c.value; hex.textContent = c.value; previewTokens(draft.tokens); };
    const t = el("label", "token"); t.append(c, el("span", "", k), hex); grid.append(t);
  }
  const warn = el("div", "warnings"); warn.id = "design-warn";
  const pv = el("div", "preview");
  pv.append(el("b", "", "Preview — "), el("span", "", "body text, "), el("span", "muted", "muted text, "),
    btn("Accent button", () => {}, "primary"), el("span", "chip ok-c", "success"), el("span", "chip warn-c", "warning"), el("span", "chip bad-c", "danger"));
  const name = el("input"); name.placeholder = "theme name"; name.className = "auto-w";
  const mode = select([["dark", "dark"], ["light", "light"]], draft.mode, (v) => { draft.mode = v; previewTokens(draft.tokens); });
  const saveRow = el("div", "row design-save");
  saveRow.append(name, mode, btn("Save as theme", async () => {
    const r = await api("/api/design/theme", { key: name.value, theme: { ...draft, label: name.value || "My theme" } });
    toast(r.ok ? "Saved" : r.error, !r.ok); if (r.ok) { await setPref("ui.theme", name.value.toLowerCase().replace(/[^a-z0-9_-]/g, "")); loadDesign(); }
  }, "primary"), btn("Export", async () => {
    if (pyapi()) { const r = await pyapi().export_theme(JSON.stringify({ ...draft, label: name.value || draft.label }, null, 2)); toast(r.ok ? "Exported to " + r.path : r.error, !r.ok); }
  }), btn("Import", async () => {
    if (!pyapi()) return; const r = await pyapi().import_theme();
    if (!r.ok) { toast(r.error, true); return; }
    Object.assign(draft, r.theme); loadDesignDraft(r.theme);
  }));
  const savedOps = el("div", "row");
  const keys = Object.keys(D.custom);
  if (keys.length) {
    const pick = select(keys.map((k) => [k, D.custom[k].label]), keys.includes(D.current) ? D.current : keys[0], () => {});
    const to = el("input"); to.placeholder = "new name"; to.className = "auto-w";
    savedOps.append(el("span", "muted", "Saved theme:"), pick, to,
      btn("Duplicate", async () => { const r = await api("/api/design/theme", { key: to.value, theme: D.custom[pick.value] }); toast(r.ok ? "Duplicated" : r.error, !r.ok); loadDesign(); }),
      btn("Rename", async () => { const r = await api("/api/design/theme", { rename: { key: pick.value, to: to.value, label: to.value } }); toast(r.ok ? "Renamed" : r.error, !r.ok); loadDesign(); }),
      btn("Delete", async () => { const r = await api("/api/design/theme", { delete: pick.value }); toast(r.ok ? "Deleted" : r.error, !r.ok); loadDesign(); }));
  }
  ed.append(grid, warn, pv, saveRow, savedOps);

  const ty = el("div", "card"); ty.append(el("h3", "", "Typography"));
  ty.append(setting("ft", "Text font", select(fonts.map((f) => [f, f]), D.settings.font_text, (v) => saveSetting("font_text", v))),
    setting("fm", "Numbers font", select(fonts.map((f) => [f, f]), D.settings.font_mono, (v) => saveSetting("font_mono", v))),
    rangeSetting("base_size", "Base size (px)", 11, 18, 0.5), rangeSetting("line_height", "Line height", 1.1, 1.9, 0.05),
    rangeSetting("letter_spacing", "Letter spacing (px)", -0.5, 2, 0.1), rangeSetting("heading_weight", "Heading weight", 300, 900, 100),
    boolSetting("mono_readouts", "Monospace readouts"));
  const sh = el("div", "card"); sh.append(el("h3", "", "Shape, motion, background"));
  sh.append(rangeSetting("radius", "Corner radius (0 = sharp HUD)", 0, 24, 1), rangeSetting("border", "Border thickness", 0, 3, 1),
    pickSetting("density", "Spacing", ["compact", "comfortable", "roomy"]), rangeSetting("shadow", "Shadow strength", 0, 1, 0.05),
    boolSetting("glass", "Glass blur"), rangeSetting("motion_speed", "Animation speed", 0.25, 2, 0.05),
    rangeSetting("motion_intensity", "Animation intensity", 0, 2, 0.1), boolSetting("reduce_motion", "Reduce motion"),
    boolSetting("effects", "Cursor and interaction effects"), pickSetting("background", "Background", ["aurora", "plain", "grid", "dots", "noise", "gradient"]),
    btn("Reset design settings", async () => { await setPref("design.settings", D.defaults); loadDesign(); }),
    btn("Undo last change (Ctrl+Z)", () => undoSetting()));
  box.append(gal, ed, ty, sh);
  previewTokens(draft.tokens);
}
function loadDesignDraft(t) {
  for (const inp of document.querySelectorAll(".token")) {
    const key = inp.children[1].textContent; if (t.tokens[key]) { inp.children[0].value = t.tokens[key]; inp.children[2].textContent = t.tokens[key]; }
  }
  previewTokens(t.tokens);
}
addTab("design", "Design", "", loadDesign);
addCommand("Open the design editor", () => show("design"));
