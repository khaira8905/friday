/* Friday for Amizone: turns the current Amizone page into plain JSON for Friday (Phase 36).
 *
 * Injected with chrome.scripting.executeScript into the user's Amizone tab only (s.amizone.net, by host permission);
 * the last expression's value is the result. It reads visible text only: tables (header + rows), the dashboard's
 * attendance list, notice links and timetable calendar events. It never reads cookies, storage, passwords, session
 * tokens or any form field (input, select, textarea and their values are skipped entirely), and it changes nothing
 * on the page.
 */
(() => {
  const LIMIT = { tables: 40, rows: 400, cells: 40, cell: 500, list: 200, notices: 100, events: 300 };
  const SKIP = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "INPUT", "SELECT", "TEXTAREA", "OPTION", "IFRAME",
                        "OBJECT", "EMBED", "CANVAS", "SVG", "FORM"]);

  /* Visible text of a node, never form controls or their values. */
  function text(node) {
    let out = "";
    const walk = (n) => {
      if (out.length > LIMIT.cell) return;
      if (n.nodeType === Node.TEXT_NODE) { out += n.nodeValue + " "; return; }
      if (n.nodeType !== Node.ELEMENT_NODE || SKIP.has(n.tagName.toUpperCase())) return;
      if (n.getAttribute("type") === "password" || n.getAttribute("type") === "hidden") return;
      for (const c of n.childNodes) walk(c);
    };
    walk(node);
    return out.replace(/\s+/g, " ").trim().slice(0, LIMIT.cell);
  }

  function tables() {
    const out = [];
    for (const t of document.querySelectorAll("table")) {
      if (out.length >= LIMIT.tables) break;
      if (t.closest("form") && t.querySelector("input[type=password]")) continue;   /* never the login form */
      const trs = [...t.querySelectorAll(":scope > thead > tr, :scope > tbody > tr, :scope > tr, :scope > tfoot > tr")];
      if (!trs.length) continue;
      let headers = [], start = 0;
      const hi = trs.findIndex((tr) => tr.querySelector("th") && !tr.querySelector("td"));
      if (hi >= 0 && hi < 3) {                       /* a caption row may come before the real header row */
        const real = trs.slice(hi).find((tr) => tr.querySelectorAll("th").length > 1) || trs[hi];
        headers = [...real.children].slice(0, LIMIT.cells).map(text);
        start = trs.indexOf(real) + 1;
      } else {
        headers = [...trs[0].children].slice(0, LIMIT.cells).map((c) => c.getAttribute("data-title") || text(c));
        start = trs[0].querySelector("th") ? 1 : 0;
      }
      const rows = [];
      for (const tr of trs.slice(start)) {
        if (rows.length >= LIMIT.rows) break;
        const cells = [...tr.children].filter((c) => c.tagName === "TD" || c.tagName === "TH");
        if (cells.length) rows.push(cells.slice(0, LIMIT.cells).map(text));
      }
      if (rows.length) out.push({ headers, rows });
    }
    return out;
  }

  function attendanceList() {
    return [...document.querySelectorAll("ul#tasks > li")].slice(0, LIMIT.list).map(text).filter(Boolean);
  }

  function notices() {
    const seen = new Set(), out = [];
    for (const a of document.querySelectorAll('a[href*="/Home/NoticeDescription/"]')) {
      const m = (a.getAttribute("href") || "").match(/NoticeDescription\/([0-9A-Fa-f-]{8,64})/);
      const title = text(a);
      if (!m || !title || seen.has(m[1])) continue;
      seen.add(m[1]);
      out.push({ id: m[1], title: title.slice(0, 200), date: "" });
      if (out.length >= LIMIT.notices) break;
    }
    return out;
  }

  /* Timetable calendars (fullcalendar): the day comes from the column header under the event. */
  function events() {
    const heads = [...document.querySelectorAll(".fc-day-header[data-date], th.fc-day-header")].map((h) => ({
      r: h.getBoundingClientRect(), date: h.getAttribute("data-date") || "", label: text(h) }));
    const days = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
    const out = [];
    for (const e of document.querySelectorAll(".fc-event, .fc-time-grid-event")) {
      if (out.length >= LIMIT.events) break;
      const r = e.getBoundingClientRect(), x = r.left + r.width / 2;
      const h = heads.find((hd) => x >= hd.r.left && x <= hd.r.right);
      let day = "";
      if (h && h.date) day = days[new Date(h.date + "T12:00:00").getDay()] || "";
      else if (h) day = (h.label.match(/Mon|Tue|Wed|Thu|Fri|Sat|Sun/) || [""])[0];
      const time = text(e.querySelector(".fc-time") || e).slice(0, 60);
      out.push({ day, time, text: text(e).slice(0, 200) });
    }
    return out;
  }

  function guessType() {
    const asked = window.__fridayPageType;          /* set by the extension just before (Send all) */
    if (asked) return asked;
    const p = location.pathname.toLowerCase();
    if (p.includes("/academics/mycourses")) return "courses";
    if (p.includes("/examination/examination")) return "results";
    if (p.includes("/timetable")) return "timetable";
    if (p.includes("assign")) return "assignments";
    if (document.querySelector("ul#tasks > li")) return "attendance";
    return p === "/" || p.startsWith("/home") ? "home" : "unknown";
  }

  const result = {
    v: 1, kind: "page", page_type: guessType(), url: location.origin + location.pathname,
    title: (document.title || "").slice(0, 200), captured_at: Date.now(),
    tables: tables(), lists: { attendance: attendanceList() }, notices: notices(), events: events()
  };
  window.__fridayPageType = "";
  return result;
})();
