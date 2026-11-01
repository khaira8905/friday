"""Quiet modes (Phase 29): Do Not Disturb, Focus, Study and Sleep.

dnd    Friday's notifications and voice are silenced; notifications are held and shown in the summary afterwards.
focus  dnd + the focus sites are blocked + apps on the block list are minimised every 30 s.
study  focus + a Pomodoro timer (25 min work / 5 min break, a 15 min break every 4th), with a session log.
sleep  everything quiet except alarms and danger-level Amizone alerts.

Allow-lists (prefs): `quiet.allow_contacts` (senders whose messages still get through) and `quiet.allow_kinds`
(alert kinds that still get through; default alarm, amizone_danger, approval, handoff). Sleep ignores both and only
lets alarms and amizone_danger through. Modes only ever make Friday quieter or stricter; they never allow anything.
Windows' own Focus Assist is NOT switched: changing Windows settings is a fixed `never` rule (see PROGRESS.md).
"""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday

MODES = {"dnd": "Do Not Disturb", "focus": "Focus", "study": "Study", "sleep": "Sleep"}
DEFAULT_MIN = {"dnd": 60, "focus": 50, "study": 100, "sleep": 8 * 60}
DEFAULT_KINDS = ["alarm", "amizone_danger", "approval", "handoff"]
SLEEP_KINDS = {"alarm", "amizone_danger"}
WORK, SHORT, LONG = 25, 5, 15
COLORS = {"dnd": (160, 120, 255), "focus": (255, 176, 46), "study": (63, 214, 138), "sleep": (90, 120, 200)}


def current(core: "Friday", now: float | None = None) -> dict | None:
    q = core.state.get("quiet") or None
    if q and q.get("until") and (now or time.time()) >= q["until"]:
        return None
    return q


def active_mode(core: "Friday") -> str:
    q = current(core)
    return q["mode"] if q else ""


def start(core: "Friday", mode: str, minutes: float | None = None) -> str:
    if mode not in MODES:
        raise ValueError("mode must be dnd, focus, study or sleep")
    if current(core):
        stop(core, quiet=True)
    minutes = float(minutes or DEFAULT_MIN[mode])
    if not 1 <= minutes <= 24 * 60:
        raise ValueError("between 1 minute and 24 hours")
    now = time.time()
    q = {"mode": mode, "started": now, "until": now + minutes * 60, "held": []}
    if mode == "study":
        q["pomodoro"] = {"phase": "work", "n": 1, "phase_end": now + WORK * 60}
    core.state.set("quiet", q)
    core.audit.log("quiet_start", {"mode": mode, "minutes": minutes}, "-", "user", MODES[mode], origin="user")
    if mode in ("focus", "study"):
        minimise_blocked_apps(core)
    core.emit("state")
    end = datetime.fromtimestamp(q["until"]).strftime("%H:%M")
    return f"{MODES[mode]} on until {end}." + (" First Pomodoro: 25 minutes." if mode == "study" else "")


def stop(core: "Friday", quiet: bool = False) -> str:
    q = core.state.get("quiet")
    if not q:
        return "No quiet mode is on."
    core.state.set("quiet", None)
    mins = max(0.0, (min(time.time(), q["until"]) - q["started"]) / 60)
    if q["mode"] in ("focus", "study") and mins >= 1:
        log = core.state.get("focus_log") or []
        log.append({"day": date.today().isoformat(), "mode": q["mode"], "minutes": round(mins, 1),
                    "pomodoros": (q.get("pomodoro") or {}).get("done", 0)})
        core.state.set("focus_log", log[-500:])
    s = summary(core, q, mins)
    core.state.set("quiet_summary", s)
    core.audit.log("quiet_stop", {"mode": q["mode"]}, "-", "user", f"{mins:.0f} min, {len(q['held'])} held",
                   origin="user")
    core.emit("state")
    if quiet:
        return ""
    text = (f"{MODES[q['mode']]} off after {mins:.0f} min. Held back: {len(q['held'])}. "
            f"Focus today {s['today']:.0f} min, this week {s['week']:.0f} min, streak {s['streak']} day(s).")
    core.remember_notification("Friday", text, "quiet")
    core.emit("notify", title="Friday", text=text)
    return text


def summary(core: "Friday", q: dict, minutes: float) -> dict:
    log = core.state.get("focus_log") or []
    today = date.today()
    week_start = today - timedelta(days=today.weekday())
    by_day: dict[str, float] = {}
    for e in log:
        by_day[e["day"]] = by_day.get(e["day"], 0) + e["minutes"]
    streak, d = 0, today
    while by_day.get(d.isoformat(), 0) >= 25:
        streak += 1
        d -= timedelta(days=1)
    return {"mode": q["mode"], "minutes": round(minutes, 1), "held": q.get("held", []),
            "today": by_day.get(today.isoformat(), 0.0),
            "week": sum(v for k, v in by_day.items() if k >= week_start.isoformat()), "streak": streak}


def allows(core: "Friday", kind: str = "", sender: str = "", urgent: bool = False) -> bool:
    """May this notification / message / alert interrupt the user right now?"""
    q = current(core)
    if not q:
        return True
    if q["mode"] == "sleep":
        return kind in SLEEP_KINDS
    kinds = set(core.settings.get("quiet.allow_kinds", DEFAULT_KINDS) or [])
    contacts = {str(c).lower() for c in core.settings.get("quiet.allow_contacts", []) or []}
    return (kind in kinds) or (bool(sender) and sender.lower() in contacts)


def hold(core: "Friday", title: str, text: str, kind: str = "") -> None:
    q = core.state.get("quiet")
    if q:
        q["held"] = (q.get("held") or []) + [{"t": time.time(), "title": title, "text": text[:300], "kind": kind}]
        q["held"] = q["held"][-200:]
        core.state.set("quiet", q)


def silences_voice(core: "Friday") -> bool:
    return bool(current(core))


def blocks_sites(core: "Friday") -> bool:
    return active_mode(core) in ("focus", "study")


def progress(core: "Friday") -> tuple[float, tuple] | None:
    """(fraction of the session left, ring colour) for the countdown on the orb ring."""
    q = current(core)
    if not q:
        return None
    total = max(1.0, q["until"] - q["started"])
    return max(0.0, min(1.0, (q["until"] - time.time()) / total)), COLORS[q["mode"]]


def minimise_blocked_apps(core: "Friday") -> int:
    apps = {str(a).lower().removesuffix(".exe") for a in core.settings.get("quiet.block_apps", []) or []}
    if not apps:
        return 0
    import ctypes

    from friday.desktop import UIABackend
    n = 0
    for w in UIABackend().windows():         # plain Win32 enumeration (no UI Automation)
        if w.app.removesuffix(".exe") in apps and not ctypes.windll.user32.IsIconic(w.hwnd):
            ctypes.windll.user32.ShowWindow(w.hwnd, 6)          # SW_MINIMIZE (never closes anything)
            n += 1
    return n


def tick(core: "Friday") -> None:
    """Every 30 s: end expired sessions (with the summary), Pomodoro phases, and the app block list."""
    q = core.state.get("quiet")
    if not q:
        return
    now = time.time()
    if now >= q["until"]:
        core.system_note("Friday", stop(core), kind="quiet")
        return
    pomo = q.get("pomodoro")
    if pomo and now >= pomo["phase_end"]:
        if pomo["phase"] == "work":
            pomo["done"] = pomo.get("done", 0) + 1
            long_break = pomo["done"] % 4 == 0
            pomo.update(phase="break", phase_end=now + (LONG if long_break else SHORT) * 60)
            msg = f"Pomodoro {pomo['done']} done. {'Long' if long_break else 'Short'} break: " \
                  f"{LONG if long_break else SHORT} minutes."
        else:
            pomo.update(phase="work", n=pomo["n"] + 1, phase_end=now + WORK * 60)
            msg = f"Break over. Pomodoro {pomo['n']}: 25 minutes."
        core.state.set("quiet", q)
        core.remember_notification("Study", msg, "pomodoro")
        core.emit("notify", title="Study", text=msg)      # the user asked for these, so they always show
    if q["mode"] in ("focus", "study"):
        minimise_blocked_apps(core)


def parse(text: str) -> tuple[str, float | None]:
    """'focus for 50 minutes' -> ('focus', 50); 'stop dnd' -> ('off', None); 'sleep mode' -> ('sleep', None)."""
    import re
    t = text.lower().strip()
    if re.match(r"(stop|end|turn off|disable|exit|cancel)\b", t):
        return "off", None
    mode = "dnd" if re.search(r"do not disturb|\bdnd\b", t) else next((m for m in ("study", "focus", "sleep")
                                                                        if m in t), "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(h|hr|hrs|hour|hours|m|min|mins|minutes?)?\b", t)
    minutes = None
    if m:                                    # a bare number ("/dnd 30") means minutes
        minutes = float(m.group(1)) * (60 if (m.group(2) or "m").startswith("h") else 1)
    return mode, minutes
