"""Phase 32: panel window controls (maximise to the work area, restore, full screen, edges, per-monitor geometry)."""
from __future__ import annotations

import json

import pytest

from friday import panel_window as pw
from friday import prefs

WORK, MON, MID = (0, 0, 1920, 1040), (0, 0, 1920, 1080), "0,0,1920,1080"


@pytest.fixture
def ctl(monkeypatch):
    state = {"rect": (1000, 300, 1760, 980)}
    monkeypatch.setattr(pw, "monitor", lambda h: (WORK, MON, MID))
    monkeypatch.setattr(pw, "rect", lambda h: state["rect"])
    monkeypatch.setattr(pw, "place", lambda h, r: state.update(rect=tuple(r)))
    c = pw.WindowCtl(lambda: 1234, 5555, "tok", {})
    c._state = state
    return c


def test_maximise_fills_the_work_area_and_restore_goes_back(ctl):
    assert ctl.maximize() == {"maxed": True, "full": False} and ctl._state["rect"] == WORK   # taskbar stays
    ctl.maximize()                                                    # twice: still remembers the real size
    assert ctl.restore() == {"maxed": False, "full": False} and ctl._state["rect"] == (1000, 300, 1760, 980)
    assert ctl.toggle()["maxed"] and ctl.toggle()["maxed"] is False


def test_full_screen_uses_the_whole_monitor_then_restores(ctl):
    assert ctl.fullscreen()["full"] and ctl._state["rect"] == MON
    assert ctl.fullscreen()["full"] is False and ctl._state["rect"] == (1000, 300, 1760, 980)


def test_edges_resize_only_a_normal_window(ctl, monkeypatch):
    sent = []
    monkeypatch.setattr(pw.user32, "ReleaseCapture", lambda: None)
    monkeypatch.setattr(pw.user32, "SendMessageW", lambda h, m, w, l: sent.append((m, w)))
    ctl.start_resize("br")
    ctl.start_resize("nonsense")
    ctl.maximize()
    ctl.start_resize("l")
    assert sent == [(pw.WM_NCLBUTTONDOWN, pw.HIT["br"])]


def test_geometry_is_remembered_per_monitor_and_clamped(ctl, monkeypatch):
    posted = []

    class R:
        def close(self):
            pass
    monkeypatch.setattr(pw.urllib.request, "urlopen", lambda req, timeout=3: posted.append(json.loads(req.data)) or R())
    ctl.remember()
    assert posted[-1] == {"key": "panel.geometry", "value": {MID: [1000, 300, 1760, 980]}}
    ctl.maximize()
    ctl.remember()                                                    # a maximised window isn't remembered as normal
    assert len(posted) == 1
    ctl.geometry[MID] = [3000, -50, 5000, 2000]                       # from a bigger monitor: kept on screen
    x1, y1, x2, y2 = ctl.saved_for_current()
    assert WORK[0] <= x1 and x2 <= WORK[2] and WORK[1] <= y1 and y2 <= WORK[3]


def test_geometry_and_compact_prefs_validate(core):
    prefs.set_pref(core, "panel.geometry", {MID: [1, 2, 3, 4], "bogus": [1, 2, 3, 4]})
    assert core.settings.get("panel.geometry") == {MID: [1, 2, 3, 4]}
    prefs.set_pref(core, "ui.compact", True)
    with pytest.raises(ValueError):
        prefs.set_pref(core, "panel.geometry", ["not", "a", "dict"])


def test_maximised_layout_has_the_live_side_panel(core):
    from playwright.sync_api import sync_playwright
    from friday import server
    httpd = server.start(core)
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(channel="chrome", headless=True)
            pg = b.new_page(viewport={"width": 1600, "height": 900})
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(f"http://127.0.0.1:{core.port}/ui?t={core.ui_token}&mode=panel")
            pg.wait_for_selector("#tabs button")
            assert pg.locator("#side").is_hidden() and pg.locator("#max-btn").is_visible()
            pg.evaluate("setWindowState({maxed: true, full: false})")
            pg.wait_for_timeout(300)
            assert pg.locator("#side").is_visible() and pg.locator("#restore-btn").is_visible()
            assert "approvals" in pg.locator("#side").inner_text().lower()
            pg.evaluate("setWindowState({maxed: false, full: true})")
            assert pg.locator("#top").is_hidden()
            pg.evaluate("setWindowState({maxed: false, full: false})")
            assert pg.locator("#side").is_hidden() and pg.locator(".edge").count() == 8
            assert not errors, errors
            b.close()
    finally:
        httpd.shutdown()
