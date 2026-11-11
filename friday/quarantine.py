"""Phase 38: the quarantine. Suspicious memory or skill text waits here for the user's review.

data/quarantine.db
  items(id, kind 'memory'|'skill', text, meta JSON, reasons JSON, source, created 'YYYY-MM-DD HH:MM')
Nothing in here is ever searched, recalled or put into a prompt. Only the panel reads it (GET /api/quarantine) and
only the user resolves an item: "approve" hands it back to the caller to save, "delete" drops it. Secrets never get
this far (they are refused before quarantine). Capped at MAX_ITEMS; the oldest go first.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable

MAX_ITEMS = 200
MAX_TEXT = 8000


class Suspicious(ValueError):
    """Raised instead of saving: the text was quarantined (qid) for these reasons."""

    def __init__(self, reasons: list[str], qid: int | None = None):
        self.reasons, self.qid = list(reasons), qid
        where = f" It is in quarantine as Q{qid} for the user to review in the panel (Memory tab)." if qid else ""
        super().__init__("not saved: this looks like an instruction rather than a fact (" + "; ".join(reasons) + ")."
                         + where)


class Quarantine:
    def __init__(self, path: Path, on_add: Callable[[dict], None] | None = None):
        self._lock = threading.Lock()
        self.on_add = on_add
        self._db = sqlite3.connect(Path(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, "
                         "text TEXT NOT NULL, meta TEXT NOT NULL DEFAULT '{}', reasons TEXT NOT NULL DEFAULT '[]', "
                         "source TEXT NOT NULL DEFAULT '', created TEXT NOT NULL)")
        self._db.commit()

    @staticmethod
    def _raw(r) -> dict:
        return {"id": r["id"], "kind": r["kind"], "text": r["text"], "meta": json.loads(r["meta"]),
                "reasons": json.loads(r["reasons"]), "source": r["source"], "created": r["created"]}

    def add(self, kind: str, text: str, reasons: list[str], meta: dict | None = None, source: str = "") -> int:
        from friday import memscan
        if memscan.has_secret(text):
            raise ValueError("that looks like a password or key; it is stored nowhere")
        with self._lock:
            cur = self._db.execute("INSERT INTO items(kind, text, meta, reasons, source, created) VALUES (?,?,?,?,?,?)",
                                   (kind, text[:MAX_TEXT], json.dumps(meta or {}), json.dumps(reasons), source,
                                    datetime.now().strftime("%Y-%m-%d %H:%M")))
            self._db.execute("DELETE FROM items WHERE id NOT IN (SELECT id FROM items ORDER BY id DESC LIMIT ?)",
                             (MAX_ITEMS,))
            self._db.commit()
            qid = int(cur.lastrowid)
        if self.on_add:
            try:
                self.on_add({"id": qid, "kind": kind, "reasons": reasons, "source": source})
            except Exception:  # noqa: BLE001 — a failed notification must not lose the quarantine entry
                pass
        return qid

    def list(self) -> list[dict]:
        """For the review screen: invisible characters are shown as [U+XXXX]."""
        from friday import memscan
        with self._lock:
            rows = self._db.execute("SELECT * FROM items ORDER BY id DESC").fetchall()
        return [{**self._raw(r), "text": memscan.clean(r["text"])} for r in rows]

    def count(self) -> int:
        with self._lock:
            return int(self._db.execute("SELECT COUNT(*) FROM items").fetchone()[0])

    def take(self, qid: int) -> dict | None:
        """Remove an item and return it as stored."""
        with self._lock:
            r = self._db.execute("SELECT * FROM items WHERE id = ?", (qid,)).fetchone()
            if not r:
                return None
            self._db.execute("DELETE FROM items WHERE id = ?", (qid,))
            self._db.commit()
        return self._raw(r)
