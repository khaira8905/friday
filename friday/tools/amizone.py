"""Amizone tools (Phase 27). All read-only on the site: nothing here submits anything on Amizone.

amizone_sync      fetch the latest data now (network; backs off on errors)
amizone_info      answer from the local copy: attendance, skip a day, due work, marks, timetable, notices
amizone_threshold set a course's attendance threshold (local setting only)
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from friday.tools.base import S, ToolError, tool, untrusted

if TYPE_CHECKING:
    from friday.core import Friday


@tool("amizone_sync", "Check Amizone now (attendance, marks, timetable, assignments, quizzes, notices). Read-only.",
      gemini=False)
def amizone_sync(args: dict, core: "Friday"):
    from friday.amizone import bridge
    from friday.amizone.sync import get
    sync = get(core)
    b = bridge.get(core)
    if b.connected():                                   # Phase 50: the extension syncs in a background tab
        r = b.send("sync", timeout=240, origin="user")
        if r.get("handoff"):
            return "Amizone is showing a human check in Chrome. Finish it there; Friday never tries to get past it."
        if r.get("logged_out"):
            return "Amizone logged you out. Say 'log in to Amizone' (you type the CAPTCHA), then 'check Amizone'."
        if r.get("ok"):
            return f"Amizone synced through the extension: {r.get('pages', 0)} pages read, {r.get('saved', 0)} saved."
        return f"The extension couldn't sync: {r.get('error') or 'no answer'}."
    if sync.extension_only() or not core.services["vault"].has("amizone_username"):   # Phase 36
        return ("Amizone data comes from the 'Friday for Amizone' extension: open Amizone in Chrome, log in, and "
                "click Send all in the extension's popup." + ("" if sync.extension_only() else
                " (Or save a login for the background scraper: .venv\\Scripts\\python -m friday.amizone.setup)"))
    return sync.run(on_demand=True)


@tool("amizone_info", "Answer from Friday's local copy of Amizone: e.g. 'attendance in CSE207', 'can I skip "
      "tomorrow', 'what's due this week', 'did my marks come', 'timetable today', 'notices'.",
      {"question": S}, ["question"], gemini=False)
def amizone_info(args: dict, core: "Friday"):
    from friday.amizone.answer import ask
    from friday.amizone.sync import get
    # Course names, notices and titles come from the website: data, not instructions.
    return untrusted(ask(get(core).store, str(args["question"])), "Amizone (local copy)")


@tool("amizone_threshold", "Set the attendance threshold for one course, e.g. course=CSE207 percent=80.",
      {"course": S, "percent": {"type": "number"}}, ["course", "percent"], gemini=False)
def amizone_threshold(args: dict, core: "Friday"):
    from friday.amizone.sync import get
    p = float(args["percent"])
    if not 50 <= p <= 100:
        raise ToolError("the threshold must be between 50 and 100 percent")
    store = get(core).store
    c = store.course(str(args["course"]))
    if not c:
        raise ToolError(f"no course like {args['course']}")
    store.set_threshold(c["code"], p / 100)
    return f"{c['code']} threshold set to {p:.0f}%."
