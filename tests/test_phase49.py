"""Phase 49: smart routing (short/private -> local, everything else -> Claude), which brain answered on each reply,
Claude answering when the routed local model fails, Local: eco (on battery, routed tasks, context 2048), and
Local: NPU staying off unless turned on and installed."""
from __future__ import annotations

from friday import modes, profiles, routing
from friday.brain import npu
from friday.brain.base import BrainResult
from friday.core import Task


def test_kind_sends_short_private_and_quick_requests_local():
    assert routing.kind("what did I note about the DBMS exam?") == "private"
    assert routing.kind("find my file about scholarships") == "private"
    assert routing.kind("what is the capital of Australia?") == "quick"
    assert routing.kind("mere notes mein kal ka kya likha tha") == "private"
    for claude in ("search the web for today's news", "email my notes to Ansh", "open amizone and check attendance",
                   "explain quantum entanglement step by step", "draft a reply then send it", "x " * 40):
        assert routing.kind(claude) == "", claude


def test_choose_respects_mode_profile_battery_and_install(core, monkeypatch):
    monkeypatch.setattr(profiles, "on_battery", lambda: False)
    monkeypatch.setattr(routing, "installed", lambda m: True)
    t = Task(text="what did I note about the exam?")
    assert routing.choose(core, t) == "local"
    assert routing.choose(core, Task(text="what did I note about the exam?", attachments=["s.png"])) == "claude"
    assert routing.choose(core, Task(text="search the web for exam dates")) == "claude"
    monkeypatch.setattr(profiles, "on_battery", lambda: True)               # never loads on battery unless chosen
    assert routing.choose(core, t) == "claude"
    monkeypatch.setattr(profiles, "on_battery", lambda: False)
    from friday import prefs
    prefs.set_pref(core, "local.routing", False)
    assert routing.choose(core, t) == "claude"
    prefs.set_pref(core, "local.routing", True)
    monkeypatch.setattr(routing, "installed", lambda m: False)
    assert routing.choose(core, t) == "claude"
    core.state.set("mode", "gemini")
    assert routing.choose(core, t) == modes.brain_for(core)                  # Gemini/Local/Offline: unchanged


def test_routed_local_failure_falls_back_to_claude_and_says_who_answered(core, monkeypatch):
    monkeypatch.setattr(profiles, "on_battery", lambda: False)
    monkeypatch.setattr(routing, "installed", lambda m: True)
    monkeypatch.setattr(core.brains["local"], "run", lambda task: BrainResult(False, error="Ollama isn't running"))
    monkeypatch.setattr(core.brains["claude"], "run", lambda task: BrainResult(True, text="From Claude.", model="haiku"))
    t = Task(text="what did I note about the exam?")
    assert core.think(t) == "From Claude." and t.flags["answered_by"] == "Claude (haiku)"
    assert core.mode == "claude"                                             # the user's mode never changes
    monkeypatch.setattr(core.brains["local"], "run", lambda task: BrainResult(True, text="Local says hi.",
                                                                               model="llama3.2:1b"))
    t2 = Task(text="what did I note about the exam?")
    assert core.think(t2) == "Local says hi." and t2.flags["answered_by"] == "Local: llama3.2:1b"
    msg = core.say("Local says hi.", brain=t2.flags["answered_by"])
    assert msg["brain"] == "Local: llama3.2:1b"
    t3 = Task(text="what time is it")
    core.handle(t3)
    assert t3.flags["answered_by"] == "Fast path"


def test_eco_model_for_routed_tasks_and_on_battery_with_a_2048_context(core, monkeypatch):
    local = core.brains["local"]
    monkeypatch.setattr(profiles, "on_battery", lambda: False)
    assert local.model_for(Task(text="x")) == local.model == "granite4.1:3b"
    assert local.model_for(Task(text="x", flags={"routed": True})) == modes.eco_model(core) == "llama3.2:1b"
    monkeypatch.setattr(profiles, "on_battery", lambda: True)
    monkeypatch.setattr(routing, "installed", lambda m: True)               # once llama3.2:1b is downloaded
    assert local.model_for(Task(text="x")) == "llama3.2:1b"
    local._tl.model = "llama3.2:1b"
    try:
        assert local.num_ctx(1_300_000_000) == 2048
    finally:
        local._tl.model = None
    assert "Local: eco" in modes.LOCAL_LABELS.values()


def test_npu_is_off_until_turned_on_and_installed(core):
    ok, why = npu.status(core)
    assert not ok and "off" in why
    assert "isn't ready" in modes.switch(core, "local npu")
    from friday import prefs
    prefs.set_pref(core, "local.npu", True)
    ok, why = npu.status(core)
    assert not ok and "isn't downloaded" in why
    assert modes.current(core) == "claude"


def test_local_mode_on_battery_keeps_your_model_until_eco_is_downloaded(core, monkeypatch):
    # bug found 2026-12-06: on battery, Local mode switched to llama3.2:1b even though it isn't downloaded
    monkeypatch.setattr(profiles, "on_battery", lambda: True)
    monkeypatch.setattr(routing, "installed", lambda m: False)
    assert core.brains["local"].model_for(Task(text="x")) == "granite4.1:3b"
    monkeypatch.setattr(routing, "installed", lambda m: True)
    assert core.brains["local"].model_for(Task(text="x")) == "llama3.2:1b"
