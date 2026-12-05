"""Amizone alerts (Phase 27): new assignments and quizzes, due dates (3 days, 1 day, 3 hours before), attendance
below 80 % (warning) or 75 % (danger), new marks and new notices. Each alert goes out once (store.once), through a
Windows notification and Telegram. Danger-level alerts are urgent (they get through Sleep mode, Phase 29).
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from friday.amizone.bunk import advice, level, pct

if TYPE_CHECKING:
    from friday.amizone.store import Store
    from friday.core import Friday

DUE_FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%d", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%d-%b-%Y %H:%M", "%d-%b-%Y")


@dataclass
class Alert:
    key: str
    level: str          # info | warning | danger
    title: str
    text: str
    kind: str = "amizone"


def parse_due(s: str) -> float | None:
    s = (s or "").strip()
    for fmt in DUE_FORMATS:
        try:
            dt = datetime.strptime(s, fmt)
            if fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%b-%Y"):
                dt = dt.replace(hour=23, minute=59)
            return dt.timestamp()
        except ValueError:
            continue
    return None


def _when(seconds: float) -> str:
    h = seconds / 3600
    return f"{h:.0f} hours" if h < 36 else f"{h / 24:.0f} days"


def build(store: "Store", changes: list[dict], now: float | None = None, offsets_h=(72, 24, 3),
          warn: float = 80.0, danger: float = 75.0) -> list[Alert]:
    now = now or time.time()
    out: list[Alert] = []
    for c in changes:
        k = c["kind"]
        if k in ("new_assignment", "new_quiz"):
            what = "quiz" if k == "new_quiz" else "assignment"
            out.append(Alert(f"new:{c['id']}", "info", f"New {what} on Amizone",
                             f"{c.get('code', '')}: {c.get('title', '')}" + (f" (due {c['due']})" if c.get("due") else "")))
        elif k == "new_marks":
            out.append(Alert(f"marks:{c['code']}:{c['item']}", "info", "New marks on Amizone",
                             f"{c['code']} {c['item']}: {c.get('score')}/{c.get('max')}"))
        elif k == "new_notice":
            out.append(Alert(f"notice:{c['id']}", "info", "New Amizone notice", c.get("title", "")))
        elif k == "attendance":                          # Phase 50: what changed in this course since the last sync
            a = change_alert(store, c)
            if a:
                out.append(a)
    for a in store.assignments():
        due = parse_due(a.get("due", ""))
        if due is None or due <= now:
            continue
        for off in sorted(offsets_h):              # the nearest window reached (3 h before 1 day before 3 days)
            if now >= due - off * 3600:
                out.append(Alert(f"due:{a['id']}:{off}", "warning" if off <= 24 else "info",
                                 f"Due in {_when(due - now)}", f"{a['code']}: {a['title']} (due {a['due']})"))
                break                                    # only the nearest reminder for this check
    for c in store.courses():
        p = pct(c["attended"], c["total"])
        lv = level(p, warn, danger)
        if lv == "ok":
            store.forget(f"att:{c['code']}:")            # back above: a later drop alerts again
            continue
        thr = (c.get("threshold") or 0.75)
        out.append(Alert(f"att:{c['code']}:{lv}", lv, f"Attendance {'danger' if lv == 'danger' else 'warning'}: "
                                                         f"{c['code']}", advice(c["code"], c["attended"], c["total"], thr)))
    return [a for a in out if store.once(a.key)]


def change_alert(store: "Store", c: dict) -> Alert | None:
    """'CSE207: marked absent in 1 class today. Now 26/37 = 70.3%. Attend the next 5 classes ...' (Phase 50)."""
    a0, t0 = (int(x or 0) for x in c.get("before") or (0, 0))
    a1, t1 = int(c.get("attended") or 0), int(c.get("total") or 0)
    present, absent = max(0, a1 - a0), max(0, (t1 - t0) - (a1 - a0))
    if not present and not absent:
        return None
    what = []
    if absent:
        what.append(f"marked absent in {absent} class{'es' if absent > 1 else ''}")
    if present:
        what.append(f"present in {present}")
    row = store.course(c["code"]) or {}
    thr = row.get("threshold") or 0.75
    text = f"{c['code']}: {' and '.join(what)} since the last sync. Now " + advice(c["code"], a1, t1, thr).split(": ", 1)[1]
    return Alert(f"attchg:{c['code']}:{a1}/{t1}", "warning" if absent else "info",
                 f"{'Marked absent' if absent else 'Attendance'}: {c['code']}", text)


def send(core: "Friday", alerts: list[Alert]) -> None:
    for a in alerts:                     # Phase 31: publish only; friday/notifier.py delivers (quiet rules apply)
        kind = "amizone_danger" if a.level == "danger" else "amizone"
        core.audit.log("amizone_alert", {"key": a.key, "level": a.level}, "-", "auto", a.title, origin="system")
        core.emit("alert", kind=kind, level=a.level, title=a.title, text=a.text)
