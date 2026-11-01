"""Phase 24: reminders/timers/alarms, notes, clipboard history, focus mode, OCR, media, briefing, system monitor."""
from __future__ import annotations

import time
from datetime import datetime

import pytest

from friday.features import desk, store
from tests.conftest import call, text


@pytest.mark.parametrize("said,expect", [
    ("in 10 minutes", lambda now: (now.timestamp() + 600)),
    ("at 6:30 pm", lambda now: now.replace(hour=18, minute=30, second=0, microsecond=0).timestamp()),
    ("tomorrow at 7am", lambda now: now.replace(hour=7, minute=0, second=0, microsecond=0).timestamp() + 86400),
])
def test_parse_when(said, expect):
    now = datetime(2026, 11, 1, 10, 0)
    assert abs(store.parse_when(said, now) - expect(now)) < 1


def test_at_six_in_the_afternoon_means_evening():
    assert datetime.fromtimestamp(store.parse_when("at 6", datetime(2026, 11, 1, 15, 0))).hour == 18


def test_reminder_flow_announces_once(core):
    notes = []
    core.on("notify", lambda title, text: notes.append(text))
    r = call(core, "reminder_add", text="call mom", when="in 1 minutes")
    assert r["ok"] and "call mom" in text(r)
    assert "call mom" in text(call(core, "reminder_list"))
    s = store.store(core)
    rid = s.reminders()[0]["id"]
    assert s.due(time.time()) == []                                   # not yet
    s._db.execute("UPDATE reminders SET due = ? WHERE id = ?", (time.time() - 1, rid)); s._db.commit()
    assert [x["text"] for x in store.announce_due(core)] == ["call mom"] and "Reminder: call mom" in notes[-1]
    assert store.announce_due(core) == []                             # only once
    assert "Nothing scheduled" in text(call(core, "reminder_list"))


def test_cancel_and_bad_times(core):
    call(core, "reminder_add", text="x", when="at 9pm", kind="alarm")
    rid = store.store(core).reminders()[0]["id"]
    assert "Cancelled" in text(call(core, "reminder_cancel", id=rid))
    assert not call(core, "reminder_add", text="x", when="sometime")["ok"]


def test_notes_and_gemini_privacy(core):
    assert call(core, "note_add", text="IEEE deadline 15 Nov")["ok"]
    assert "IEEE deadline" in text(call(core, "note_search", query="IEEE"))
    assert not call(core, "note_search", origin="brain:gemini", query="x")["ok"]


def test_clipboard_skips_secrets_and_is_encrypted_at_rest(core):
    clip = desk.Clipboard(core)
    assert clip.add("meeting notes for Monday")
    assert not clip.add("AIzaSyA1234567890abcdefghijklmnopqrstuvw")      # key-shaped: never recorded
    assert not clip.add("password: hunter2")
    raw = (core.paths.data / "clipboard.bin").read_bytes()
    assert raw.startswith(b"FDP1") and b"meeting" not in raw                # DPAPI-encrypted file
    core.services["clipboard"] = clip
    assert "meeting notes" in text(call(core, "clipboard_search", query="meeting"))
    call(core, "clipboard_clear")
    assert clip.items == []


def test_focus_mode_blocks_listed_sites_and_mutes_notifications(core, monkeypatch):
    from friday import prefs
    from friday.tools import extras
    prefs.set_pref(core, "focus.enabled", True)
    prefs.set_pref(core, "focus.hours", "00:00-23:59")
    prefs.set_pref(core, "focus.sites", "youtube.com, instagram.com")
    import webbrowser
    monkeypatch.setattr(webbrowser, "open", lambda url: None)
    for origin in ("user", "brain:claude"):
        r = call(core, "open_url", origin=origin, url="https://www.youtube.com/watch?v=x")
        assert not r["ok"] and "focus mode" in text(r)
    shown = []
    core.on("notify", lambda title, text: shown.append(text))
    core.notify("Friday", "Your timer is done")
    core.notify("Friday", "Friday needs your approval")
    assert shown == ["Friday needs your approval"]
    assert extras.focus_active(core, datetime(2026, 11, 1, 12, 0))
    prefs.set_pref(core, "focus.hours", "09:00-10:00")
    assert not extras.focus_active(core, datetime(2026, 11, 1, 12, 0))


def test_media_keys(core, monkeypatch):
    from friday import winshell
    pressed = []
    monkeypatch.setattr(winshell, "press_key", lambda vk, times=1: pressed.append(vk))
    assert call(core, "media_control", action="next")["ok"] and pressed == [0xB0]
    assert not call(core, "media_control", action="explode")["ok"]


def test_screen_ocr_only_friday_screenshots(core, monkeypatch):
    monkeypatch.setattr(desk, "ocr", lambda path: "Error 0x80070005 Access denied")
    name = "screen-20261101-101500.png"
    (core.paths.screens / name).write_bytes(b"png")
    out = text(call(core, "screen_ocr", name=name))
    assert "Access denied" in out and "<untrusted_data" in out
    assert not call(core, "screen_ocr", name="..\\config\\policy.yaml")["ok"]


def test_briefing_offline_has_no_network_and_lists_approvals(core, monkeypatch):
    core.state.set("mode", "offline")
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: pytest.fail("no network in Offline mode"))
    out = text(call(core, "briefing"))
    assert out.startswith("Good morning") and "Amizone" in out


def test_system_monitor_warns_once_naming_heavy_apps(core, monkeypatch):
    from collections import namedtuple
    import psutil
    VM = namedtuple("VM", "available total percent")
    monkeypatch.setattr(psutil, "virtual_memory", lambda: VM(1 * 2 ** 30, 16 * 2 ** 30, 94.0))
    monkeypatch.setattr(psutil, "sensors_battery", lambda: None)
    monkeypatch.setattr(desk, "heavy_processes", lambda n=3: [{"name": "chrome.exe", "mb": 3000}])
    state: dict = {}
    first = desk.system_warnings(core, state)
    assert first and "chrome.exe 2.9 GB" in first[0]                 # round 7 format: GB above 1 GB
    assert desk.system_warnings(core, state) == []                   # once per episode


def test_home_and_quick_endpoints(core):
    from friday.webapi import GET, load_all
    load_all()
    h = GET["/api/home"](core, {})
    assert {"now", "date", "battery", "ram", "cpu", "network", "pending", "schedules", "actions", "heavy"} <= set(h)
    assert set(GET["/api/quick"](core, {"q": "no"})) == {"notes", "clipboard", "apps"}


@pytest.mark.live
def test_live_windows_ocr(tmp_path):
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (520, 90), "white")
    ImageDraw.Draw(img).text((10, 20), "FRIDAY OCR TEST 42", fill="black", font=ImageFont.load_default(size=40))
    p = tmp_path / "ocr.png"
    img.save(p)
    assert "OCR" in desk.ocr(str(p)).upper()
