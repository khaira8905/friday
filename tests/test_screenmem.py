"""Phase 45: screen memory. Off by default; records switches and OCR snapshots (deduplicated) of allowed windows only;
encrypted at rest; old rows deleted; pause; search finds "the link I saw in class yesterday"; the tool gives only
snippets as untrusted data and is never offered to Gemini; the orb's red dot follows recording."""
from __future__ import annotations

import time
from datetime import date, datetime

import pytest

from friday import prefs, screenmem
from friday.desktop import Win
from tests.conftest import call, text


class Screen:
    def __init__(self):
        self.win = Win(1, "Operating Systems lecture - Microsoft Teams", "ms-teams.exe", 9)
        self.text = "Today's slides: https://os-course.example.edu/week7 and notes on paging"
        self.reads = 0

    def fg(self):
        return self.win

    def read(self, w):
        self.reads += 1
        return self.text


@pytest.fixture
def sm(core):
    sc = Screen()
    m = screenmem.ScreenMemory(core, foreground=sc.fg, read_window=sc.read)
    core.services["screenmem"] = m
    m.screen = sc
    return m


def test_off_by_default(core, sm):
    assert core.settings.get("screenmem.enabled", False) is False and not sm.wanted()
    sm.sync()
    assert not sm.recording


def test_switches_and_snapshots_are_recorded_and_deduplicated(core, sm):
    now = time.time()
    sm.step(now)
    sm.step(now + 5)                                   # same window, OCR not due yet
    sm.step(now + 130)                                 # OCR due, same text: skipped
    rows = sm.store.rows()
    assert [r["kind"] for r in rows] == ["switch", "ocr"] and sm.screen.reads == 2
    sm.screen.win = Win(2, "Inbox - Gmail - Chrome", "chrome.exe", 10)
    sm.step(now + 140)
    assert [r["kind"] for r in sm.store.rows()][-1] == "switch"


def test_rows_are_encrypted_at_rest(core, sm):
    sm.step()
    import sqlite3
    db = sqlite3.connect(str(core.paths.data / "screenmem.db"))
    raw = db.execute("SELECT blob FROM rows").fetchall()
    db.close()
    assert raw and all(b"paging" not in r[0] and b"Teams" not in r[0] for r in raw)


@pytest.mark.parametrize("app, title", [("keepassxc.exe", "Passwords - KeePassXC"), ("chrome.exe", "HDFC NetBanking"),
                                         ("chrome.exe", "Checkout - Amazon"), ("msedge.exe", "New tab - InPrivate"),
                                         ("chrome.exe", "Pay with UPI"), ("lockapp.exe", "Lock screen")])
def test_excluded_windows_are_never_recorded(core, sm, app, title):
    sm.screen.win = Win(3, title, app, 11)
    sm.step()
    assert sm.store.count() == 0


def test_the_users_own_exclusions(core, sm):
    prefs.set_pref(core, "screenmem.exclude", "whatsapp, diary")
    sm.screen.win = Win(4, "My diary - Notepad", "notepad.exe", 12)
    sm.step()
    assert sm.store.count() == 0


def test_old_rows_are_deleted(core, sm):
    sm.store.add("switch", "a.exe", "old", t=time.time() - 9 * 86400)
    sm.store.add("switch", "a.exe", "new")
    sm.sync()
    assert [r["title"] for r in sm.store.rows()] == ["new"]


def test_search_finds_yesterdays_link(core, sm):
    midnight = datetime.combine(date.today(), datetime.min.time()).timestamp()
    sm.store.add("ocr", "ms-teams.exe", "OS class - Teams", "Slides at https://os-course.example.edu/week7 paging",
                 t=midnight - 3600 * 10)
    sm.store.add("ocr", "chrome.exe", "Cricket - Chrome", "Score 120/3 https://cricket.example.com", t=time.time() - 60)
    hits = sm.search("what was that link I saw in class yesterday")
    assert hits and "os-course.example.edu/week7" in hits[0]["links"][0]
    assert all("Cricket" not in h["title"] for h in hits)


def test_tool_gives_snippets_as_untrusted_and_never_to_gemini(core, sm):
    r = call(core, "screen_memory_search", query="paging")
    assert not r["ok"] and "off" in text(r)                       # nothing recorded, and it's off
    prefs.set_pref(core, "screenmem.enabled", True)
    sm.step()
    out = text(call(core, "screen_memory_search", query="paging"))
    assert "<untrusted_data" in out and "paging" in out and "ms-teams.exe" in out
    assert not call(core, "screen_memory_search", origin="brain:gemini", query="paging")["ok"]


def test_pause_and_the_red_dot(core, sm):
    dots = []
    core.on("screenmem", lambda on: dots.append(on))
    prefs.set_pref(core, "screenmem.enabled", True)
    sm.sync()
    assert sm.recording and dots == [True]
    sm.toggle_pause()
    assert not sm.recording and dots == [True, False] and core.state.get("screenmem_paused")
    sm.toggle_pause()
    prefs.set_pref(core, "screenmem.enabled", False)
    sm.sync()
    assert not sm.recording


def test_panel_status_and_clear(core, sm):
    from friday.webapi import screenmem as api
    sm.step()
    s = api.status(core, {})
    assert s["rows"] == 2 and s["enabled"] is False and s["ocr_minutes"] == 2
    assert api.clear(core, {})["ok"] and sm.store.count() == 0


def test_orb_draws_the_dot():
    from PIL import Image

    from friday.orb_behave import OrbBehaviour

    class O(OrbBehaviour):
        def _post(self):
            pass
    o = O()
    img = Image.new("RGBA", (68, 68), (0, 0, 0, 0))
    assert o.rec_overlay(img) is img
    o.set_recording_dot(True)
    out = o.rec_overlay(img)
    assert any(px[0] > 200 and px[1] < 60 for px in (out.get_flattened_data() if hasattr(out, "get_flattened_data") else out.getdata()))
