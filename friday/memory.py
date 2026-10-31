"""Friday's memory: local SQLite with FTS5 full-text search (no embedding model, to save RAM).

data/memory.db
  memories(id, text, tags, created 'YYYY-MM-DD HH:MM', source)   + FTS5 index memories_fts(text, tags)
Secrets are refused: values that look like passwords, OTPs or API keys never go into memory.
"""
from __future__ import annotations

import re
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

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
    return bool(SECRET_RX.search(text))


def fts_query(text: str) -> str:
    words = [w for w in re.findall(r"\w+", text.lower()) if len(w) >= 3 and w not in STOP]
    return " OR ".join(f'"{w}"' for w in dict.fromkeys(words))[:500]


class Memory:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)
        self._db.commit()

    def add(self, text: str, tags: str = "", source: str = "") -> int:
        text = text.strip()
        if not text:
            raise ValueError("nothing to remember")
        if looks_secret(text):
            raise ValueError("that looks like a password or key; secrets go in the vault, never in memory")
        with self._lock:
            cur = self._db.execute("INSERT INTO memories(text, tags, created, source) VALUES (?,?,?,?)",
                                   (text[:2000], tags.strip()[:200], datetime.now().strftime("%Y-%m-%d %H:%M"), source))
            self._db.commit()
            return int(cur.lastrowid)

    def search(self, query: str, limit: int = 10) -> list[dict]:
        q = fts_query(query)
        if not q:
            return []
        with self._lock:
            rows = self._db.execute(
                "SELECT m.id, m.text, m.tags, m.created FROM memories_fts f JOIN memories m ON m.id = f.rowid "
                "WHERE memories_fts MATCH ? ORDER BY bm25(memories_fts) LIMIT ?", (q, limit)).fetchall()
        return [dict(r) for r in rows]

    def relevant(self, text: str, limit: int = 5) -> list[str]:
        return [f"{r['text']} ({r['created'][:10]})" for r in self.search(text, limit)]

    def list(self, query: str = "", limit: int = 200) -> list[dict]:
        if query.strip():
            return self.search(query, limit)
        with self._lock:
            rows = self._db.execute("SELECT id, text, tags, created FROM memories ORDER BY id DESC LIMIT ?",
                                    (limit,)).fetchall()
        return [dict(r) for r in rows]

    def get(self, mid: int) -> dict | None:
        with self._lock:
            r = self._db.execute("SELECT id, text, tags, created FROM memories WHERE id = ?", (mid,)).fetchone()
        return dict(r) if r else None

    def update(self, mid: int, text: str, tags: str | None = None) -> bool:
        """The user editing a memory in the panel. Secrets are refused here too."""
        text = text.strip()
        if not text:
            raise ValueError("a memory can't be empty")
        if looks_secret(text):
            raise ValueError("that looks like a password or key; secrets go in the vault, never in memory")
        old = self.get(mid)
        if not old:
            return False
        tags = old["tags"] if tags is None else tags.strip()[:200]
        with self._lock:
            self._db.execute("INSERT INTO memories_fts(memories_fts, rowid, text, tags) VALUES ('delete', ?, ?, ?)",
                             (mid, old["text"], old["tags"]))
            self._db.execute("UPDATE memories SET text = ?, tags = ? WHERE id = ?", (text[:2000], tags, mid))
            self._db.execute("INSERT INTO memories_fts(rowid, text, tags) VALUES (?, ?, ?)", (mid, text[:2000], tags))
            self._db.commit()
        return True

    def delete(self, mid: int) -> bool:
        with self._lock:
            cur = self._db.execute("DELETE FROM memories WHERE id = ?", (mid,))
            self._db.commit()
            return cur.rowcount > 0
