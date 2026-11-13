/* First-run onboarding (Round 9b): four short cards the first time the panel opens (pref `ui.onboarded`), and again
   from Ctrl+K > "Show the welcome tour". It explains what Friday is, who decides what, what is connected right now
   (with the exact next step for anything that isn't), and offers a first thing to try. Nothing here changes a
   setting except the one flag that says the tour was seen. */
"use strict";

const ONB = { step: 0, status: null };
const ONB_TRY = ["What's my attendance?", "Brief me", "Remind me to drink water in 30 minutes", "Open my Downloads folder"];

async function onboardStatus() {
  const [s, mail, vn, people] = await Promise.all([api("/api/settings/status"), api("/api/gmail/accounts"),
    api("/api/voicenotes"), api("/api/contacts")]);
  const t = s.telegram || {};
  return [
    ["Natural voice", vn.installed, vn.installed ? "ready" : "Settings > Speech > Download"],
    ["Contacts", (people.contacts || []).length > 0, (people.contacts || []).length ? people.contacts.length + " saved" : "Messages > Add contact"],
    ["Gmail", (mail.accounts || []).length > 0, (mail.accounts || []).length ? mail.accounts.map((a) => a.label).join(", ") : "Settings > Gmail accounts > Add account"],
    ["Telegram", !!t.running, t.running ? "on" : "run: python -m friday.telegram.setup"],
    ["WhatsApp", null, "scan the QR code the first time you send"],
    ["Amizone", null, "load the extension, then press Send all (README)"],
  ];
}

function onboardCard() {
  const card = el("div", "card onboard"), dots = el("div", "dots");
  for (let i = 0; i < 4; i++) dots.append(el("i", i <= ONB.step ? "on" : ""));
  card.append(dots);
  const list = (rows) => { const ul = el("ul"); for (const [a, b, st, cls] of rows) { const li = el("li"); li.append(el("b", "", a), el("span", "", b)); if (st) li.append(el("span", "st " + cls, st)); ul.append(li); } return ul; };
  if (ONB.step === 0) {
    card.append(el("h2", "", "Hi, I'm Friday"),
      el("p", "", "I live on this laptop and do things for you: messages and voice notes, mail, files, the browser, reminders, your Amizone attendance and deadlines."),
      el("p", "", "Type in Chat, press Ctrl+Alt+F to talk, or text me on Telegram. Ctrl+K finds anything."));
  } else if (ONB.step === 1) {
    card.append(el("h2", "", "You stay in charge"), list([
      ["On my own", "reading, searching, opening apps, messages to people you saved"],
      ["I ask first", "new recipients, web forms, and anything prompted by something I read"],
      ["Never", "payments, passwords, OTPs, permanent delete, my own code and rules"]]),
      el("p", "", "Every action is in Logs. Ctrl+Shift+F12 stops everything at once. You change the rules in Permissions, with your PIN."));
  } else if (ONB.step === 2) {
    card.append(el("h2", "", "What's connected"));
    if (!ONB.status) { card.append(el("p", "", "Checking…")); onboardStatus().then((st) => { ONB.status = st; if (ONB.step === 2) renderOnboard(); }).catch(() => { ONB.status = []; }); }
    else card.append(list(ONB.status.map(([name, ok, note]) => [name, note, ok === null ? "when needed" : ok ? "ready" : "to do", ok === false ? "todo" : "ok"])),
      el("p", "", "None of these are required. Each one switches on a part of Friday when you want it."));
  } else {
    card.append(el("h2", "", "Try one"), el("p", "", "Pick a first request, or close this and type your own."));
    const chips = el("div", "chips");
    for (const t of ONB_TRY) chips.append(btn(t, () => { finishOnboard(); show("chat"); $("input").value = t; $("input").focus(); }));
    card.append(chips);
  }
  const row = el("div", "row");
  row.append(btn("Skip", finishOnboard, "skip"));
  if (ONB.step > 0) row.append(btn("Back", () => { ONB.step--; renderOnboard(); }));
  row.append(ONB.step < 3 ? btn("Next", () => { ONB.step++; renderOnboard(); }, "primary") : btn("Start using Friday", finishOnboard, "primary"));
  card.append(row);
  return card;
}
function renderOnboard() { clear($("onboard")).append(onboardCard()); const b = $("onboard").querySelector("button.primary"); if (b) b.focus(); }
function openOnboard() { ONB.step = 0; ONB.status = null; $("onboard").hidden = false; renderOnboard(); }
function finishOnboard() { $("onboard").hidden = true; if (!(F.state.prefs || {})["ui.onboarded"]) setPref("ui.onboarded", true); }

let onboardChecked = false;
onState((s) => {
  if (onboardChecked) return;
  onboardChecked = true;
  if (!(s.prefs || {})["ui.onboarded"] && !document.body.classList.contains("mini")) openOnboard();
});
$("onboard").addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); finishOnboard(); } });
addCommand("Show the welcome tour", openOnboard);
