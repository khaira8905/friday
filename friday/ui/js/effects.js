/* Friday panel — Phase 34: cursor and interaction animation.
   Cursor spotlight on cards and borders, magnetic buttons, subtle 3D tilt on hovered cards, click ripples, a glider
   that slides between tabs, animated focus rings (CSS), tab cross-fade with a short slide, staggered lists.
   Only transforms, opacity and CSS variables; pointer work is batched into one requestAnimationFrame; nothing runs
   while the window is hidden, with reduce-motion (Windows or the design editor), or with effects turned off. */
"use strict";

const FX = { x: 0, y: 0, target: null, queued: false, card: null, mag: null };

function fxOn() {
  const d = document.documentElement.dataset;
  return !document.hidden && d.effects !== "off" && d.motion !== "reduce" &&
    !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function fxFrame() {
  FX.queued = false;
  if (!fxOn()) return;
  const k = +(document.documentElement.dataset.intensity || 1);
  const card = FX.target && FX.target.closest(".card, .tile");
  if (FX.card && FX.card !== card) { FX.card.style.removeProperty("transform"); FX.card.classList.remove("lit"); }
  if (card) {
    const r = card.getBoundingClientRect();
    const px = (FX.x - r.left) / r.width, py = (FX.y - r.top) / r.height;
    card.style.setProperty("--mx", (px * 100).toFixed(1) + "%");
    card.style.setProperty("--my", (py * 100).toFixed(1) + "%");
    card.classList.add("lit");
    if (r.height < 420) {                                    /* big panels don't tilt: it would feel seasick */
      const tx = (0.5 - py) * 2.2 * k, ty = (px - 0.5) * 2.2 * k;
      card.style.transform = `perspective(900px) rotateX(${tx.toFixed(2)}deg) rotateY(${ty.toFixed(2)}deg)`;
    }
  }
  FX.card = card;
  const mag = FX.target && FX.target.closest("button.primary, button.icon, .swatch");
  if (FX.mag && FX.mag !== mag) FX.mag.style.removeProperty("transform");
  if (mag) {
    const r = mag.getBoundingClientRect();
    const dx = (FX.x - (r.left + r.width / 2)) / r.width, dy = (FX.y - (r.top + r.height / 2)) / r.height;
    mag.style.transform = `translate(${(dx * 4 * k).toFixed(1)}px, ${(dy * 3 * k).toFixed(1)}px)`;
  }
  FX.mag = mag;
}

document.addEventListener("pointermove", (e) => {
  FX.x = e.clientX; FX.y = e.clientY; FX.target = e.target;
  if (!FX.queued && fxOn()) { FX.queued = true; requestAnimationFrame(fxFrame); }
}, { passive: true });
document.addEventListener("pointerleave", () => { FX.target = null; requestAnimationFrame(fxFrame); });

/* ---- ripple on click ---- */
document.addEventListener("pointerdown", (e) => {
  const b = e.target.closest("button");
  if (!b || !fxOn()) return;
  const r = b.getBoundingClientRect(), s = Math.max(r.width, r.height) * 2;
  const rip = el("span", "ripple");
  rip.style.setProperty("--rx", (e.clientX - r.left - s / 2) + "px");
  rip.style.setProperty("--ry", (e.clientY - r.top - s / 2) + "px");
  rip.style.setProperty("--rs", s + "px");
  b.append(rip);
  setTimeout(() => rip.remove(), 600);
});

/* ---- a glider that slides between tabs ---- */
const glider = el("div", "tab-glider");
$("tabs").append(glider);
function moveGlider() {
  if (glider.parentNode !== $("tabs")) $("tabs").prepend(glider);     /* renderTabs() rebuilds the list */
  const on = $("tabs").querySelector('button[aria-selected="true"]');
  if (!on) { glider.style.opacity = "0"; return; }
  glider.style.opacity = "1";
  glider.style.transform = `translateY(${on.offsetTop}px)`;
  glider.style.height = on.offsetHeight + "px";
}
new MutationObserver(() => requestAnimationFrame(moveGlider)).observe($("tabs"), { attributes: true, subtree: true,
  attributeFilter: ["aria-selected"], childList: true });
window.addEventListener("resize", () => requestAnimationFrame(moveGlider));

/* ---- tab cross-fade with a short slide, and lists that stagger in ---- */
new MutationObserver((muts) => {
  for (const m of muts) {
    const v = m.target;
    if (m.attributeName !== "hidden" || v.hidden || !v.classList.contains("view") || !fxOn()) continue;
    v.classList.remove("enter"); void v.offsetWidth; v.classList.add("enter");
    v.querySelectorAll(".card, .list-item, .rec").forEach((c, i) => c.style.setProperty("--i", Math.min(i, 12)));
  }
}).observe($("views"), { attributes: true, subtree: true, attributeFilter: ["hidden"] });
