/* Sample data in the exact shapes the panel gets from Friday (/api/home, /api/messages, state.steps, state.pending).
   All three mockups render from this one file, so the comparison is about design only. */
"use strict";
const TABS = ["Home", "Chat", "Approvals", "Mail", "Messages", "Amizone", "Files", "Memory", "Routines", "Focus",
  "History", "Notifications", "Mode", "Design", "Logs", "Permissions", "Settings", "Ask guardian"];

const HOME = {
  now: "18:42", date: "Thursday 12 November 2026", mode: "Online: Claude",
  weather: { place: "Noida", temp: 24, feels: 23, min: 14, max: 27 },
  battery: { percent: 82, charging: false },
  ram: { used_pct: 71.4, free_gb: 2.2 }, cpu: 12,
  network: { online: true, down_kbps: 184, up_kbps: 22 },
  mail: [{ label: "Personal", email: "[email removed]", backend: "oauth" }, { label: "College", email: "g…a@s.amity.edu", backend: "imap" }],
  pending: 1,
  briefing: "Two classes tomorrow, the first at 9:15 (Operating Systems, E2-204). Attendance in Computer Networks is 71%, so one more bunk drops you below 75. Three unread emails need you; one is from the placement cell about Friday's drive. Light rain after 4 pm.",
  reminders: [{ id: 7, due: "Thu 20:00", kind: "reminder", text: "Call Mum" },
    { id: 9, due: "Fri 08:30", kind: "alarm", text: "Leave for the OS lab" }],
  schedules: [{ name: "Morning briefing", when: "daily 07:30" }, { name: "Amizone sync check", when: "weekdays 18:00" },
    { name: "Backup FridayData", when: "sunday 22:00" }],
  actions: [{ time: "18:39", tool: "send_voice_note", decision: "auto" }, { time: "18:31", tool: "amizone_attendance", decision: "auto" },
    { time: "18:20", tool: "gmail_search", decision: "auto" }, { time: "17:58", tool: "write_file", decision: "approved" },
    { time: "17:44", tool: "open_url", decision: "confirm" }],
  heavy: [{ name: "chrome.exe", mb: 1284 }, { name: "Code.exe", mb: 642 }, { name: "ollama.exe", mb: 410 }],
  services: [{ service: "claude", state: "closed" }, { service: "gmail", state: "closed" }, { service: "telegram", state: "closed" },
    { service: "whatsapp", state: "closed" }, { service: "weather", state: "open", retry_in: 240 }],
  attendance: [{ course: "Operating Systems", pct: 84, bunks: 3 }, { course: "Computer Networks", pct: 71, bunks: 0 },
    { course: "DBMS", pct: 79, bunks: 1 }],
};

const CHAT = {
  messages: [
    { id: 41, role: "user", time: "18:31", channel: "desktop", text: "Networks mein kitni attendance hai?" },
    { id: 42, role: "friday", time: "18:31", text: "Computer Networks mein 71% hai. 75 ke liye agli 4 classes lagatar attend karni hongi, bunk ka scope abhi zero hai." },
    { id: 43, role: "user", time: "18:38", channel: "voice", text: "Friday, send me a voice note on WhatsApp in a robot voice saying this is Friday testing a real voice note." },
    { id: 44, role: "friday", time: "18:39", text: "Voice note (4.4 s) sent to Me on WhatsApp. I can see the bubble in the chat.",
      voice: { seconds: 4.4, effect: "robot", voice: "af_heart", to: "Me", channel: "whatsapp",
        wave: [3, 6, 9, 14, 8, 5, 11, 16, 12, 7, 4, 9, 13, 10, 6, 3, 8, 12, 15, 9, 5, 7, 11, 6, 4, 8, 10, 5, 3, 2] } },
    { id: 45, role: "user", time: "18:41", channel: "telegram", text: "Email the placement cell that I'll attend Friday's drive." },
  ],
  steps: [   // state.steps: the live timeline while Friday works
    { tool: "contacts_find", decision: "auto", result: "Placement Cell <placements@…>", ms: 4, done: true },
    { tool: "gmail_draft", decision: "auto", result: "draft ready, 46 words", ms: 820, done: true },
    { tool: "gmail_send", decision: "confirm", result: "waiting for your approval", ms: null, done: false },
  ],
  partial: "I've drafted the email to the placement cell. It says you'll attend Friday's drive and asks for the reporting",
  pending: [{ id: "p-118", tool: "gmail_send", title: "Send email to Placement Cell",
    payload: { To: "placements@…", Subject: "Attending Friday's drive", Message: "Good evening, I confirm that I will attend the campus drive on Friday…" } }],
};

/* Each mockup shows one screen at a time: mockup.html#home or mockup.html#chat (click the nav to switch). */
function currentView() { return location.hash === "#chat" ? "chat" : "home"; }
function esc(s) { return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }
window.addEventListener("hashchange", () => location.reload());
