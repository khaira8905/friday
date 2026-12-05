"""Phase 51: the clap detector (synthetic audio), the wake/clap listener's rules (off by default, not in Eco, paused
while recording), the clap workspace (through the gate, paused in Focus), the morning/evening brief, the study planner
(classes never double-booked, drag to move, reminders) and demo mode (a dry run never sends anything)."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np

from friday import briefs, demo, listen, planner, profiles, workspace
from friday.amizone.sync import get as get_sync
from friday.core import Task

RATE = 16000


def audio(claps: list[float], seconds: float = 3.0, speech: bool = False) -> np.ndarray:
    rng = np.random.default_rng(1)
    x = rng.normal(0, 0.004, int(RATE * seconds))
    for t in claps:                                               # a clap: a few ms of loud, fast-decaying noise
        i = int(t * RATE)
        n = 400
        x[i:i + n] += rng.normal(0, 0.5, n) * np.exp(-np.arange(n) / 60)
    if speech:                                                    # voiced sound: loud but smooth, low crest factor
        tt = np.arange(len(x)) / RATE
        x += 0.25 * np.sin(2 * np.pi * 180 * tt) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * tt))
    return (np.clip(x, -1, 1) * 32767).astype(np.int16)


def run(det: listen.ClapDetector, x: np.ndarray, t0: float = 100.0) -> int:
    fired = 0
    for i in range(0, len(x) - listen.CHUNK + 1, listen.CHUNK):
        fired += det.feed(x[i:i + listen.CHUNK], t0 + i / RATE)
    return fired


def test_double_clap_fires_once_and_respects_the_cooldown():
    det = listen.ClapDetector()
    assert run(det, audio([0.5, 0.95])) == 1
    assert run(det, audio([0.5, 0.95]), t0=103.5) == 0                     # within the 10 s cooldown
    assert run(listen.ClapDetector(), audio([0.5])) == 0                     # one clap
    assert run(listen.ClapDetector(), audio([0.5, 0.95, 1.4])) == 0          # three claps
    assert run(listen.ClapDetector(), audio([0.5, 2.0])) == 0                # too far apart
    assert run(listen.ClapDetector(), audio([], speech=True)) == 0           # talking


def test_listener_is_off_by_default_not_in_eco_and_paused_while_recording(core, monkeypatch):
    lst = listen.Listener(core, on_wake=lambda: None, on_clap=lambda: None)
    assert lst.wants() == (False, False)
    from friday import prefs
    prefs.set_pref(core, "wake.enabled", True)
    prefs.set_pref(core, "clap.enabled", True)
    monkeypatch.setattr(profiles, "on_battery", lambda: False)
    assert lst.wants() == (True, True)
    monkeypatch.setattr(profiles, "on_battery", lambda: True)               # Eco on battery: both off
    assert lst.wants() == (False, False)

    class V:
        recording = True
    core.services["voice"] = V()
    monkeypatch.setattr(listen, "mic_in_use_by_others", lambda: False)
    assert lst.blocked()


def test_mic_use_check_reads_windows_record_without_error():
    assert isinstance(listen.mic_in_use_by_others(), bool)


def test_clap_workspace_goes_through_the_gate_and_waits_in_focus(core, monkeypatch):
    calls = []
    monkeypatch.setattr(core.gate, "call", lambda name, args, origin="user", channel="": calls.append((name, args, origin))
                        or {"ok": True, "content": []})
    opened = []
    done = workspace.open_workspace(core, speak=False, open_panel=lambda: opened.append(1))
    assert ("open_app", {"name": "Visual Studio Code"}, "user") in calls
    assert ("open_url", {"url": "https://s.amizone.net/Home"}, "user") in calls and opened == [1] and len(done) == 3
    from friday import quiet
    quiet.start(core, "focus", 30)
    calls.clear()
    assert workspace.open_workspace(core, speak=False) == [] and calls == []


def test_morning_and_evening_brief_once_each(core, monkeypatch):
    from friday.features import desk
    monkeypatch.setattr(desk, "weather", lambda c: None)
    s = get_sync(core)
    s.apply_snapshot({"courses": [{"code": "CSE207", "name": "OS", "attended": 26, "total": 36}],
                      "timetable": [{"day": "Mon", "start": "09:15", "end": "10:10", "code": "CSE207", "room": "E1-309"}]})
    monday = datetime(2026, 12, 7, 8, 5)
    text = briefs.tick(core, monday)
    assert text.startswith("Good morning.") and "CSE207" in text and "Today's classes: 09:15 CSE207 (E1-309)" in text
    assert briefs.tick(core, monday) == ""
    assert briefs.tick(core, datetime(2026, 12, 7, 21, 1)).startswith("Good evening.")
    assert briefs.tick(core, datetime(2026, 12, 8, 23, 50)) == ""          # missed by more than 2 h: skipped


def test_planner_avoids_classes_moves_and_reminds(core):
    s = get_sync(core)
    day = date.today() + timedelta(days=1)
    dn = planner.DAYS[day.weekday()]
    s.apply_snapshot({"timetable": [{"day": dn, "start": "17:00", "end": "18:00", "code": "CSE207"}],
                      "assignments": [{"id": "p1", "code": "CSE207", "title": "Lab 5", "kind": "assignment",
                                       "due": (day + timedelta(days=2)).isoformat()}]})
    planner.add_exam(core, "MATH242", (day + timedelta(days=5)).isoformat())
    blocks = planner.plan(core, day)
    assert blocks and all(not ("17:00" <= b["start"] < "18:00") for b in blocks)
    assert blocks[0]["title"].startswith("CSE207 Lab 5") or "MATH242" in blocks[0]["title"]
    moved = planner.move(core, day.isoformat(), blocks[0]["id"], "21:00")
    assert any(b["id"] == blocks[0]["id"] and b["start"] == "21:00" and b["end"] == "21:45" for b in moved)
    told = []
    core.on("notify", lambda title, text: told.append(text))
    at = datetime.combine(day, datetime.min.time()).replace(hour=21, minute=1)
    assert planner.tick(core, at) and planner.tick(core, at) == [] and len(told) == 1


def test_demo_dry_run_never_sends(core, monkeypatch):
    calls = []
    monkeypatch.setattr(core.gate, "call", lambda name, args, origin="user", channel="": calls.append(name)
                        or {"ok": True, "content": []})
    said = demo.run(core, send=False, say=lambda t: None, pause=0)
    assert "make_voice_note" in calls and "send_voice_note" not in calls and len(said) == 6
    assert any("dry run" in s for s in said)
    calls.clear()
    demo.run(core, send=True, say=lambda t: None, pause=0)
    assert calls.count("send_voice_note") == 1


def test_demo_by_voice_is_a_dry_run(core, monkeypatch):
    started = []
    monkeypatch.setattr(demo, "start", lambda c, send=False, open_panel=None: started.append(send) or "Starting the demo")
    assert core.handle(Task(text="Friday, demo mode")).startswith("Starting the demo") and started == [False]
