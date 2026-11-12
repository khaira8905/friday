"use strict";
/* Phase 40: voice notes. A small player (used on the approval card and in the list), the notes list, a maker with
   presets and effects. Only Kokoro's built-in voices can be picked; there is no way to add or clone a voice. */

function voiceNotePlayer(id) {
  const box = el("span", "vn-player");
  const b = btn("▶ Play", async () => {
    b.disabled = true;
    const r = await api("/api/voicenote/audio?id=" + encodeURIComponent(id));
    if (!r.ok) { b.disabled = false; return toast(r.error || "That voice note is gone", true); }
    const bytes = Uint8Array.from(atob(r.b64), (c) => c.charCodeAt(0));
    const a = el("audio"); a.controls = true; a.src = URL.createObjectURL(new Blob([bytes], { type: r.mime }));
    a.onerror = () => { a.remove(); b.disabled = false; api("/api/voicenote/play", { id }); };  // fall back to the speakers
    b.replaceWith(a); a.play().catch(() => {});
  });
  box.append(b);
  return box;
}

function voiceNoteRow(n, reload) {
  const row = el("div", "vn-row");
  const when = new Date(n.created * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  const sent = (n.sent || []).map((s) => s.to + " · " + s.channel).join(", ");
  const head = el("div", "row");
  head.append(voiceNotePlayer(n.id), el("small", "muted", `${n.seconds} s · ${n.preset} · ${when}` + (sent ? " · sent to " + sent : "")));
  const acts = el("span", "vn-acts");
  acts.append(btn(n.starred ? "★ Kept" : "☆ Keep", async () => { await api("/api/voicenote/star", { id: n.id, starred: !n.starred }); reload(); }),
    btn("Delete", async () => { await api("/api/voicenote/delete", { id: n.id }); reload(); }, "danger"));
  head.append(acts);
  row.append(head, el("div", "vn-text", n.text));
  return row;
}

async function voiceNotesCard() {
  const card = el("div", "card"); card.append(el("h3", "", "Voice notes"));
  const v = await api("/api/voicenotes");
  if (!v.installed) {
    card.append(el("p", "muted", "Voice notes use the natural voice. Download it in Speech above first."));
    return card;
  }
  const text = el("textarea"); text.rows = 2; text.maxLength = v.max_text; text.placeholder = "Type what the voice note should say…";
  const state = { preset: "Friday", effect: "none" };
  const pitch = slider("", "Pitch (semitones)", -12, 12, 1, 0, {});
  const speed = slider("", "Speed", 0.5, 2, 0.05, 1, {});
  const num = (rowEl) => +rowEl.querySelector("input").value;
  const opts = () => ({ effect: state.effect, pitch: num(pitch) || "", speed: num(speed) === 1 ? "" : num(speed) });
  const list = el("div", "vn-list");
  const reload = async () => {
    const d = await api("/api/voicenotes");
    clear(list);
    if (!d.notes.length) list.append(el("p", "muted", "No voice notes yet. Try: “Send Ansh a voice note saying I'll be late.”"));
    d.notes.forEach((n) => list.append(voiceNoteRow(n, reload)));
  };
  card.append(text,
    field("Preset", select(Object.keys(v.presets).map((k) => [k, k]), "Friday", (x) => { state.preset = x; })),
    field("Effect", select(v.effects, "none", (x) => { state.effect = x; })), pitch, speed);
  const row = el("div", "row");
  row.append(btn("Make and play", async () => {
    const r = await api("/api/voicenote/make", { text: text.value, preset: state.preset, ...opts() });
    if (!r.ok) return toast(r.error, true);
    await api("/api/voicenote/play", { id: r.note.id }); reload();
  }, "primary"), btn("Stop", () => api("/api/voice/stop", {})),
  btn("Save as preset…", async () => {
    const name = prompt("Name for this preset (voice, effect, pitch and speed are saved):");
    if (!name) return;
    const base = v.presets[state.preset] || {};
    const r = await api("/api/voicenote/preset", { name, opts: { ...base, ...opts() } });
    toast(r.ok ? "Preset saved" : r.error, !r.ok); if (r.ok) loadSettings();
  }));
  const mine = Object.keys(v.presets).filter((k) => !v.builtin.includes(k));
  if (mine.length) {
    const del = el("div", "row"); del.append(el("small", "muted", "Your presets: "));
    mine.forEach((k) => del.append(btn(k + " ✕", async () => { await api("/api/voicenote/preset", { name: k, delete: true }); loadSettings(); })));
    card.append(del);
  }
  card.append(row, el("p", "muted", `Kept ${v.keep_days} days in FridayData\\voice-notes unless you press Keep. ` +
    "Sending one always follows your message permissions."), list);
  reload();
  return card;
}
