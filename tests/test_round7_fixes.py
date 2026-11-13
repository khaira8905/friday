"""Round 7 bug fixes: one Amizone sync path, system messages out of the chat, the low-RAM warning."""
from __future__ import annotations

import time
from types import SimpleNamespace

from friday.core import Task
from friday.features import desk


def test_amizone_not_set_up_is_one_quiet_notification(core):
    job = core.jobs.jobs["amizone_sync"]
    said = []
    core.on("message", lambda msg, voice: said.append(msg))
    job.run()
    job.run()
    notes = [n for n in core.state.get("notifications") or [] if n["title"] == "Amizone"]
    assert len(notes) == 1 and "not set up yet" in notes[0]["text"] and not said
    from friday.routines import load_all
    assert "amizone_daily_check" not in load_all(core.paths.routines)


def test_schedules_and_system_alerts_stay_out_of_the_chat(core):
    said = []
    core.on("message", lambda msg, voice: said.append(msg["text"]))
    core.system_note("Schedule", "Starting the scheduled task 'papers'.", kind="schedule")
    core.recover_tasks()
    task = Task(text="find papers", channel="schedule", flags={"schedule": "papers"})
    core.handle = lambda t: "Found 3 papers."
    core._queue.put(task)
    import threading
    threading.Thread(target=core._worker, daemon=True).start()
    for _ in range(100):
        if any("Found 3 papers" in n["text"] for n in core.state.get("notifications") or []):
            break
        time.sleep(0.02)
    texts = [n["text"] for n in core.state.get("notifications") or []]
    assert "Found 3 papers." in texts and not said
    core.submit("hello", "desktop")
    assert said == ["hello"]                                   # the user's own conversation still goes in the chat


class FakeVM:
    def __init__(self, free):
        self.total, self.available = 16 * 2 ** 30, free * 16 * 2 ** 30


def test_low_ram_warning_hysteresis_rate_limit_and_one_message(core, monkeypatch):
    shown = []
    core.on("notify", lambda title, text: shown.append(text))
    monkeypatch.setattr(desk, "_heavy_now", lambda n=3: [
        {"name": "svchost.exe (AppXSvc, the Store-app installer service)", "mb": 15000},
        {"name": "chrome.exe", "mb": 2000}, {"name": "brave.exe", "mb": 1500}])
    monkeypatch.setattr(desk.psutil, "sensors_battery", lambda: None)
    state, t = {}, 1_000_000.0

    def at(free, dt):
        nonlocal t
        t += dt
        monkeypatch.setattr(desk.psutil, "virtual_memory", lambda: FakeVM(free))
        return desk.system_warnings(core, state, now=t)

    assert len(at(0.08, 0)) == 1                               # first drop: warned
    msg = shown[-1]
    assert "AppXSvc" in msg and "svchost.exe" in msg and "chrome.exe" in msg and msg.count("RAM is low") == 1
    assert at(0.09, 60) == [] and at(0.11, 60) == [] and at(0.08, 60) == []   # hovering near 10 %: no repeat
    assert at(0.20, 60) == [] and at(0.08, 60) == []           # recovered, dropped again, but < 30 min: quiet
    assert at(0.20, 60) == [] and len(at(0.07, 31 * 60)) == 1  # recovered + 30 min later: warned again


def test_heavy_processes_names_the_appx_svchost(monkeypatch):
    procs = [SimpleNamespace(info={"name": "svchost.exe", "pid": 10, "memory_info": SimpleNamespace(private=9 * 2 ** 30, rss=1)}),
             SimpleNamespace(info={"name": "svchost.exe", "pid": 11, "memory_info": SimpleNamespace(private=2 ** 28, rss=1)}),
             SimpleNamespace(info={"name": "chrome.exe", "pid": 12, "memory_info": SimpleNamespace(private=2 ** 30, rss=1)}),
             SimpleNamespace(info={"name": "chrome.exe", "pid": 13, "memory_info": SimpleNamespace(private=2 ** 30, rss=1)})]
    monkeypatch.setattr(desk.psutil, "process_iter", lambda attrs: procs)
    monkeypatch.setattr(desk, "_service_pids", lambda: {10: "AppXSvc, the Store-app installer service"})
    top = desk._heavy_now(3)                 # heavy_processes() is its cached, background version (Round 9b)
    assert top[0]["name"].startswith("svchost.exe (AppXSvc") and top[1] == {"name": "chrome.exe", "mb": 2048}
    assert top[2]["name"] == "svchost.exe"
