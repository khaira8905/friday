"""Scheduled tasks: schedules.yaml in Friday's folder, run by the daemon's 30-second tick.

    schedules:
      - name: monday_papers
        when: every monday at 08:00        # also: every day at 7:30 pm, every weekday at 9, every 2 hours,
        task: find new arXiv papers on graph neural networks and summarise the top 3   # on 2026-11-02 at 09:00
        enabled: true

The user may edit the file by hand; Friday changes it only through the confirm-tier schedule_add /
schedule_remove tools. A scheduled task runs like any other request (channel "schedule"): confirm-tier
actions inside it wait for the user, they never run unattended. A run missed by more than an hour
(laptop asleep or off) runs ONCE when Friday next checks, at startup or after sleep (Phase 31), never once per
missed period, and the user is told it was late.
"""
from __future__ import annotations

import re
import threading
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import yaml

from friday.tools.base import S, Assessment, ToolError, tool

if TYPE_CHECKING:
    from friday.core import Friday

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
DAY_RX = "|".join(DAYS + [d[:3] for d in DAYS])
NAME_RX = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
MIN_INTERVAL = 15          # minutes; keeps brain usage sane
LATE_LIMIT = timedelta(hours=1)
_lock = threading.Lock()


def _time(s: str) -> str:
    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", s.strip())
    if not m:
        raise ValueError(f"can't read the time '{s}'")
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    if not (0 <= h < 24 and 0 <= mi < 60):
        raise ValueError(f"'{s}' is not a time of day")
    return f"{h:02d}:{mi:02d}"


def parse_when(text: str) -> dict:
    t = re.sub(r"\s+", " ", text.strip().lower().replace(".", ""))
    if m := re.fullmatch(r"every (\d+) (minute|minutes|min|mins|hour|hours|hr|hrs)", t):
        n = int(m.group(1)) * (60 if m.group(2).startswith("h") else 1)
        if n < MIN_INTERVAL:
            raise ValueError(f"the shortest interval is {MIN_INTERVAL} minutes")
        return {"kind": "interval", "minutes": n}
    if m := re.fullmatch(r"every hour", t):
        return {"kind": "interval", "minutes": 60}
    if m := re.fullmatch(r"on (\d{4}-\d{2}-\d{2}) at (.+)", t):
        at = datetime.fromisoformat(f"{m.group(1)}T{_time(m.group(2))}")
        return {"kind": "once", "at": at.isoformat(timespec="minutes")}
    if m := re.fullmatch(r"(?:every day|daily|everyday) at (.+)", t):
        return {"kind": "weekly", "days": list(range(7)), "time": _time(m.group(1))}
    if m := re.fullmatch(r"every (weekday|weekend)s? at (.+)", t):
        return {"kind": "weekly", "days": [0, 1, 2, 3, 4] if m.group(1) == "weekday" else [5, 6],
                "time": _time(m.group(2))}
    if m := re.fullmatch(rf"every ((?:(?:{DAY_RX})s?(?:,? (?:and )?)?)+) at (.+)", t):
        days = sorted({next(i for i, d in enumerate(DAYS) if d.startswith(w[:3]))
                       for w in re.findall(DAY_RX, m.group(1))})
        return {"kind": "weekly", "days": days, "time": _time(m.group(2))}
    raise ValueError("say it like 'every monday at 8:00', 'every day at 7 pm', 'every weekday at 9', "
                     "'every 2 hours' or 'on 2026-11-02 at 09:00'")


def next_after(spec: dict, after: datetime) -> datetime | None:
    """First run time strictly after `after` (None for a finished one-off)."""
    if spec["kind"] == "interval":
        return after + timedelta(minutes=spec["minutes"])
    if spec["kind"] == "once":
        at = datetime.fromisoformat(spec["at"])
        return at if at > after else None
    hh, mm = map(int, spec["time"].split(":"))
    for i in range(8):
        day = (after + timedelta(days=i)).replace(hour=hh, minute=mm, second=0, microsecond=0)
        if day > after and day.weekday() in spec["days"]:
            return day
    return None


class Schedules:
    def __init__(self, core: "Friday"):
        self.core = core
        self.path = core.paths.schedules_file

    def load(self) -> list[dict]:
        if not self.path.exists():
            return []
        with _lock:
            raw = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
        out = []
        for s in raw.get("schedules") or []:
            if isinstance(s, dict) and s.get("name") and s.get("when") and s.get("task"):
                out.append(s)
        return out

    def save(self, items: list[dict]) -> None:
        head = ("# Friday's scheduled tasks. You can edit this file; Friday changes it only after you approve.\n"
                "# when: 'every monday at 08:00', 'every day at 7 pm', 'every weekday at 9', 'every 2 hours',\n"
                "#       'on 2026-11-02 at 09:00'\n")
        body = yaml.safe_dump({"schedules": items}, sort_keys=False, allow_unicode=True)
        with _lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(head + body, encoding="utf-8")
            tmp.replace(self.path)

    # ---- running ------------------------------------------------------------------------------
    def _last(self) -> dict:
        return dict(self.core.state.get("schedules_last") or {})

    def due(self, now: datetime | None = None) -> tuple[list[dict], list[dict]]:
        """(due now, missed). Marks both as handled."""
        now = now or datetime.now()
        last = self._last()
        due, missed = [], []
        for s in self.load():
            if s.get("enabled") is False:
                continue
            try:
                spec = parse_when(str(s["when"]))
            except ValueError:
                continue
            base = last.get(s["name"]) or s.get("created")
            if not base:   # written by hand: start counting from the first time Friday sees it
                last[s["name"]] = now.isoformat(timespec="seconds")
                self.core.state.set("schedules_last", last)
                continue
            base_dt = datetime.fromisoformat(str(base).replace(" ", "T"))
            nxt = next_after(spec, base_dt)
            if nxt is None or nxt > now:
                continue
            last[s["name"]] = now.isoformat(timespec="seconds")
            (missed if now - nxt > LATE_LIMIT and spec["kind"] != "interval" else due).append(s)
        if due or missed:
            self.core.state.set("schedules_last", last)
        return due, missed

    def tick(self) -> None:
        from friday.core import Task
        due, missed = self.due()
        for s in missed:                                  # Phase 31: catch up once, never repeatedly
            self.core.system_note("Schedule", f"Running '{s['name']}' late: its time passed while I was off or asleep.",
                                  kind="schedule")
        for s in due + missed:
            self.core.system_note("Schedule", f"Starting the scheduled task '{s['name']}'.", kind="schedule")
            self.core.audit.log("schedule_run", {"name": s["name"]}, "-", "auto", s["task"][:200],
                                origin="schedule", channel="schedule")
            self.core.enqueue(Task(text=str(s["task"]), channel="schedule", flags={"schedule": s["name"]}))


def _get(core: "Friday") -> Schedules:
    if "schedules" not in core.services:
        core.services["schedules"] = Schedules(core)
    return core.services["schedules"]


def describe(s: dict) -> str:
    state = "" if s.get("enabled", True) else " (disabled)"
    return f"- {s['name']}: {s['when']} → {s['task']}{state}"


@tool("list_schedules", "List Friday's scheduled tasks.")
def list_schedules(args: dict, core: "Friday"):
    items = _get(core).load()
    return "\n".join(describe(s) for s in items) or "No scheduled tasks."


def _assess_add(args: dict, core: "Friday") -> Assessment:
    name = (args.get("name") or "").strip().lower()
    if not NAME_RX.match(name):
        raise ToolError("name must be lower_case_with_underscores, e.g. monday_papers")
    try:
        parse_when(args.get("when") or "")
    except ValueError as e:
        raise ToolError(str(e)) from None
    if not (args.get("task") or "").strip():
        raise ToolError("what should the task do?")
    if any(s["name"] == name for s in _get(core).load()):
        raise ToolError(f"a schedule called {name} already exists; remove it first")
    return Assessment(title="Add a scheduled task",
                      payload={"name": name, "when": args["when"], "task": args["task"]})


@tool("schedule_add", "Add a scheduled task. when (English): 'every monday at 08:00', 'every day at 7 pm', "
      "'every weekday at 9', 'every 2 hours' (min 15 minutes) or 'on 2026-11-02 at 09:00'. task: the request "
      "to run, written as the user would say it. Asks the user first.",
      {"name": S, "when": S, "task": S}, ["name", "when", "task"], assess=_assess_add)
def schedule_add(args: dict, core: "Friday"):
    sch = _get(core)
    items = sch.load()
    name = args["name"].strip().lower()
    spec = parse_when(args["when"])
    items.append({"name": name, "when": args["when"].strip(), "task": args["task"].strip(), "enabled": True,
                  "created": datetime.now().isoformat(timespec="seconds")})
    sch.save(items)
    nxt = next_after(spec, datetime.now())
    return f"Scheduled {name}. Next run: {nxt.strftime('%a %d %b %Y %H:%M') if nxt else 'never (time passed)'}."


def _assess_remove(args: dict, core: "Friday") -> Assessment:
    s = next((s for s in _get(core).load() if s["name"] == (args.get("name") or "").strip().lower()), None)
    if not s:
        raise ToolError(f"no schedule called {args.get('name')}")
    return Assessment(title="Remove a scheduled task", payload={"name": s["name"], "when": s["when"], "task": s["task"]})


@tool("schedule_remove", "Remove a scheduled task by name. Asks the user first.", {"name": S}, ["name"],
      assess=_assess_remove)
def schedule_remove(args: dict, core: "Friday"):
    sch = _get(core)
    name = args["name"].strip().lower()
    sch.save([s for s in sch.load() if s["name"] != name])
    return f"Removed the schedule {name}."
