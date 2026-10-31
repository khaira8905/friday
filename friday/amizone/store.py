"""Local Amizone data (Phase 27): data/amizone.db, with history so changes can be detected.

A sync produces a *snapshot* (dict of lists: courses, marks, timetable, assignments, notices); `apply()` stores it and
returns what changed (new assignments/quizzes, new marks, new notices, attendance moves). Alerts are built from those
changes plus the due dates (friday/amizone/alerts.py). Each alert is sent once (table `alerts_sent`).
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS courses(code TEXT PRIMARY KEY, name TEXT, faculty TEXT, attended INTEGER, total INTEGER,
  threshold REAL, updated REAL);
CREATE TABLE IF NOT EXISTS attendance_history(code TEXT, t REAL, attended INTEGER, total INTEGER);
CREATE TABLE IF NOT EXISTS marks(code TEXT, item TEXT, score REAL, max REAL, first_seen REAL, PRIMARY KEY(code, item));
CREATE TABLE IF NOT EXISTS timetable(day TEXT, start TEXT, end_ TEXT, code TEXT, room TEXT, faculty TEXT);
CREATE TABLE IF NOT EXISTS assignments(id TEXT PRIMARY KEY, code TEXT, title TEXT, kind TEXT, due TEXT,
  first_seen REAL, gone INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS notices(id TEXT PRIMARY KEY, title TEXT, date TEXT, first_seen REAL);
CREATE TABLE IF NOT EXISTS alerts_sent(key TEXT PRIMARY KEY, t REAL);
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
"""


class Store:
    def __init__(self, path: Path):
        self._db = sqlite3.connect(Path(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)
        self._lock = threading.Lock()

    def _rows(self, sql: str, args=()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args).fetchall()]

    # ---- meta --------------------------------------------------------------------------------------------------
    def meta(self, k: str, default=None):
        r = self._rows("SELECT v FROM meta WHERE k = ?", (k,))
        return json.loads(r[0]["v"]) if r else default

    def set_meta(self, k: str, v) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO meta(k, v) VALUES (?, ?)", (k, json.dumps(v)))
            self._db.commit()

    # ---- writing a snapshot -------------------------------------------------------------------------------------
    def apply(self, snap: dict, now: float | None = None) -> list[dict]:
        now = now or time.time()
        first = self.meta("last_sync") is None          # the first sync records everything without alerting
        changes: list[dict] = []
        with self._lock:
            db = self._db
            for c in snap.get("courses") or []:
                old = db.execute("SELECT attended, total, threshold FROM courses WHERE code = ?", (c["code"],)).fetchone()
                thr = old["threshold"] if old and old["threshold"] else None
                db.execute("INSERT OR REPLACE INTO courses VALUES (?,?,?,?,?,?,?)",
                           (c["code"], c.get("name", ""), c.get("faculty", ""), int(c.get("attended", 0)),
                            int(c.get("total", 0)), thr, now))
                if not old or (old["attended"], old["total"]) != (c.get("attended"), c.get("total")):
                    db.execute("INSERT INTO attendance_history VALUES (?,?,?,?)",
                               (c["code"], now, int(c.get("attended", 0)), int(c.get("total", 0))))
                    if old:
                        changes.append({"kind": "attendance", "code": c["code"], "attended": c.get("attended"),
                                        "total": c.get("total"), "before": (old["attended"], old["total"])})
            for m in snap.get("marks") or []:
                if not db.execute("SELECT 1 FROM marks WHERE code = ? AND item = ?", (m["code"], m["item"])).fetchone():
                    changes.append({**m, "kind": "new_marks"})
                db.execute("INSERT OR REPLACE INTO marks VALUES (?,?,?,?,COALESCE((SELECT first_seen FROM marks "
                           "WHERE code = ? AND item = ?), ?))", (m["code"], m["item"], m.get("score"), m.get("max"),
                                                                  m["code"], m["item"], now))
            if snap.get("timetable") is not None:
                db.execute("DELETE FROM timetable")
                db.executemany("INSERT INTO timetable VALUES (?,?,?,?,?,?)",
                               [(t["day"], t["start"], t.get("end", ""), t.get("code", ""), t.get("room", ""),
                                 t.get("faculty", "")) for t in snap["timetable"]])
            seen = set()
            for a in snap.get("assignments") or []:
                seen.add(a["id"])
                if not db.execute("SELECT 1 FROM assignments WHERE id = ?", (a["id"],)).fetchone():
                    changes.append({**a, "kind": "new_" + (a.get("kind") or "assignment")})
                db.execute("INSERT OR REPLACE INTO assignments VALUES (?,?,?,?,?,COALESCE((SELECT first_seen FROM "
                           "assignments WHERE id = ?), ?), 0)", (a["id"], a.get("code", ""), a.get("title", ""),
                                                                 a.get("kind", "assignment"), a.get("due", ""), a["id"], now))
            if snap.get("assignments") is not None and seen:
                db.execute(f"UPDATE assignments SET gone = 1 WHERE id NOT IN ({','.join('?' * len(seen))})", tuple(seen))
            for n in snap.get("notices") or []:
                if not db.execute("SELECT 1 FROM notices WHERE id = ?", (n["id"],)).fetchone():
                    changes.append({**n, "kind": "new_notice"})
                    db.execute("INSERT INTO notices VALUES (?,?,?,?)", (n["id"], n.get("title", ""), n.get("date", ""), now))
            db.commit()
        self.set_meta("last_sync", now)
        return [] if first else changes

    # ---- reading ----------------------------------------------------------------------------------------------
    def courses(self) -> list[dict]:
        return self._rows("SELECT * FROM courses ORDER BY code")

    def course(self, code: str) -> dict | None:
        q = code.replace(" ", "").upper()
        for c in self.courses():
            if c["code"].replace(" ", "").upper() == q or q in c["code"].replace(" ", "").upper():
                return c
        return None

    def set_threshold(self, code: str, threshold: float | None) -> bool:
        with self._lock:
            n = self._db.execute("UPDATE courses SET threshold = ? WHERE code = ?", (threshold, code)).rowcount
            self._db.commit()
        return n > 0

    def history(self, code: str) -> list[dict]:
        return self._rows("SELECT * FROM attendance_history WHERE code = ? ORDER BY t", (code,))

    def marks(self) -> list[dict]:
        return self._rows("SELECT * FROM marks ORDER BY first_seen DESC")

    def timetable(self, day: str | None = None) -> list[dict]:
        if day:
            return self._rows("SELECT * FROM timetable WHERE day = ? ORDER BY start", (day,))
        return self._rows("SELECT * FROM timetable ORDER BY day, start")

    def assignments(self, include_gone: bool = False) -> list[dict]:
        where = "" if include_gone else "WHERE gone = 0 "
        return self._rows(f"SELECT * FROM assignments {where}ORDER BY due")

    def notices(self, limit: int = 30) -> list[dict]:
        return self._rows("SELECT * FROM notices ORDER BY first_seen DESC, date DESC LIMIT ?", (limit,))

    # ---- alerts sent once ----------------------------------------------------------------------------------
    def once(self, key: str) -> bool:
        """True the first time a key is seen (then the alert is sent); False afterwards."""
        with self._lock:
            try:
                self._db.execute("INSERT INTO alerts_sent VALUES (?, ?)", (key, time.time()))
                self._db.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    def forget(self, prefix: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM alerts_sent WHERE key LIKE ?", (prefix.replace("%", "") + "%",))
            self._db.commit()
