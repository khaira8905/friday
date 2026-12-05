"""Phase 50: the weekly Amizone summary (default Sunday 20:00, Amizone tab; `amizone.weekly`, `amizone.weekly_on`).

From the local copy only (no sync, no brain call): attendance per course with the change over the last 7 days, the
next 7 days of deadlines, and marks and notices that arrived this week. Sent once a week as a notification and kept for
the Home screen (state "amizone_weekly_text").
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import TYPE_CHECKING

from friday.amizone import bunk
from friday.amizone.alerts import parse_due

if TYPE_CHECKING:
    from friday.amizone.store import Store
    from friday.core import Friday

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
WEEK = 7 * 86400


def summary(store: "Store", now: float | None = None) -> str:
    now = now or time.time()
    lines = ["Attendance:"]
    for c in store.courses():
        p = bunk.pct(c["attended"], c["total"])
        old = [h for h in store.history(c["code"]) if h["t"] <= now - WEEK]
        trend = ""
        if old:
            d = p - bunk.pct(old[-1]["attended"], old[-1]["total"])
            trend = " (no change this week)" if abs(d) < 0.05 else f" ({'up' if d > 0 else 'down'} {abs(d):.1f} this week)"
        thr = c.get("threshold") or 0.75
        extra = f", attend the next {bunk.must_attend(c['attended'], c['total'], thr)}" if p < thr * 100 else \
            f", can miss {bunk.can_miss(c['attended'], c['total'], thr)}"
        lines.append(f"- {c['code']} {p:.1f}%{trend}{extra}")
    if len(lines) == 1:
        lines.append("- no attendance yet")
    due = [a for a in store.assignments() if (t := parse_due(a.get("due", ""))) and now < t <= now + WEEK]
    lines.append("Next 7 days:" if due else "Next 7 days: nothing due.")
    lines += [f"- {a['due']} {a['code']} {a['kind']}: {a['title']}" for a in due]
    marks = [m for m in store.marks() if (m.get("first_seen") or 0) >= now - WEEK]
    if marks:
        lines.append("New marks: " + "; ".join(f"{m['code']} {m['item']} {m['score']}/{m['max']}" for m in marks[:8]))
    notices = [n for n in store.notices(30) if (n.get("first_seen") or 0) >= now - WEEK]
    if notices:
        lines.append("New notices: " + "; ".join(n["title"] for n in notices[:6]))
    return "\n".join(lines)


def due_now(core: "Friday", now: datetime | None = None) -> bool:
    if core.settings.get("amizone.weekly_on", True) is False:
        return False
    day, hm = str(core.settings.get("amizone.weekly", "sun 20:00") or "sun 20:00").split()
    now = now or datetime.now()
    week = now.strftime("%G-W%V")
    return DAYS[now.weekday()] == day and now.strftime("%H:%M") >= hm and core.state.get("amizone_weekly_week") != week


def tick(core: "Friday", now: datetime | None = None) -> str:
    if not due_now(core, now):
        return ""
    from friday.amizone.sync import get
    store = get(core).store
    core.state.set("amizone_weekly_week", (now or datetime.now()).strftime("%G-W%V"))
    if not store.meta("last_sync"):
        return ""
    text = summary(store)
    core.state.set("amizone_weekly_text", text)
    core.system_note("Your Amizone week", text, important=True, kind="amizone")
    return text
