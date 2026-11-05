"""SQLite integrity checks on startup (Phase 35), with automatic repair or restore.

For every *.db in data/: PRAGMA quick_check. If it isn't "ok":
  1. try a repair: REINDEX, then copy what can be read into a fresh file (VACUUM INTO) and check that;
  2. otherwise restore the file from the newest backup zip (FridayData\\backups) that has it;
  3. otherwise move the broken file aside (<name>.corrupt-<time>) so Friday starts with a fresh one.
The broken original is always kept next to it, and the user is told what happened.
"""
from __future__ import annotations

import sqlite3
import time
import zipfile
from pathlib import Path


def quick_check(path: Path) -> str:
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            return str(db.execute("PRAGMA quick_check").fetchone()[0])
        finally:
            db.close()
    except sqlite3.DatabaseError as e:
        return f"unreadable: {e}"


def _repair(path: Path) -> bool:
    fresh = path.with_suffix(".repaired")
    fresh.unlink(missing_ok=True)
    try:
        db = sqlite3.connect(path)
        try:
            db.execute("REINDEX")
            db.commit()
            if quick_check(path) == "ok":
                return True
            db.execute("VACUUM INTO ?", (str(fresh),))
        finally:
            db.close()
    except sqlite3.DatabaseError:
        fresh.unlink(missing_ok=True)
        return False
    if fresh.exists() and quick_check(fresh) == "ok":
        path.replace(path.with_name(f"{path.name}.corrupt-{time.strftime('%Y%m%d%H%M%S')}"))
        fresh.replace(path)
        return True
    fresh.unlink(missing_ok=True)
    return False


def _restore(path: Path, backups: Path) -> str:
    for z in sorted(Path(backups).glob("friday-*.zip"), reverse=True):
        try:
            with zipfile.ZipFile(z) as zf:
                member = f"data/{path.name}"
                if member not in zf.namelist():
                    continue
                aside = path.with_name(f"{path.name}.corrupt-{time.strftime('%Y%m%d%H%M%S')}")
                if path.exists():
                    path.replace(aside)
                path.write_bytes(zf.read(member))
            if quick_check(path) == "ok":
                return z.name
        except (zipfile.BadZipFile, OSError):
            continue
    return ""


def check_all(data_dir: Path, backups: Path) -> list[str]:
    """Checks every database; returns plain-language notes about anything that was fixed."""
    notes = []
    for p in sorted(Path(data_dir).glob("*.db")):
        result = quick_check(p)
        if result == "ok":
            continue
        if _repair(p):
            notes.append(f"{p.name} was damaged ({result[:80]}); repaired it (the old copy is kept next to it).")
            continue
        src = _restore(p, backups)
        if src:
            notes.append(f"{p.name} was damaged; restored it from the backup {src}.")
            continue
        p.replace(p.with_name(f"{p.name}.corrupt-{time.strftime('%Y%m%d%H%M%S')}"))
        notes.append(f"{p.name} was damaged and no backup had it; started a fresh one (the old file is kept).")
    return notes
