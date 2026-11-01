"""Versioned database migrations (Phase 35), so an upgrade never loses data.

Each SQLite file in data/ has a list of migrations; the file's PRAGMA user_version says how many have run. Before
running any, the file is copied to data/backups/<name>-v<old>.db (the last 3 kept), each migration runs in its own
transaction, and the version is bumped only when it succeeds. The schemas the modules create with CREATE ... IF NOT
EXISTS are version 1; later changes are appended here, never edited in place.
"""
from __future__ import annotations

import shutil
import sqlite3
import time
from pathlib import Path
from typing import Callable


def _memory_v2(db: sqlite3.Connection) -> None:
    """Private memories (Phase 25) added two columns; databases from before that get them here."""
    cols = {r[1] for r in db.execute("PRAGMA table_info(memories)")}
    if "private" not in cols:
        db.execute("ALTER TABLE memories ADD COLUMN private INTEGER NOT NULL DEFAULT 0")
    if "enc" not in cols:
        db.execute("ALTER TABLE memories ADD COLUMN enc BLOB")


def _memory_v3(db: sqlite3.Connection) -> None:
    db.execute("CREATE INDEX IF NOT EXISTS memories_created ON memories(created)")


def _amizone_v2(db: sqlite3.Connection) -> None:
    db.execute("CREATE INDEX IF NOT EXISTS att_hist_code ON attendance_history(code, t)")


def _features_v2(db: sqlite3.Connection) -> None:
    db.execute("CREATE INDEX IF NOT EXISTS reminders_due ON reminders(due)")


MIGRATIONS: dict[str, list[Callable[[sqlite3.Connection], None]]] = {
    "memory.db": [lambda db: None, _memory_v2, _memory_v3],
    "amizone.db": [lambda db: None, _amizone_v2],
    "features.db": [lambda db: None, _features_v2],
}


def version(db: sqlite3.Connection) -> int:
    return int(db.execute("PRAGMA user_version").fetchone()[0])


def _backup(path: Path, v: int) -> Path:
    folder = path.parent / "backups"
    folder.mkdir(exist_ok=True)
    dest = folder / f"{path.stem}-v{v}-{time.strftime('%Y%m%d%H%M%S')}.db"
    shutil.copy2(path, dest)
    for old in sorted(folder.glob(f"{path.stem}-v*.db"))[:-3]:
        old.unlink(missing_ok=True)
    return dest


def run(path: Path, migrations: list | None = None) -> tuple[int, int]:
    """Brings one database up to date; returns (version before, version after)."""
    path = Path(path)
    steps = migrations if migrations is not None else MIGRATIONS.get(path.name, [])
    if not path.exists() or not steps:
        return 0, 0
    # isolation_level=None + explicit BEGIN/COMMIT: Python's implicit transactions don't cover CREATE/ALTER, so a
    # failing migration could leave half a change behind (a test caught it). Now each one is all or nothing.
    db = sqlite3.connect(path, isolation_level=None)
    try:
        before = version(db)
        if before >= len(steps):
            return before, before
        _backup(path, before)
        for n in range(before, len(steps)):
            db.execute("BEGIN")
            try:
                steps[n](db)
                db.execute(f"PRAGMA user_version = {n + 1}")
                db.execute("COMMIT")
            except sqlite3.OperationalError as e:
                db.execute("ROLLBACK")
                if "no such table" in str(e):              # a module creates the table later: count it as done
                    db.execute(f"PRAGMA user_version = {n + 1}")
                    continue
                raise
        return before, version(db)
    finally:
        db.close()


def run_all(data_dir: Path) -> dict[str, tuple[int, int]]:
    return {name: run(Path(data_dir) / name) for name in MIGRATIONS}
