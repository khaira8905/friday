"""Phase 52: multi-step plan cards (one approval covers exactly the listed Ask steps, once each; a changed or extra
step asks again; content-triggered never covered; Off/never stops the plan before anything runs) and routines by voice
(a schedule previewed on its approval card, saved only after approval). Uses two stand-in tools under a test policy."""
from __future__ import annotations

import threading

import pytest

from friday import fastpath, plans
from friday.core import Task
from friday.tools.base import REGISTRY, Tool
from tests.conftest import wait_pending

RAN: list = []


@pytest.fixture
def toolkit(core, monkeypatch):
    RAN.clear()
    for name in ("t_auto", "t_ask"):
        monkeypatch.setitem(REGISTRY, name, Tool(name, "test", {"x": {"type": "string"}}, [],
                                                 lambda a, c, n=name: RAN.append((n, a.get("x"))) or f"{n} ok"))
    text = core.paths.policy_file.read_text(encoding="utf-8")
    text = text.replace("  auto:\n", "  auto:\n    - t_auto\n", 1).replace("  confirm:\n", "  confirm:\n    - t_ask\n", 1)
    core.paths.policy_file.write_text(text, encoding="utf-8")
    core.policy.reload()
    steps = {"open the test thing": ("t_auto", {"x": "1"}), "send the test thing": ("t_ask", {"x": "2"}),
             "close the test thing": ("t_auto", {"x": "3"})}
    real = fastpath.match
    monkeypatch.setattr(fastpath, "match", lambda t, c=None: fastpath.Intent(*steps[t], lambda r, h: "")
                        if t in steps else real(t, c))
    return core


def run_async(core, text: str, flags: dict | None = None):
    out = {}
    task = Task(text=text, flags=flags or {})

    def go():
        core.current = task
        try:
            out["r"] = core.handle(task)
        finally:
            core.current = None
    t = threading.Thread(target=go, daemon=True)
    t.start()
    return t, out, task


def test_split_needs_two_commands():
    assert plans.split("open notepad, then set volume to 30, then lock the screen") == \
        ["open notepad", "set volume to 30", "lock the screen"]
    assert plans.split("if it rains then tell me") == [] and plans.split("open notepad then") == []
    assert plans.split("every friday at 6 pm, open notepad then lock the screen") == []


def test_one_approval_covers_exactly_the_listed_ask_steps(toolkit):
    core = toolkit
    t, out, _ = run_async(core, "open the test thing, then send the test thing, then close the test thing")
    card = wait_pending(core)
    assert card["tool"] == "plan" and card["payload"]["2. send the test thing"].endswith("Ask: covered by this approval")
    assert card["payload"]["1. open the test thing"].endswith("Auto: runs without asking")
    core.broker.resolve(card["id"], "approve", None)
    t.join(10)
    assert RAN == [("t_auto", "1"), ("t_ask", "2"), ("t_auto", "3")] and out["r"].startswith("All done.")
    assert not core.broker.list()                                     # no second card for the listed Ask step
    assert any(r["tool"] == "t_ask" and r["decision"] == "approved-in-plan" for r in core.audit.records())


def test_a_changed_or_repeated_step_asks_again(toolkit):
    core = toolkit
    task = Task(text="x", flags={"plan_ok": [plans.key("t_ask", {"x": "2"})]})
    core.current = task
    try:
        assert plans.covered(core, "t_ask", {"x": "2"})
        assert not plans.covered(core, "t_ask", {"x": "2"})              # once only
        task.flags["plan_ok"] = [plans.key("t_ask", {"x": "2"})]
        assert not plans.covered(core, "t_ask", {"x": "changed"})        # other arguments: asks
        task.flags["tainted"] = "a web page"
        assert not plans.covered(core, "t_ask", {"x": "2"})              # content-triggered: always asks
    finally:
        core.current = None


def test_rejected_plan_runs_nothing_and_off_steps_stop_it(toolkit, monkeypatch):
    core = toolkit
    t, out, _ = run_async(core, "open the test thing, then send the test thing")
    core.broker.resolve(wait_pending(core)["id"], "reject", None)
    t.join(10)
    assert RAN == [] and "didn't run any" in out["r"]
    monkeypatch.setattr(plans, "tier_for", lambda c, n, a: "never" if n == "t_ask" else "auto")
    t, out, _ = run_async(core, "open the test thing, then send the test thing")
    t.join(10)
    assert RAN == [] and out["r"].startswith("I didn't start") and not core.broker.list()


def test_routine_by_voice_is_previewed_then_saved(core):
    t, out, _ = run_async(core, "every Friday at 6 pm, check Amizone")
    card = wait_pending(core)
    assert card["tool"] == "schedule_add" and "check amizone" in str(card["payload"]).lower()
    assert not core.schedules.load()                                  # nothing saved before the approval
    core.broker.resolve(card["id"], "approve", None)
    t.join(10)
    saved = core.schedules.load()
    assert len(saved) == 1 and saved[0]["task"] == "check amizone" and "friday" in saved[0]["when"]


def test_a_message_body_is_never_split_into_steps():
    # bug found 2026-12-06: "...saying go home then open the door" became two plan steps
    assert plans.split("send Ansh a message saying go home then open the door") == []
    assert plans.split('tell mum "I am late" then lock the screen') == []
