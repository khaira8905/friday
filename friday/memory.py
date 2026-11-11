"""Friday's memory: local SQLite with FTS5 full-text search (no embedding model, to save RAM).

data/memory.db
  memories(id, text, tags, created 'YYYY-MM-DD HH:MM', source)   + FTS5 index memories_fts(text, tags)
Secrets are refused: values that look like passwords, OTPs or API keys never go into memory.
Private memories (Phase 25): the text is DPAPI-encrypted in column `enc`, the plain column holds "(private)", they
are never searched or recalled into a prompt, and only the panel's Memory tab shows them (decrypted).
"""
from __future__ import annotations

import re
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

from friday import secure

SCHEMA = """
CREATE TABLE IF NOT EXISTS memories(
  id INTEGER PRIMARY KEY, text TEXT NOT NULL, tags TEXT NOT NULL DEFAULT '',
  created TEXT NOT NULL, source TEXT NOT NULL DEFAULT '');
CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
  text, tags, content='memories', content_rowid='id', tokenize='unicode61 remove_diacritics 2');
CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
  INSERT INTO memories_fts(rowid, text, tags) VALUES (new.id, new.text, new.tags); END;
CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
  INSERT INTO memories_fts(memories_fts, rowid, text, tags) VALUES ('delete', old.id, old.text, old.tags); END;
"""

SECRET_RX = re.compile(
    r"(pass(word|wd|code)?|pwd|otp|pin|api[ _-]?key|secret|token|cvv)\s*(is|:|=|-)\s*\S+"
    r"|\b(sk-[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{30,}|ghp_[A-Za-z0-9]{30,}|\d{3,4}:[A-Za-z0-9_-]{30,})", re.I)
STOP = set("the a an and or of to in on for is are was were be it this that with my me i you your what when where "
           "how who which do does did can could should would will please friday kya hai hain ka ki ke ko se me mein "
           "aur ya to tha thi".split())


def looks_secret(text: str) -> bool:
    from friday import memscan
    return bool(SECRET_RX.search(text)) or memscan.has_secret(text)


def fts_query(text: str) -> str:
    """Safe MATCH string (friday/fts.py): quoted tokens, operators dropped, capped by count, never cut mid-token."""
    from friday import fts
    return fts.match_query(text, STOP, 3)


class Memory:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)
        cols = {r[1] for r in self._db.execute("PRAGMA table_info(memories)")}
        if "private" not in cols:
            self._db.execute("ALTER TABLE memories ADD COLUMN private INTEGER NOT NULL DEFAULT 0")
            self._db.execute("ALTER TABLE memories ADD COLUMN enc BLOB")
        self._db.commit()
        self.quarantine = None                 # Phase 38: set by core (friday/quarantine.py)

    def _scan(self, text: str, tags: str, source: str, private: bool) -> None:
        """Phase 38: suspicious text (prompt injection, hidden instructions) is quarantined, never saved."""
        from friday import memscan
        from friday.quarantine import Suspicious
        reasons = memscan.scan(f"{text} | {tags}")
        if reasons:
            qid = None
            if self.quarantine:
                qid = self.quarantine.add("memory", text, reasons, {"tags": tags, "private": private}, source)
            raise Suspicious(reasons, qid)

    @staticmethod
    def _row(r) -> dict:
        d = {k: r[k] for k in ("id", "text", "tags", "created")}
        if "private" in r.keys() and r["private"]:
            d["text"], d["private"] = secure.unprotect(r["enc"]).decode("utf-8"), True
        return d

    def add_private(self, text: str, tags: str = "", source: str = "", reviewed: bool = False) -> int:
        text = text.strip()
        if not text or looks_secret(text):
            raise ValueError("nothing to remember" if not text else "that looks like a password or key")
        if not reviewed:
            self._scan(text, tags, source, True)
        with self._lock:
            cur = self._db.execute("INSERT INTO memories(text, tags, created, source, private, enc) "
                                   "VALUES ('(private)', ?, ?, ?, 1, ?)",
                                   (tags.strip()[:200], datetime.now().strftime("%Y-%m-%d %H:%M"), source,
                                    secure.protect(text[:2000].encode("utf-8"))))
            self._db.commit()
            return int(cur.lastrowid)

    def add(self, text: str, tags: str = "", source: str = "", reviewed: bool = False) -> int:
        """reviewed=True only when the user approved this exact text in the quarantine review."""
        text = text.strip()
        if not text:
            raise ValueError("nothing to remember")
        if looks_secret(text):
            raise ValueError("that looks like a password or key; secrets go in the vault, never in memory")
        if not reviewed:
            self._scan(text, tags, source, False)
        with self._lock:
            cur = self._db.execute("INSERT INTO memories(text, tags, created, source) VALUES (?,?,?,?)",
                                   (text[:2000], tags.strip()[:200], datetime.now().strftime("%Y-%m-%d %H:%M"), source))
            self._db.commit()
            return int(cur.lastrowid)

    def search(self, query: str, limit: int = 10) -> list[dict]:
        from friday import fts
        q = fts_query(query)
        cols = "m.id, m.text, m.tags, m.created, m.source"
        with self._lock:
            if q:
                try:
                    rows = self._db.execute(
                        f"SELECT {cols} FROM memories_fts f JOIN memories m ON m.id = f.rowid "
                        "WHERE memories_fts MATCH ? AND m.private = 0 ORDER BY bm25(memories_fts) LIMIT ?",
                        (q, limit)).fetchall()
                    return [dict(r) for r in rows]
                except sqlite3.OperationalError:
                    pass                                   # never surface an FTS error: use the plain search below
            if not (query or "").strip():
                return []
            rows = self._db.execute(f"SELECT {cols} FROM memories m WHERE m.private = 0 AND (m.text LIKE ? ESCAPE '\\' "
                                    "OR m.tags LIKE ? ESCAPE '\\') ORDER BY m.id DESC LIMIT ?",
                                    (fts.like_pattern(query), fts.like_pattern(query), limit)).fetchall()
        return [dict(r) for r in rows]

    def relevant(self, text: str, limit: int = 5) -> list[str]:
        return [f"{r['text']} ({r['created'][:10]})" for r in self.search(text, limit)]

    def list(self, query: str = "", limit: int = 200, private: bool = False) -> list[dict]:
        """private=True (the panel only) includes private memories, decrypted."""
        if query.strip():
            return self.search(query, limit)
        where = "" if private else "WHERE private = 0 "
        with self._lock:
            rows = self._db.execute(f"SELECT * FROM memories {where}ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [self._row(r) for r in rows]

    def get(self, mid: int, private: bool = False) -> dict | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM memories WHERE id = ?", (mid,)).fetchone()
        if not r or (r["private"] and not private):
            return {"id": r["id"], "text": "(private memory)", "tags": r["tags"], "created": r["created"],
                    "private": True} if r else None
        return self._row(r)

    def update(self, mid: int, text: str, tags: str | None = None) -> bool:
        """The user editing a memory in the panel. Secrets are refused here too."""
        text = text.strip()
        if not text:
            raise ValueError("a memory can't be empty")
        if looks_secret(text):
            raise ValueError("that looks like a password or key; secrets go in the vault, never in memory")
        from friday import memscan
        from friday.quarantine import Suspicious
        reasons = memscan.scan(f"{text} | {tags or ''}")
        if reasons:                                     # an edit is the user's own typing: refused, not quarantined
            raise Suspicious(reasons)
        old = self.get(mid)
        if not old:
            return False
        tags = old["tags"] if tags is None else tags.strip()[:200]
        private = bool(old.get("private"))
        indexed = "(private)" if private else old["text"]     # what the FTS index holds for this row
        with self._lock:
            self._db.execute("INSERT INTO memories_fts(memories_fts, rowid, text, tags) VALUES ('delete', ?, ?, ?)",
                             (mid, indexed, old["tags"]))
            if private:
                self._db.execute("UPDATE memories SET enc = ?, tags = ? WHERE id = ?",
                                 (secure.protect(text[:2000].encode("utf-8")), tags, mid))
            else:
                self._db.execute("UPDATE memories SET text = ?, tags = ? WHERE id = ?", (text[:2000], tags, mid))
            self._db.execute("INSERT INTO memories_fts(rowid, text, tags) VALUES (?, ?, ?)",
                             (mid, "(private)" if private else text[:2000], tags))
            self._db.commit()
        return True

    def delete(self, mid: int) -> bool:
        with self._lock:
            cur = self._db.execute("DELETE FROM memories WHERE id = ?", (mid,))
            self._db.commit()
            return cur.rowcount > 0
