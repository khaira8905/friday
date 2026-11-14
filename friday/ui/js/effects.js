/* Phase 47: motion per DESIGN.md. Only a screen arriving (200 ms fade and 4 px rise) is animated here; the hover tilt,
   magnetic buttons, cursor spotlight and ripples of Phase 34 are gone because they report nothing. Off with reduce
   motion (Windows or Appearance) or "effects" off. */
"use strict";

function motionAllowed() {
  const d = document.documentElement.dataset;
  return d.effects !== "off" && d.motion !== "reduce" && !matchMedia("(prefers-reduced-motion: reduce)").matches;
}
new MutationObserver((muts) => {
  for (const m of muts) {
    const v = m.target;
    if (m.attributeName !== "hidden" || v.hidden || !v.classList.contains("view") || !motionAllowed()) continue;
    v.classList.remove("enter"); void v.offsetWidth; v.classList.add("enter");
  }
}).observe($("views"), { attributes: true, subtree: true, attributeFilter: ["hidden"] });
