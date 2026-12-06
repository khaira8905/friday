"""Phase 48: speed and heat. Power profiles, Efficiency mode, the calm orb, the key watcher's slower idle poll,
Quick Ask, the heat guard, `doctor --perf` and the leftover-process cleanup."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

from friday import cleanup, perf, power, prefs, profiles
from friday.heat import HeatGuard, paused_job
from friday.orb_look import Look

ROOT = Path(__file__).resolve().parent.parent


# ---- profiles --------------------------------------------------------------------------------------------------
def test_auto_profile_follows_the_power_source(core, monkeypatch):
    monkeypatch.setattr(profiles, "on_battery", lambda: True)
    assert profiles.current(core) == "eco" and profiles.label(core) == "Eco (auto)"
    assert profiles.threads(core) == 2 and profiles.orb_fps(core) == 15 and profiles.voice_engine(core) == "sapi"
    assert profiles.whisper_size(core) == "tiny" and not profiles.allows(core, "heartbeat")
    monkeypatch.setattr(profiles, "on_battery", lambda: False)
    assert profiles.current(core) == "balanced" and profiles.threads(core) == 4 and profiles.orb_fps(core) == 30
    assert profiles.voice_engine(core) == "kokoro" and profiles.allows(core, "screenmem")


def test_user_switches_profile_and_it_beats_the_heat_override(core, monkeypatch):
    monkeypatch.setattr(profiles, "on_battery", lambda: False)
    seen = []
    core.on("profile", lambda name: seen.append(name))
    core.state.set("heat_until", time.time() + 600)
    assert profiles.current(core) == "eco" and "cooling down" in profiles.label(core)
    assert profiles.switch(core, "performance mode").startswith("Power profile: Performance")
    assert profiles.current(core) == "performance" and profiles.threads(core) == 8 and seen[-1] == "performance"
    assert not profiles.get(core, "efficiency")
    assert "don't know" in profiles.switch(core, "turbo")
    with pytest.raises(ValueError):
        prefs.set_pref(core, "power.profile", "turbo")


def test_profile_by_voice_needs_no_brain(core, monkeypatch):
    monkeypatch.setattr(profiles, "on_battery", lambda: False)
    called = []
    monkeypatch.setattr(core, "think", lambda task: called.append(task) or "brain")
    from friday.core import Task
    assert core.handle(Task(text="Friday, eco mode")).startswith("Power profile: Eco")
    assert core.handle(Task(text="switch to balanced profile")).startswith("Power profile: Balanced")
    assert not called and core.settings.get("power.profile") == "balanced"


def test_local_models_never_load_on_battery_unless_chosen(core, monkeypatch):
    monkeypatch.setattr(profiles, "on_battery", lambda: True)
    assert not profiles.local_allowed(core)
    core.state.set("mode", "local")                    # the user picked Local themselves
    assert profiles.local_allowed(core)


# ---- Efficiency mode ---------------------------------------------------------------------------------------------
def test_power_manager_keeps_only_the_focused_friday_window_at_normal(core, monkeypatch):
    monkeypatch.setattr(profiles, "on_battery", lambda: False)
    calls = []
    m = power.Manager(core, setter=lambda pid, on: calls.append((pid, on)) or True)
    assert m.apply() == {os.getpid(): True}                       # Balanced: background = efficient
    m.foreground(os.getpid())                                     # Quick Ask (in the daemon) is being typed into
    assert m.applied[os.getpid()] is False
    m.foreground(4)                                               # focus moved to another app
    assert m.applied[os.getpid()] is True
    profiles.switch(core, "performance")
    assert m.apply() == {os.getpid(): False}                      # Performance: no Efficiency mode


def test_set_efficiency_on_a_real_child_process():
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"])
    try:
        assert power.set_efficiency(p.pid, True) and power.priority_of(p.pid) == power.BELOW_NORMAL
        assert power.set_efficiency(p.pid, False) and power.priority_of(p.pid) == power.NORMAL
    finally:
        p.kill()


# ---- the calm orb ---------------------------------------------------------------------------------------------
class FakeOrb:
    from friday.orb_behave import OrbBehaviour as _B
    effective_fps, cursor_interval, set_limits = _B.effective_fps, _B.cursor_interval, _B.set_limits
    still, fps_cap, _near, _attn, _oneshot = False, 30, False, 0.0, None

    def __init__(self):
        self.look, self.posted = Look(), 0

    def _post(self):
        self.posted += 1


def test_orb_is_still_unless_busy_or_hovered():
    o = FakeOrb()
    assert o.effective_fps("idle") == 0 and o.effective_fps("thinking") == 30 and o.cursor_interval() == 500
    o._attn = 0.5
    assert o.effective_fps("idle") == 30 and o.cursor_interval() == 100
    o.set_limits(15, False)
    assert o.effective_fps("thinking") == 15 and o.posted == 1          # battery / Eco cap
    o.set_limits(15, True)
    assert o.effective_fps("thinking") == 0 and o.cursor_interval() == 0  # "still": never animates, never polls


# ---- key watcher: slower idle poll, short taps still caught ---------------------------------------------------
def test_keywatch_replays_a_tap_shorter_than_the_idle_poll(core):
    from friday.keywatch import KeyWatch
    kw = KeyWatch(core)
    seen = []
    core.on("key_double", lambda **_: seen.append("double"))
    states = iter([1, 0, 1] + [0] * 5)                 # bit 0 = "pressed since the last call", never seen held
    kw._get = lambda vk: next(states, 0)
    kw.IDLE_INTERVAL = kw.interval = 0.01
    kw.start()
    time.sleep(0.3)
    kw.stop()
    assert seen == ["double"]


# ---- Quick Ask -------------------------------------------------------------------------------------------------
def test_quick_ask_session_streams_and_keeps_the_answer(core):
    from friday import quickask
    updates = []
    s = quickask.Session(core, lambda: updates.append(s.text()))
    sent = []
    core.submit = lambda text, channel="desktop", flags=None: sent.append((text, channel, flags)) or \
        type("T", (), {"id": "t1"})()
    assert not s.ask("   ") and s.ask("what's due this week?")
    assert sent == [("what's due this week?", "desktop", {"quick": True})] and s.text() == "Thinking…"
    core.emit("partial", task="t1", text="Two things are")
    assert s.text() == "Two things are"
    core.say("Two things are due: CSE207 lab, maths quiz.")
    assert s.text().startswith("Two things are due") and s.task_id is None
    assert quickask.shown("x" * 900).endswith("(Open in chat for the rest.)")


def test_quick_ask_window_shows_and_hides(core):
    from friday import quickask
    q = quickask.QuickAsk(core, open_chat=lambda: None)
    q.start()
    assert q.wait_ready()
    q.show()
    for _ in range(50):
        if q.visible:
            break
        time.sleep(0.02)
    assert q.visible and quickask.user32.IsWindowVisible(q.hwnd)
    q.hide()
    for _ in range(50):
        if not q.visible:
            break
        time.sleep(0.02)
    assert not quickask.user32.IsWindowVisible(q.hwnd)
    assert prefs.ALLOWED["hotkeys.quick_ask"]("Alt + Space") == "alt+space"


# ---- heat guard --------------------------------------------------------------------------------------------
def test_heat_guard_needs_two_minutes_then_cools_and_notifies_once(core):
    now = {"t": time.time()}
    g = HeatGuard(core, clock=lambda: now["t"], temp=lambda: None)
    told = []
    core.on("notify", lambda title, text: told.append(title))
    for _ in range(4):                                  # 0, 30, 60, 90 s hot: not yet two minutes
        assert not g.tick((85.0, 95.0, None))
        now["t"] += 30
    assert g.tick((85.0, 95.0, None))                   # 120 s of sustained load
    assert core.state.get("heat_until") > now["t"] and profiles.current(core) == "eco"
    assert told == ["Friday is cooling down"]
    assert paused_job(core, "amizone_sync") and not paused_job(core, "log_rotate")
    core.state.set("heat_until", 0)
    for _ in range(5):
        g.tick((85.0, 95.0, None))
        now["t"] += 30
    assert g.triggered == 2 and told == ["Friday is cooling down"]        # notified once per hour, not again
    g.samples.clear()
    assert not g.tick((5.0, 20.0, 95.0)) and "°C" in g.hot(5.0, 20.0, 95.0)


# ---- doctor --perf -------------------------------------------------------------------------------------------
def test_perf_sample_names_components_and_the_worst_offender():
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "-m", "friday.watchdog"], cwd=str(ROOT))
    try:
        time.sleep(0.5)
        r = perf.sample(ROOT, None, 1.0)
        rows = {x["component"]: x for x in r["rows"]}
        assert "watchdog" in rows and rows["watchdog"]["ram_mb"] > 1
    finally:
        p.kill()
    who, fix = perf.worst({"rows": [{"component": "ollama", "cpu": 40.0}], "threads": []})
    assert who == "ollama" and "eco" in fix.lower()
    who, fix = perf.worst({"rows": [{"component": "daemon", "cpu": 0.2}], "threads": [{"thread": "friday-orb", "cpu": 0.18}]})
    assert who == "daemon (friday-orb)" and "still orb" in fix
    assert "Worst offender" in perf.report({"rows": [], "threads": [], "system_cpu": 3, "seconds": 1})


# ---- leftovers ---------------------------------------------------------------------------------------------
def test_cleanup_finds_orphans_only(tmp_path):
    code = ("import subprocess, sys; D = subprocess.DEVNULL; "
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], stdin=D, stdout=D, stderr=D); "
            "print(p.pid)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=20)
    orphan = psutil.Process(int(out.stdout.strip()))
    mine = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert cleanup._orphan(orphan) and not cleanup._orphan(psutil.Process(mine.pid))
        cleanup.record_ollama(tmp_path, 4242)
        assert cleanup._recorded_ollama(tmp_path) == 4242
        cleanup.record_ollama(tmp_path, None)
        assert cleanup._recorded_ollama(tmp_path) == 0
        found = cleanup.leftovers(tmp_path, tmp_path)                     # plain Python programs are never touched
        assert orphan.pid not in {p.pid for p in found} and mine.pid not in {p.pid for p in found}
    finally:
        orphan.kill()
        mine.kill()


def test_power_route_and_tray_tooltip(core, monkeypatch):
    monkeypatch.setattr(profiles, "on_battery", lambda: True)
    from friday.tray import tooltip
    from friday.webapi import power as route
    d = route.power_status(core, {})
    assert d["current"] == "eco" and d["profiles"]["performance"]["threads"] == 8 and d["orb_fps"] == 15
    assert route.power_set(core, {"profile": "balanced"})["ok"] and profiles.chosen(core) == "balanced"
    assert tooltip(core).startswith("Friday · Balanced") and len(tooltip(core)) <= 127


def test_slow_amizone_tools_get_more_than_the_default_timeout():
    # bug found 2026-12-06: the gate abandoned amizone_sync after 120 s while the extension may take 240 s
    from friday.gate import DEFAULT_TIMEOUT, SLOW_TOOLS
    for name in ("amizone_sync", "amizone_feedback_fill", "amizone_draft"):
        assert SLOW_TOOLS[name] > DEFAULT_TIMEOUT
