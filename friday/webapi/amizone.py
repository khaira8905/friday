"""Panel routes for the Amizone tab (Phase 27): the local copy only; "Sync now" goes through the gate like any tool."""
from __future__ import annotations

import threading
import time
from datetime import datetime
from typing import TYPE_CHECKING

from friday.amizone import bunk
from friday.amizone.alerts import parse_due
from friday.webapi import get, post

if TYPE_CHECKING:
    from friday.core import Friday

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _sync(core: "Friday"):
    from friday.amizone.sync import get as get_sync
    return get_sync(core)


@get("/api/amizone")
def amizone(core: "Friday", q: dict) -> dict:
    s = _sync(core)
    st = s.store
    warn, danger = float(core.settings.get("amizone.warn_percent", 80)), float(core.settings.get("amizone.danger_percent", 75))
    courses = []
    for c in st.courses():
        thr = c.get("threshold") or 0.75
        p = bunk.pct(c["attended"], c["total"])
        courses.append({**c, "threshold": thr, "percent": round(p, 1), "level": bunk.level(p, warn, danger),
                        "can_miss": bunk.can_miss(c["attended"], c["total"], thr),
                        "must_attend": bunk.must_attend(c["attended"], c["total"], thr)})
    now = time.time()
    upcoming = sorted(({**a, "due_t": parse_due(a["due"])} for a in st.assignments()), key=lambda a: a["due_t"] or 9e12)
    upcoming = [a for a in upcoming if a["due_t"] and a["due_t"] > now][:20]
    from friday.amizone import autosync, bridge, drafts
    b = bridge.get(core)
    ext = {"connected": b.connected(), "seen": bool(core.state.get("amizone_ext_seen")),
           "last_sync": st.meta("ext_last_sync"), "problem": st.meta("ext_problem") or "",
           "times": autosync.times(core), "weekly": core.settings.get("amizone.weekly", "sun 20:00"),
           "weekly_on": core.settings.get("amizone.weekly_on", True) is not False,
           "weekly_text": core.state.get("amizone_weekly_text") or "", "ungraded": sorted(drafts.ungraded(st)),
           "feedback_last": st.meta("feedback_last") or [],
           "faculty": sorted({c["faculty"] for c in st.courses() if c.get("faculty")})}
    return {"ext": ext, "status": s.status(), "set_up": core.services["vault"].has("amizone_username"), "courses": courses,
            "mode": "extension" if s.extension_only() else "both", "source": st.meta("last_source") or "",
            "marks": st.marks()[:60], "today": st.timetable(DAYS[datetime.now().weekday()]), "week": st.timetable(),
            "upcoming": upcoming, "notices": st.notices(15), "warn": warn, "danger": danger}


@post("/api/amizone/sync")
def sync_now(core: "Friday", body: dict) -> dict:
    threading.Thread(target=lambda: core.gate.call("amizone_sync", {}, origin="user"), daemon=True).start()
    return {"ok": True}


def _tool(core: "Friday", name: str, args: dict) -> dict:
    r = core.gate.call(name, args, origin="user")
    return {"ok": r["ok"], "text": " ".join(c.get("text", "") for c in r["content"] if c.get("type") == "text")}


@post("/api/amizone/times")
def set_times(core: "Friday", body: dict) -> dict:
    """Phase 50: the daily sync times (IST) and the weekly summary; the extension's alarms follow on the next tick."""
    from friday import prefs
    try:
        if "times" in body:
            prefs.set_pref(core, "amizone.sync_times", body["times"])
        if "weekly" in body:
            prefs.set_pref(core, "amizone.weekly", body["weekly"])
        if "weekly_on" in body:
            prefs.set_pref(core, "amizone.weekly_on", bool(body["weekly_on"]))
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    auto = core.services.get("amizone_autosync")
    if auto is not None:
        threading.Thread(target=auto.tick, daemon=True).start()
    return {"ok": True}


@post("/api/amizone/login")
def login(core: "Friday", body: dict) -> dict:
    return _tool(core, "amizone_login_fill", {})


@post("/api/amizone/feedback")
def feedback(core: "Friday", body: dict) -> dict:
    """Runs in the background: the approval card shows the exact ratings and comments first."""
    args = {"same_as_last": True} if body.get("same_as_last") else {"forms": body.get("forms") or []}
    threading.Thread(target=lambda: core.say(_tool(core, "amizone_feedback_fill", args)["text"]), daemon=True).start()
    return {"ok": True}


@post("/api/amizone/ungraded")
def ungraded(core: "Friday", body: dict) -> dict:
    from friday.amizone import drafts
    store = _sync(core).store
    aid = str(body.get("id") or "")
    if not any(a["id"] == aid for a in store.assignments(include_gone=True)):
        return {"ok": False, "error": "no such assignment"}
    drafts.mark(store, aid, bool(body.get("on")))
    core.audit.log("amizone_ungraded", {"assignment": aid, "on": bool(body.get("on"))}, "-", "user", "", origin="user")
    return {"ok": True}


@post("/api/amizone/draft")
def draft(core: "Friday", body: dict) -> dict:
    threading.Thread(target=lambda: core.say(_tool(core, "amizone_draft", {"id": str(body.get("id") or "")})["text"]),
                     daemon=True).start()
    return {"ok": True}


@post("/api/amizone/threshold")
def threshold(core: "Friday", body: dict) -> dict:
    r = core.gate.call("amizone_threshold", {"course": str(body.get("course") or ""),
                                             "percent": float(body.get("percent") or 75)}, origin="user")
    return {"ok": r["ok"], "text": " ".join(c.get("text", "") for c in r["content"])}
