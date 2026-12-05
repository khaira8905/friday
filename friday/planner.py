"""Phase 51: the study planner (Home > Study plan). All local: data/planner.json.

Inputs: Amizone deadlines (next 7 days), the timetable (classes are never double-booked), and exam dates the user adds.
plan(day) fills the user's study window (`planner.day`, default 16:00-22:00) with 45-minute blocks and 10-minute
breaks, most urgent first (exams within 14 days, then deadlines by date), skipping class times and, for today, the
time already gone. Blocks can be dragged to another time in the panel (move). With `planner.reminders` on (default),
a notification comes when a block starts.
"""
from __future__ import annotations

import json
import os
import secrets
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
BLOCK, BREAK = 45, 10


def _path(core: "Friday") -> Path:
    return core.paths.data / "planner.json"


def load(core: "Friday") -> dict:
    try:
        d = json.loads(_path(core).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    return {"exams": list(d.get("exams") or []), "plans": dict(d.get("plans") or {}), "told": list(d.get("told") or [])}


def save(core: "Friday", d: dict) -> None:
    keep = sorted(d["plans"])[-14:]                       # two weeks of plans
    d = {"exams": d["exams"][-50:], "plans": {k: d["plans"][k] for k in keep}, "told": d["told"][-200:]}
    tmp = _path(core).with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
    os.replace(tmp, _path(core))


def _mins(hhmm: str) -> int:
    h, m = (int(x) for x in hhmm.split(":"))
    return h * 60 + m


def _hhmm(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def add_exam(core: "Friday", course: str, day: str) -> dict:
    date.fromisoformat(day)                               # YYYY-MM-DD or ValueError
    course = str(course).strip()[:40]
    if not course:
        raise ValueError("name the course")
    d = load(core)
    e = {"id": secrets.token_hex(3), "course": course, "date": day}
    d["exams"].append(e)
    save(core, d)
    return e


def remove_exam(core: "Friday", eid: str) -> None:
    d = load(core)
    d["exams"] = [e for e in d["exams"] if e["id"] != eid]
    save(core, d)


def todo(core: "Friday", day: date) -> list[dict]:
    """What needs study time, most urgent first."""
    from friday.amizone.alerts import parse_due
    from friday.amizone.sync import get
    items = []
    for e in load(core)["exams"]:
        left = (date.fromisoformat(e["date"]) - day).days
        if 0 <= left <= 14:
            items.append({"title": f"Revise {e['course']} (exam {e['date']})", "kind": "exam", "urgency": left})
    start = datetime.combine(day, datetime.min.time()).timestamp()
    for a in get(core).store.assignments():
        t = parse_due(a.get("due", ""))
        if t and start <= t <= start + 7 * 86400:
            items.append({"title": f"{a['code']} {a['title']}".strip(), "kind": a.get("kind") or "assignment",
                          "urgency": (t - start) / 86400 + 0.5})
    return sorted(items, key=lambda i: i["urgency"])


def free_windows(core: "Friday", day: date, now: datetime | None = None) -> list[tuple[int, int]]:
    from friday.amizone.sync import get
    a, b = (_mins(x) for x in str(core.settings.get("planner.day", "16:00-22:00")).split("-"))
    busy = sorted((_mins(c["start"]), _mins(c.get("end_") or c["start"]) or _mins(c["start"]) + 55)
                  for c in get(core).store.timetable(DAYS[day.weekday()]) if c.get("start"))
    now = now or datetime.now()
    if day == now.date():
        a = max(a, (now.hour * 60 + now.minute + 14) // 15 * 15)
    out, cur = [], a
    for s, e in busy:
        if e <= cur or s >= b:
            continue
        if s > cur:
            out.append((cur, min(s, b)))
        cur = max(cur, e)
    if cur < b:
        out.append((cur, b))
    return [(s, e) for s, e in out if e - s >= BLOCK]


def plan(core: "Friday", day: date, now: datetime | None = None) -> list[dict]:
    items, blocks = todo(core, day), []
    if not items:
        d = load(core)
        d["plans"][day.isoformat()] = []
        save(core, d)
        return []
    i = 0
    for s, e in free_windows(core, day, now):
        t = s
        while t + BLOCK <= e:
            it = items[i % len(items)] if i < 2 * len(items) else items[0]
            blocks.append({"id": secrets.token_hex(3), "start": _hhmm(t), "end": _hhmm(t + BLOCK),
                           "title": it["title"], "kind": it["kind"], "done": False})
            i += 1
            t += BLOCK + BREAK
    d = load(core)
    d["plans"][day.isoformat()] = blocks
    save(core, d)
    core.audit.log("planner", {"day": day.isoformat(), "blocks": len(blocks)}, "-", "user", "plan made", origin="user")
    return blocks


def move(core: "Friday", day: str, bid: str, start: str) -> list[dict]:
    """Drag-and-drop: the block keeps its length and moves to `start`."""
    m = _mins(start)
    d = load(core)
    blocks = d["plans"].get(day) or []
    for b in blocks:
        if b["id"] == bid:
            length = _mins(b["end"]) - _mins(b["start"])
            b["start"], b["end"] = _hhmm(m), _hhmm(min(m + length, 24 * 60 - 1))
    blocks.sort(key=lambda b: b["start"])
    d["plans"][day] = blocks
    save(core, d)
    return blocks


def tick(core: "Friday", now: datetime | None = None) -> list[str]:
    if core.settings.get("planner.reminders", True) is False:
        return []
    now = now or datetime.now()
    d, said = load(core), []
    for b in d["plans"].get(now.date().isoformat()) or []:
        key = f"{now.date().isoformat()}:{b['id']}:{b['start']}"
        if key not in d["told"] and 0 <= now.hour * 60 + now.minute - _mins(b["start"]) < 5 and not b.get("done"):
            d["told"].append(key)
            core.notify("Study block", f"{b['start']}-{b['end']}: {b['title']}", kind="reminder")
            said.append(b["title"])
    if said:
        save(core, d)
    return said
