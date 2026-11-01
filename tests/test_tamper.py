"""Round 7 resume: the panel reports scripts in its page that aren't Friday's (a program rewriting local pages)."""
from __future__ import annotations

import time

import pytest

from friday import server
from friday.webapi import tamper
from tests.conftest import open_panel


def _notes(core, kind="security"):
    return [n for n in (core.state.get("notifications") or []) if n.get("kind") == kind]


@pytest.fixture(autouse=True)
def _reset():
    tamper._last["t"] = 0.0
    yield
    tamper._last["t"] = 0.0


def test_report_is_sanitised_and_rate_limited(core):
    out = tamper.tamper(core, {"count": "3", "hosts": ["Inline", "filtering.example.com", "<b>x</b>", "a b"]})
    assert out == {"ok": True, "reported": True}
    notes = _notes(core)
    assert len(notes) == 1
    assert "inline, filtering.example.com" in notes[0]["text"] and "<b>" not in notes[0]["text"]
    assert "3 script(s)" in notes[0]["text"]
    assert tamper.tamper(core, {"count": 1})["reported"] is False          # once per 10 minutes
    assert len(_notes(core)) == 1


def test_bad_bodies_do_not_crash(core):
    assert tamper.tamper(core, {"count": "lots", "hosts": "not-a-list"})["ok"]
    assert "1 script(s)" in _notes(core)[0]["text"]


def _open(core, inject=""):
    from playwright.sync_api import sync_playwright
    httpd = server.start(core)
    pw = sync_playwright().start()
    try:
        br = pw.chromium.launch(channel="chrome", headless=True)
        pg = br.new_page()
        open_panel(pg, core, inject=inject)
        pg.wait_for_selector("#tabs button")
        end = time.time() + 3
        while not _notes(core) and time.time() < end:
            pg.wait_for_timeout(100)
        br.close()
    finally:
        pw.stop()
        httpd.shutdown()


def test_clean_panel_reports_nothing(core):
    _open(core)
    assert _notes(core) == []


def test_injected_script_is_reported(core):
    _open(core, inject="<script>window.__injected = 1;</script>")
    notes = _notes(core)
    assert len(notes) == 1 and "inline" in notes[0]["text"]
