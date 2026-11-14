/* Phase 47: Settings > Profile & persona. The profile is who Friday talks to (used in every Claude and local
   conversation, never sent to Gemini); the persona (SOUL.md) is how Friday talks. Both are scanned before saving. */
"use strict";

const PROFILE_FIELDS = [["name", "Name"], ["call_me", "What Friday calls you"], ["college", "College"],
  ["course", "Course and year"], ["city", "City"], ["languages", "Languages you use"], ["about", "About you"],
  ["preferences", "Preferences (how you like things done)"]];

async function loadProfile() {
  const box = clear($("profile-body")), p = (F.state.prefs || {}).profile || {};
  const card = el("div", "card");
  card.append(el("h3", "", "Profile"), el("p", "secondary", "Friday uses this in every conversation. It never goes to Gemini."));
  const inputs = {};
  for (const [k, label] of PROFILE_FIELDS) {
    const long = k === "about" || k === "preferences";
    const inp = el(long ? "textarea" : "input"); if (long) inp.rows = 3;
    inp.value = p[k] || ""; inp.id = "profile-" + k; inputs[k] = inp;
    const lab = el("label", "secondary", label); lab.htmlFor = inp.id;
    const row = el("div", "field"); row.append(lab, inp);
    card.append(row);
  }
  card.append(btn("Save profile", async () => {
    const v = {}; for (const k in inputs) v[k] = inputs[k].value;
    const r = await setPref("profile", v); if (r.ok) toast("Profile saved");
  }, "primary"));
  box.append(card, await personaCard());
}
addTab("profile", "Profile & persona", "", loadProfile);
