"""Phase 51: the morning and evening brief (Home > Briefing; `brief.morning` default 08:00, `brief.evening` 21:00,
`brief.speak` to hear it). Built on the laptop from what Friday already knows: attendance warnings, assignments due
soon, today's (or tomorrow's) timetable, unread mail per account and the weather. Shown on Home, sent as one
notification, spoken only if asked (never in a quiet mode: core.notify / voice follow the quiet rules).
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def amizone_part(core: "Friday", evening: bool, now: float | None = None) -> list[str]:
    from friday.amizone import bunk
    from friday.amizone.alerts import parse_due
    from friday.amizone.sync import get
    now = now or time.time()
    store = get(core).store
    out = []
    warn = float(core.settings.get("amizone.warn_percent", 80))
    low = [c for c in store.courses() if bunk.pct(c["attended"], c["total"]) < warn]
    if low:
        out.append("Attendance to watch: " + "; ".join(bunk.advice(c["code"], c["attended"], c["total"],
                                                                     c.get("threshold") or 0.75) for c in low[:4]))
    due = sorted((a for a in store.assignments() if (t := parse_due(a.get("due", ""))) and now < t <= now + 3 * 86400),
                 key=lambda a: parse_due(a["due"]) or 0)
    if due:
        out.append("Due soon: " + "; ".join(f"{a['code']} {a['title']} ({a['due']})" for a in due[:5]) + ".")
    day = datetime.fromtimestamp(now) + (timedelta(days=1) if evening else timedelta())
    classes = store.timetable(DAYS[day.weekday()])
    label = "Tomorrow" if evening else "Today"
    out.append(f"{label}'s classes: " + (", ".join(f"{c['start']} {c['code']}" + (f" ({c['room']})" if c.get("room")
                                                                                   else "") for c in classes)
                                         if classes else "none") + ".")
    return out


def build(core: "Friday", evening: bool = False, now: float | None = None) -> str:
    from friday.features import desk
    hello = "Good evening." if evening else "Good morning."
    base = desk.briefing(core).replace("Good morning.", hello)
    base = base.replace(" For Amizone, say 'check Amizone' (it also syncs by itself every few hours).", "")
    try:
        extra = amizone_part(core, evening, now)
    except Exception:  # noqa: BLE001 — Amizone not set up yet: the rest of the brief still goes out
        extra = []
    return " ".join([base] + extra)


def tick(core: "Friday", now: datetime | None = None) -> str:
    now = now or datetime.now()
    hm, today = now.strftime("%H:%M"), now.strftime("%Y-%m-%d")
    done = dict(core.state.get("briefs_done") or {})
    for which, default in (("morning", "08:00"), ("evening", "21:00")):
        at = str(core.settings.get(f"brief.{which}", default) or "")
        if not at or hm < at.zfill(5) or done.get(which) == today:
            continue
        if hm > _plus(at, 120):                          # Friday was off: a brief more than 2 h late is skipped
            done[which] = today
            continue
        done[which] = today
        core.state.set("briefs_done", done)
        text = build(core, evening=which == "evening", now=now.timestamp())
        core.state.set("briefing_text", text)
        core.system_note(f"Friday {which} brief", text, important=True, kind="briefing")
        voice = core.services.get("voice")
        if core.settings.get("brief.speak", False) and voice is not None and hasattr(voice, "say"):
            from friday import quiet
            if not quiet.silences_voice(core):
                voice.say(text)
        return text
    core.state.set("briefs_done", done)
    return ""


def _plus(hhmm: str, minutes: int) -> str:
    h, m = (int(x) for x in hhmm.split(":"))
    t = h * 60 + m + minutes
    return "23:59" if t >= 24 * 60 else f"{t // 60:02d}:{t % 60:02d}"
