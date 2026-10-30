"""Scheduled tasks: parsing, next-run maths, confirm-tier add/remove, due/missed handling."""
from __future__ import annotations

from datetime import datetime

import pytest

from friday.schedules import next_after, parse_when
from tests.conftest import call, call_async, text, wait_pending


@pytest.mark.parametrize("when,spec", [
    ("every monday at 08:00", {"kind": "weekly", "days": [0], "time": "08:00"}),
    ("Every Mon and Thu at 7:30 pm", {"kind": "weekly", "days": [0, 3], "time": "19:30"}),
    ("every day at 7 pm", {"kind": "weekly", "days": list(range(7)), "time": "19:00"}),
    ("daily at 12am", {"kind": "weekly", "days": list(range(7)), "time": "00:00"}),
    ("every weekday at 9", {"kind": "weekly", "days": [0, 1, 2, 3, 4], "time": "09:00"}),
    ("every weekend at 10:15", {"kind": "weekly", "days": [5, 6], "time": "10:15"}),
    ("every 2 hours", {"kind": "interval", "minutes": 120}),
    ("every 30 minutes", {"kind": "interval", "minutes": 30}),
    ("on 2026-11-02 at 09:00", {"kind": "once", "at": "2026-11-02T09:00"}),
])
def test_parse_when(when, spec):
    assert parse_when(when) == spec


@pytest.mark.parametrize("bad", ["every 5 minutes", "sometimes", "every monday at 25:00", "every day at noonish"])
def test_parse_when_rejects(bad):
    with pytest.raises(ValueError):
        parse_when(bad)


def test_next_after():
    fri = datetime(2026, 10, 30, 12, 0)          # a Friday
    assert next_after(parse_when("every monday at 08:00"), fri) == datetime(2026, 11, 2, 8, 0)
    assert next_after(parse_when("every friday at 12:00"), fri) == datetime(2026, 11, 6, 12, 0)
    assert next_after(parse_when("every day at 13:00"), fri) == datetime(2026, 10, 30, 13, 0)
    assert next_after(parse_when("on 2026-10-01 at 09:00"), fri) is None


def _add(core, **args):
    t, out = call_async(core, "schedule_add", **args)
    p = wait_pending(core)
    return t, out, p


def test_add_is_confirm_tier_and_writes_yaml(core):
    t, out, p = _add(core, name="monday_papers", when="every monday at 08:00", task="find new GNN papers")
    assert p["payload"] == {"name": "monday_papers", "when": "every monday at 08:00", "task": "find new GNN papers"}
    assert not core.paths.schedules_file.exists()
    core.broker.resolve(p["id"], "approve")
    t.join(3)
    assert out["r"]["ok"] and "Next run" in text(out["r"])
    assert "monday_papers" in text(call(core, "list_schedules"))
    # Duplicate names and bad times are refused before asking.
    assert not call(core, "schedule_add", name="monday_papers", when="every day at 9", task="x")["ok"]
    assert not call(core, "schedule_add", name="fast", when="every 1 minutes", task="x")["ok"]


def test_remove_rejected_keeps_it(core):
    t, out, p = _add(core, name="daily_check", when="every day at 9", task="check mail")
    core.broker.resolve(p["id"], "approve")
    t.join(3)
    t, out = call_async(core, "schedule_remove", name="daily_check")
    p = wait_pending(core)
    core.broker.resolve(p["id"], "reject")
    t.join(3)
    assert "daily_check" in text(call(core, "list_schedules"))


def test_due_runs_once_and_missed_is_skipped(core):
    core.paths.schedules_file.write_text(
        "schedules:\n"
        "  - {name: morning, when: every day at 08:00, task: say good morning, created: '2026-10-30T07:00:00'}\n"
        "  - {name: old_once, when: on 2026-10-29 at 09:00, task: stale, created: '2026-10-28T09:00:00'}\n"
        "  - {name: off, when: every day at 08:00, task: never, enabled: false, created: '2026-10-30T07:00:00'}\n"
        "  - {name: by_hand, when: every day at 08:00, task: hand written}\n", encoding="utf-8")
    sch = core.schedules
    due, missed = sch.due(datetime(2026, 10, 30, 8, 0, 20))
    assert [s["name"] for s in due] == ["morning"] and [s["name"] for s in missed] == ["old_once"]
    assert sch.due(datetime(2026, 10, 30, 8, 1)) == ([], [])          # not twice
    due, _ = sch.due(datetime(2026, 10, 31, 8, 0, 5))
    assert {s["name"] for s in due} == {"morning", "by_hand"}         # by_hand counted from first sight


def test_tick_queues_schedule_task(core, monkeypatch):
    queued = []
    monkeypatch.setattr(core, "enqueue", queued.append)
    core.paths.schedules_file.write_text(
        "schedules:\n  - {name: m, when: every 15 minutes, task: what time is it, created: '2020-01-01T00:00:00'}\n",
        encoding="utf-8")
    core.schedules.tick()
    assert len(queued) == 1 and queued[0].channel == "schedule" and queued[0].flags == {"schedule": "m"}
    log = (core.paths.logs / "actions.jsonl").read_text(encoding="utf-8")
    assert '"schedule_run"' in log


def test_confirm_inside_scheduled_task_waits_for_user(core):
    """A write requested by a scheduled task still blocks for approval (never unattended)."""
    from friday.core import Task
    core.current = Task(text="x", channel="schedule")
    target = core.paths.friday_documents / "note.txt"
    t, out = call_async(core, "write_file", path=str(target), content="hi")
    p = wait_pending(core)
    assert p["channel"] == "schedule" and not target.exists()
    core.broker.resolve(p["id"], "reject")
    t.join(3)
    assert not target.exists()
