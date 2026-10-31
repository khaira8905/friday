"""Reminders, timers, alarms and quick notes (Phase 24), kept locally in SQLite (data/features.db).

parse_when("at 6", "in 10 minutes", "tomorrow at 7:30 am", "at 18:00") -> a timestamp. Due reminders are announced on
Friday's tick with a Windows notification and a Telegram message (if the phone remote is on).
"""
from __future__ import annotations

import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS reminders (id INTEGER PRIMARY KEY, text TEXT NOT NULL, due REAL NOT NULL,
  kind TEXT NOT NULL DEFAULT 'reminder', done INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, text TEXT NOT NULL, created REAL NOT NULL);
"""
UNITS = {"s": 1, "sec": 1, "second": 1, "m": 60, "min": 60, "minute": 60, "h": 3600, "hr": 3600, "hour": 3600}


def parse_when(text: str, now: datetime | None = None) -> float:
    """'in 10 minutes', 'at 6', 'at 6:30 pm', 'tomorrow at 7am', 'at 18:00' -> epoch seconds (always in the future)."""
    now = now or datetime.now()
    t = text.lower().strip()
    if m := re.search(r"\bin\s+(\d+)\s*(s|sec|second|m|min|minute|h|hr|hour)s?\b", t):
        return (now + timedelta(seconds=int(m.group(1)) * UNITS[m.group(2)])).timestamp()
    m = re.search(r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm|baje)?\b", t)
    if not m:
        raise ValueError("say when, e.g. 'at 6', 'at 6:30 pm' or 'in 10 minutes'")
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    if not (0 <= h < 24 and 0 <= mi < 60):
        raise ValueError("that isn't a time of day")
    due = now.replace(hour=h, minute=mi, second=0, microsecond=0)
    if "tomorrow" in t or "kal" in t:
        due += timedelta(days=1)
    elif due <= now and not ap and h < 12 and (due + timedelta(hours=12)) > now:
        due += timedelta(hours=12)          # "at 6" said in the afternoon means 6 pm
    elif due <= now:
        due += timedelta(days=1)
    return due.timestamp()


class Store:
    def __init__(self, path: Path):
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)
        self._lock = threading.Lock()

    def add_reminder(self, text: str, due: float, kind: str = "reminder") -> int:
        if not text.strip():
            raise ValueError("what should I remind you about?")
        with self._lock:
            cur = self._db.execute("INSERT INTO reminders(text, due, kind, created) VALUES (?,?,?,?)",
                                   (text.strip()[:300], due, kind, time.time()))
            self._db.commit()
            return int(cur.lastrowid)

    def reminders(self, include_done: bool = False) -> list[dict]:
        q = "SELECT * FROM reminders" + ("" if include_done else " WHERE done = 0") + " ORDER BY due"
        with self._lock:
            return [dict(r) for r in self._db.execute(q)]

    def cancel(self, rid: int) -> bool:
        with self._lock:
            cur = self._db.execute("UPDATE reminders SET done = 2 WHERE id = ? AND done = 0", (rid,))
            self._db.commit()
            return cur.rowcount > 0

    def due(self, now: float | None = None) -> list[dict]:
        now = now or time.time()
        with self._lock:
            rows = [dict(r) for r in self._db.execute("SELECT * FROM reminders WHERE done = 0 AND due <= ?", (now,))]
            self._db.executemany("UPDATE reminders SET done = 1 WHERE id = ?", [(r["id"],) for r in rows])
            self._db.commit()
        return rows

    def add_note(self, text: str) -> int:
        if not text.strip():
            raise ValueError("the note is empty")
        with self._lock:
            cur = self._db.execute("INSERT INTO notes(text, created) VALUES (?,?)", (text.strip()[:4000], time.time()))
            self._db.commit()
            return int(cur.lastrowid)

    def notes(self, query: str = "", limit: int = 50) -> list[dict]:
        with self._lock:
            if query:
                rows = self._db.execute("SELECT * FROM notes WHERE text LIKE ? ORDER BY id DESC LIMIT ?",
                                        (f"%{query}%", limit))
            else:
                rows = self._db.execute("SELECT * FROM notes ORDER BY id DESC LIMIT ?", (limit,))
            return [dict(r) for r in rows]


def store(core) -> Store:
    if "features" not in core.services:
        core.services["features"] = Store(core.paths.data / "features.db")
    return core.services["features"]


def announce_due(core) -> list[dict]:
    """Called on Friday's tick: notify (Windows + Telegram) for every reminder/timer/alarm that is due."""
    rows = store(core).due()
    for r in rows:
        label = {"timer": "Timer done", "alarm": "Alarm"}.get(r["kind"], "Reminder")
        msg = f"{label}: {r['text']}"
        from friday import quiet
        core.notify("Friday", msg, kind=r["kind"])
        core.say(msg, "desktop")
        phone = core.services.get("phone")
        if phone is not None and quiet.allows(core, r["kind"]):
            phone.reply(msg)
        core.audit.log("reminder_due", {"id": r["id"], "kind": r["kind"]}, "-", "auto", msg, origin="system")
    return rows
