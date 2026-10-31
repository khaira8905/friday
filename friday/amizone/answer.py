"""Answers about Amizone from the local store (Phase 27): no brain call and no network.

"what's my attendance in CSE207", "can I skip tomorrow", "what's due this week", "did my marks come",
"timetable today", "notices".
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta

from friday.amizone.alerts import parse_due
from friday.amizone.bunk import advice, can_miss, pct
from friday.amizone.store import Store

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _stale(store: Store) -> str:
    t = store.meta("last_sync")
    if not t:
        return "I haven't synced Amizone yet. Say 'check Amizone' first."
    age = (time.time() - t) / 3600
    return f" (from the sync {age:.0f} h ago)" if age >= 1 else ""


def attendance(store: Store, course: str = "") -> str:
    if not store.meta("last_sync"):
        return _stale(store)
    if course:
        c = store.course(course)
        if not c:
            return f"I don't see a course like '{course}'. Courses: {', '.join(x['code'] for x in store.courses())}."
        return advice(c["code"], c["attended"], c["total"], c.get("threshold") or 0.75) + _stale(store)
    lines = [f"{c['code']}: {pct(c['attended'], c['total']):.1f}% ({c['attended']}/{c['total']})"
             for c in store.courses()]
    return "Attendance" + _stale(store) + ":\n" + "\n".join(lines)


def skip_day(store: Store, when: datetime) -> str:
    if not store.meta("last_sync"):
        return _stale(store)
    day = DAYS[when.weekday()]
    classes = store.timetable(day)
    if not classes:
        return f"No classes on {day} in your timetable."
    out, ok = [], True
    for code in dict.fromkeys(x["code"] for x in classes):
        c = store.course(code)
        if not c:
            continue
        n = can_miss(c["attended"], c["total"], c.get("threshold") or 0.75)
        k = sum(1 for x in classes if x["code"] == code)
        ok &= n >= k
        out.append(f"{code}: {k} class{'es' if k > 1 else ''} that day, you can miss {n}")
    verdict = "Yes, you can skip it and stay above your thresholds." if ok else \
        "Not safely: skipping would take at least one course below its threshold."
    return f"{verdict}\n" + "\n".join(out)


def due(store: Store, days: int = 7) -> str:
    now, end = time.time(), time.time() + days * 86400
    items = [(parse_due(a["due"]), a) for a in store.assignments()]
    items = sorted((t, a) for t, a in items if t and now < t <= end)
    if not items:
        return f"Nothing due in the next {days} days{_stale(store) if store.meta('last_sync') else ''}."
    return "Due soon:\n" + "\n".join(
        f"{datetime.fromtimestamp(t).strftime('%a %d %b %H:%M')} — {a['code']} {a['kind']}: {a['title']}" for t, a in items)


def new_marks(store: Store, days: int = 7) -> str:
    recent = [m for m in store.marks() if m["first_seen"] > time.time() - days * 86400]
    if not recent:
        return f"No new marks in the last {days} days{_stale(store)}."
    return "New marks:\n" + "\n".join(f"{m['code']} {m['item']}: {m['score']}/{m['max']}" for m in recent)


def timetable(store: Store, when: datetime) -> str:
    rows = store.timetable(DAYS[when.weekday()])
    if not rows:
        return "No classes that day."
    return "\n".join(f"{r['start']}–{r['end_']} {r['code']} {r['room']}".strip() for r in rows)


def ask(store: Store, q: str, now: datetime | None = None) -> str:
    now = now or datetime.now()
    t = q.lower()
    m = re.search(r"\b([a-z]{2,4}\s?\d{3}[a-z]?)\b", t)
    when = now + timedelta(days=1) if "tomorrow" in t or "kal" in t else now
    if re.search(r"\b(skip|bunk|miss)\b", t):
        return skip_day(store, when)
    if "due" in t or "deadline" in t or "assignment" in t or "quiz" in t:
        return due(store, 7 if "week" in t or "due" in t else 3)
    if "mark" in t or "result" in t or "grade" in t:
        return new_marks(store)
    if "timetable" in t or "class" in t or "schedule" in t:
        return timetable(store, when)
    if "notice" in t:
        n = store.notices(5)
        return "\n".join(f"{x['date']} {x['title']}" for x in n) or "No notices yet."
    return attendance(store, m.group(1) if m else "")
