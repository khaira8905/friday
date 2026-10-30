"""Escalation notes (fail twice / outside policy) and daily summaries (incl. catch-up after the laptop was off)."""
from __future__ import annotations

import json
from datetime import date, timedelta

from friday.brain.base import BrainResult
from friday.core import Task
from tests.conftest import call


def notes(core):
    return sorted(core.paths.escalations.glob("*.md"))


def test_failing_twice_writes_one_note(core, monkeypatch):
    brain = core.brains["claude"]
    monkeypatch.setattr(brain, "run", lambda task: BrainResult(False, error="claude failed: boom"))
    reply = core.think(Task(text="Book me a table at Olive"))
    assert "escalation note" in reply
    [n] = notes(core)
    body = n.read_text(encoding="utf-8")
    assert n.name.startswith(date.today().isoformat()) and "book-me-a-table" in n.name
    assert "Book me a table at Olive" in body and "boom" in body and "## Recent log lines" in body


def test_policy_denial_writes_note_but_input_mistakes_do_not(core, sandbox):
    core.current = Task(text="read my ssh key")
    call(core, "list_folder", path="relative\\path")          # brain's own mistake: no note
    assert notes(core) == []
    call(core, "read_file", path=str(sandbox.folders["Home"] / ".ssh" / "id_rsa"))
    [n] = notes(core)
    assert "outside policy" in n.read_text(encoding="utf-8")
    call(core, "read_file", path="C:\\Windows\\win.ini")       # same task: still one note
    assert len(notes(core)) == 1


def test_secrets_are_redacted_in_notes(core):
    core.current = Task(text="log in")
    core.audit.log("browser_type", {"ref": 3, "password": "hunter2"}, "auto", "denied", "x")
    call(core, "read_file", path=r"C:\Windows\win.ini")
    body = notes(core)[0].read_text(encoding="utf-8")
    assert "hunter2" not in body and '"password": "***"' in body


def test_daily_summary_with_brain_usage(core):
    call(core, "time_now", origin="user")
    core.usage.add("haiku")
    p = core.audit.write_daily_summary(date.today(), core.usage.day(date.today()))
    text = p.read_text(encoding="utf-8")
    assert "Tool calls: 1" in text and "time_now 1" in text and "haiku 1" in text


def test_catch_up_writes_missing_days_once(core):
    two_days_ago = (date.today() - timedelta(days=2)).isoformat()
    rec = {"time": two_days_ago + "T10:00:00+05:30", "tool": "recycle_file", "args": {}, "tier": "confirm",
           "decision": "rejected", "result": "no", "origin": "brain:claude", "channel": "desktop"}
    with open(core.audit.file, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    written = core.audit.catch_up(core.usage.day)
    assert [p.stem for p in written] == [two_days_ago]
    assert "recycle_file" in written[0].read_text(encoding="utf-8")
    assert core.audit.catch_up(core.usage.day) == [written[0]]     # already there: not rewritten
    assert written[0].read_text(encoding="utf-8").count("# Friday daily summary") == 1
