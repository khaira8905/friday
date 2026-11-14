"""Checks one rendered screen against DESIGN.md. `lint(page)` (a Playwright page showing the panel) returns a list of
plain violations; an empty list means the screen passes everything that can be checked automatically:

  type scale (5 sizes), 4 px spacing grid, 3 radii, shadows only on floating layers, no gradients, no coloured
  stripes on card or row edges, no emoji, one accent (plus the three status colours), nothing centred outside empty
  states, no identical card grids, no placeholder content, no unexplained dots.

Data marks (waveform bars, meter fills, the caret) are exempt from spacing and radius, as DESIGN.md says.
"""
from __future__ import annotations

JS = r"""
() => {
  const out = new Set(), root = getComputedStyle(document.documentElement);
  const tok = (n) => root.getPropertyValue(n).trim().toLowerCase();
  const hex = (c) => { const m = /rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)/.exec(c); if (!m) return null;
    if (m[4] !== undefined && parseFloat(m[4]) < 0.5) return null;
    return "#" + [m[1], m[2], m[3]].map((v) => (+v).toString(16).padStart(2, "0")).join(""); };
  const sat = (h) => { const r = parseInt(h.slice(1, 3), 16), g = parseInt(h.slice(3, 5), 16), b = parseInt(h.slice(5, 7), 16);
    const mx = Math.max(r, g, b), mn = Math.min(r, g, b); return mx === 0 ? 0 : (mx - mn) / mx; };
  const near = (a, b) => { if (!a || !b) return false; let d = 0; for (let i = 1; i < 7; i += 2) d += Math.abs(parseInt(a.slice(i, i + 2), 16) - parseInt(b.slice(i, i + 2), 16)); return d < 40; };
  const allowed = ["--accent", "--ok", "--warn", "--bad"].map(tok);
  const sizes = new Set([28, 20, 14, 13, 12, parseFloat(tok("--t-body")) || 14]);
  const grid = new Set([0, 4, 8, 12, 16, 24, 32]);
  const radii = new Set([0, 6, 10]);
  const floats = ".palette, .toast, .sheet, .menu, .msg-acts, .onboard, #quick";
  const marks = ".wave, .bars, .bar, .skel, .dots, .dot, input, select, textarea, svg, kbd, option";
  const name = (e) => e.tagName.toLowerCase() + (e.id ? "#" + e.id : "") + (e.classList.length ? "." + [...e.classList].slice(0, 2).join(".") : "");
  const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== "hidden"; };
  const strays = new Set();
  for (const e of document.querySelectorAll("#app *, .overlay:not([hidden]) *, #toasts *")) {
    if (!vis(e)) continue;
    const cs = getComputedStyle(e), mark = e.matches(marks) || e.closest(".wave, .bars, .bar, svg");
    const own = [...e.childNodes].filter((n) => n.nodeType === 3 && n.textContent.trim()).map((n) => n.textContent).join(" ");
    const hasText = own.length > 0;
    if (hasText && !sizes.has(parseFloat(cs.fontSize))) out.add(`type: ${name(e)} uses ${cs.fontSize} (not in the 5-size scale)`);
    if (hasText && /\p{Extended_Pictographic}/u.test(own)) out.add(`emoji: ${name(e)} contains an emoji`);
    if (hasText && /lorem ipsum|john doe|jane doe|foo bar|example\.com/i.test(own)) out.add(`placeholder: ${name(e)} has demo text`);
    if (cs.backgroundImage.includes("gradient")) out.add(`gradient: ${name(e)} has a gradient background`);
    if (cs.boxShadow !== "none" && !e.closest(floats) && !e.matches(floats)) out.add(`elevation: ${name(e)} has a shadow but does not float`);
    if (!mark) {
      for (const p of ["paddingTop", "paddingRight", "paddingBottom", "paddingLeft", "rowGap", "columnGap"]) {
        const v = parseFloat(cs[p]); if (!isNaN(v) && v > 0 && !grid.has(Math.round(v * 10) / 10)) out.add(`spacing: ${name(e)} ${p} ${cs[p]} is off the 4 px grid`);
      }
      const rad = parseFloat(cs.borderTopLeftRadius);
      if (rad > 0 && !radii.has(rad) && !(rad >= 99 || cs.borderTopLeftRadius.includes("%"))) out.add(`radius: ${name(e)} uses ${cs.borderTopLeftRadius}`);
    }
    const bl = parseFloat(cs.borderLeftWidth), bt = parseFloat(cs.borderTopWidth), br = parseFloat(cs.borderRightWidth), bb = parseFloat(cs.borderBottomWidth);
    const edge = (bl >= 2 && bt < bl && br < bl) ? cs.borderLeftColor : (br >= 2 && bt < br && bl < br) ? cs.borderRightColor :
      (bt >= 2 && bl < bt && bb < bt) ? cs.borderTopColor : "";
    if (edge) { const c = hex(edge); if (c && sat(c) > 0.35) out.add(`stripe: ${name(e)} has a coloured edge stripe`); }
    if (cs.textAlign === "center" && hasText && !e.closest(".empty, .chat-empty, button, kbd, select")) out.add(`centred: ${name(e)} centres its text`);
    for (const p of ["color", "backgroundColor", "borderTopColor"]) {
      if (p === "borderTopColor" && bt === 0) continue;
      if (p === "color" && !hasText && e.tagName.toLowerCase() !== "svg") continue;
      const c = hex(cs[p]);
      if (c && sat(c) > 0.45 && !allowed.some((a) => near(a, c)) && !e.closest(".swatch, .token, .preview")) strays.add(c);
    }
    const r = e.getBoundingClientRect();
    if (r.width <= 10 && r.height <= 10 && r.width === r.height && parseFloat(cs.borderTopLeftRadius) >= r.width / 2 && hex(cs.backgroundColor)
        && !e.closest(".swatch, [title], [aria-label]")) out.add(`dot: ${name(e)} is a dot with no stated meaning`);
  }
  if (strays.size) out.add(`accent: colours outside the one accent and the status colours: ${[...strays].slice(0, 4).join(", ")}`);
  for (const g of document.querySelectorAll("#app *")) {
    if (!vis(g)) continue;
    const cs = getComputedStyle(g);
    if (cs.display !== "grid" && !(cs.display === "flex" && cs.flexWrap === "wrap")) continue;
    const kids = [...g.children].filter((k) => vis(k) && k.matches(".card, .tile"));
    if (kids.length >= 3) {
      const w = kids.map((k) => Math.round(k.getBoundingClientRect().width)), h = kids.map((k) => Math.round(k.getBoundingClientRect().height));
      if (new Set(w).size === 1 && new Set(h).size === 1) out.add(`grid: ${name(g)} is a grid of ${kids.length} identical cards`);
    }
  }
  return [...out].sort();
}
"""


def lint(page) -> list[str]:
    return list(page.evaluate(JS))
