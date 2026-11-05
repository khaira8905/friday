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
    return {"status": s.status(), "set_up": core.services["vault"].has("amizone_username"), "courses": courses,
            "mode": "extension" if s.extension_only() else "both", "source": st.meta("last_source") or "",
            "marks": st.marks()[:60], "today": st.timetable(DAYS[datetime.now().weekday()]), "week": st.timetable(),
            "upcoming": upcoming, "notices": st.notices(15), "warn": warn, "danger": danger}


@post("/api/amizone/sync")
def sync_now(core: "Friday", body: dict) -> dict:
    threading.Thread(target=lambda: core.gate.call("amizone_sync", {}, origin="user"), daemon=True).start()
    return {"ok": True}


@post("/api/amizone/threshold")
def threshold(core: "Friday", body: dict) -> dict:
    r = core.gate.call("amizone_threshold", {"course": str(body.get("course") or ""),
                                             "percent": float(body.get("percent") or 75)}, origin="user")
    return {"ok": r["ok"], "text": " ".join(c.get("text", "") for c in r["content"])}
