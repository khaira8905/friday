"""Phase 35: migrations, SQLite integrity repair/restore, graceful shutdown, memory budget, undo, search, widgets."""
from __future__ import annotations

import sqlite3
import threading
import time
import zipfile

import pytest

from tests.conftest import open_panel
from friday import dbcheck, membudget, migrate, prefs
from friday.core import Task


def test_migrations_are_versioned_backed_up_and_idempotent(tmp_path):
    p = tmp_path / "memory.db"
    db = sqlite3.connect(p)
    db.execute("CREATE TABLE memories(id INTEGER PRIMARY KEY, text TEXT, tags TEXT, created TEXT, source TEXT)")
    db.execute("INSERT INTO memories(text, tags, created, source) VALUES ('keep me', '', '2026-01-01 10:00', '')")
    db.commit(); db.close()
    assert migrate.run(p) == (0, 3)
    db = sqlite3.connect(p)
    cols = {r[1] for r in db.execute("PRAGMA table_info(memories)")}
    assert {"private", "enc"} <= cols and db.execute("SELECT text FROM memories").fetchone()[0] == "keep me"
    db.close()
    assert list((tmp_path / "backups").glob("memory-v0-*.db"))       # copied before migrating
    assert migrate.run(p) == (3, 3)                                    # nothing to do the second time


def test_a_failing_migration_rolls_back_and_keeps_the_version(tmp_path):
    p = tmp_path / "x.db"
    sqlite3.connect(p).close()

    def bad(db):
        db.execute("CREATE TABLE t(a)")
        raise sqlite3.OperationalError("disk I/O error")
    with pytest.raises(sqlite3.OperationalError):
        migrate.run(p, [lambda db: None, bad])
    db = sqlite3.connect(p)
    assert migrate.version(db) == 1 and not db.execute("SELECT name FROM sqlite_master WHERE name='t'").fetchone()


def _corrupt(p):
    data = bytearray(p.read_bytes())
    for i in range(100, len(data), 97):
        data[i] = 0xFF
    p.write_bytes(bytes(data))


def test_damaged_database_is_restored_from_the_last_backup(tmp_path):
    data, backups = tmp_path / "data", tmp_path / "backups"
    data.mkdir(); backups.mkdir()
    p = data / "features.db"
    db = sqlite3.connect(p)
    db.execute("CREATE TABLE notes(id INTEGER PRIMARY KEY, text TEXT)")
    db.executemany("INSERT INTO notes(text) VALUES (?)", [("note %d" % i,) for i in range(400)])
    db.commit(); db.close()
    with zipfile.ZipFile(backups / "friday-20261101-090000.zip", "w") as z:
        z.write(p, "data/features.db")
    _corrupt(p)
    assert dbcheck.quick_check(p) != "ok"
    notes = dbcheck.check_all(data, backups)
    assert notes and dbcheck.quick_check(p) == "ok"
    assert sqlite3.connect(p).execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 400 or "repaired" in notes[0]
    assert list(data.glob("features.db.corrupt-*")) or "repaired" in notes[0]


def test_unrepairable_database_without_backup_is_moved_aside(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "amizone.db").write_bytes(b"not a database at all" * 50)
    notes = dbcheck.check_all(data, tmp_path / "none")
    assert "fresh one" in notes[0] and not (data / "amizone.db").exists() and list(data.glob("amizone.db.corrupt-*"))
    assert dbcheck.check_all(data, tmp_path / "none") == []


def test_graceful_shutdown_waits_for_the_running_task(core):
    core.current = Task(text="long job")
    threading.Timer(0.3, lambda: setattr(core, "current", None)).start()
    assert core.shutdown(timeout=3) == "finished" and core.state.get("clean_exit") is True
    said = []
    core.on("message", lambda msg, voice: said.append(msg["text"]))
    n = core._queue.qsize()
    core.submit("new work", "desktop")
    assert core._queue.qsize() == n and "shutting down" in said[-1]
    core.shutting_down = False
    core.current = Task(text="stuck")
    assert core.shutdown(timeout=0.2) == "saved"
    core.current = None


def test_memory_budget_trims_caches_until_under(core):
    readings = iter([500, 450, 280, 280])
    trimmed = membudget.check(core, measure=lambda: next(readings))
    assert trimmed == ["orb frame cache", "orb highlight sprites"]     # stops as soon as it's under budget
    assert membudget.check(core, measure=lambda: 100) == []
    assert membudget.used_mb() > 10                                   # this test process counts as Friday


def test_undo_settings_and_theme_edits(core):
    from friday.webapi.mode import undo_pref
    prefs.set_pref(core, "ui.theme", "cream")
    prefs.set_pref(core, "ui.theme", "plum")
    prefs.set_pref(core, "design.settings", {"radius": 10})
    prefs.set_pref(core, "orb.position", [1, 2])                      # moving the orb isn't an "edit"
    assert undo_pref(core, {})["key"] == "design.settings" and core.settings.get("design.settings") is None
    assert undo_pref(core, {})["key"] == "ui.theme" and core.settings.get("ui.theme") == "cream"
    undo_pref(core, {})
    assert core.settings.get("ui.theme", "unset") == "unset"
    assert undo_pref(core, {})["ok"] is False


def test_global_search_covers_every_source(core, sandbox):
    from friday.features.store import store
    from friday.search import _index, search
    core.say("the budget meeting is at 5", "desktop", role="user")
    store(core).add_note("budget spreadsheet link")
    core.services["memory"].add("Budget for the trip is 20000")
    (sandbox.documents / "Budget 2026.xlsx").write_text("x", encoding="utf-8")
    (sandbox.documents / "passwords.txt").write_text("secret", encoding="utf-8")
    _index["t"] = 0
    r = search(core, "budget")
    assert r["chat"] and r["notes"] and r["memories"] and any(p.endswith("Budget 2026.xlsx") for p in r["files"])
    assert not any("passwords" in p for p in search(core, "passwords")["files"])     # deny patterns respected
    assert search(core, "theme")["settings"][0]["tab"] == "design" and search(core, "x")["files"] == []


def test_widget_layout_validates(core):
    prefs.set_pref(core, "home.widgets", [{"id": "clock", "w": 9, "h": 0}, {"id": "clock"}, {"id": "nope"},
                                          {"id": "deadlines", "w": 2, "h": 2}])
    assert core.settings.get("home.widgets") == [{"id": "clock", "w": 3, "h": 1}, {"id": "deadlines", "w": 2, "h": 2}]
    with pytest.raises(ValueError):
        prefs.set_pref(core, "home.widgets", "clock")


def test_home_shows_one_priority_then_quiet_sections(core):
    # Phase 47 replaced the Phase 35 widget grid (DESIGN.md bans identical card grids): Home has one priority hero,
    # then plain sections. The saved widget layout pref still validates so older state.json files load.
    from playwright.sync_api import sync_playwright
    from friday import server
    httpd = server.start(core)
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(channel="chrome", headless=True)
            pg = b.new_page(viewport={"width": 1100, "height": 900})
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            open_panel(pg, core)
            pg.wait_for_selector("#tabs button")
            pg.locator("#tabs button", has_text="Home").click()
            pg.wait_for_selector("#home-hero h2")
            assert pg.locator("#home-hero h2").count() == 1 and pg.locator("#widgets").count() == 0
            assert pg.locator("#v-home section.block").count() >= 5
            assert not errors, errors
            b.close()
    finally:
        httpd.shutdown()
    assert prefs.ALLOWED["home.widgets"]([{"id": "clock", "w": 9}]) == [{"id": "clock", "w": 3, "h": 1}]
