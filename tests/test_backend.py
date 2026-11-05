"""Phase 25: task engine, timeouts and retries, DPAPI at rest, backups, plugins, log rotation, config checks."""
from __future__ import annotations

import json
import os
import time
import zipfile
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from friday import secure
from friday.engine import Journal, TaskQueue
from friday.gate import run_tool
from friday.tools.base import REGISTRY, ToolError, call_origin
from tests.conftest import call, call_async, text, wait_pending


def _task(tid, channel="desktop", priority=None, text="hi"):
    return SimpleNamespace(id=tid, channel=channel, priority=priority, text=text, flags={})


# ---- task engine --------------------------------------------------------------------------------------------

def test_queue_runs_user_requests_before_schedules_and_skips_cancelled():
    q = TaskQueue()
    q.put(_task("s1", "schedule"))
    q.put(_task("d1", "desktop"))
    q.put(_task("d2", "phone"))
    q.put(_task("u1", priority=1))
    q.cancelled.add("d2")
    assert [t.id for t in q.snapshot()] == ["u1", "d1", "s1"]
    assert [q.get_nowait().id for _ in range(3)] == ["u1", "d1", "s1"]
    assert q.empty()


def test_journal_marks_running_failed_and_resumes_queued(tmp_path):
    j = Journal(tmp_path / "tasks.json")
    j.mark(_task("a", text="was running"), "running")
    j.mark(_task("b", text="still queued"), "queued")
    j.mark(_task("c"), "queued")
    j.mark(_task("c"), "done")
    failed, resume = j.recover()
    assert [f["text"] for f in failed] == ["was running"]
    assert [r["text"] for r in resume] == ["still queued"]
    assert j.recover() == ([], [])            # the journal is cleared after recovery


def test_core_recover_tasks_tells_the_user(core):
    core.journal.mark(_task("x1", text="download the paper"), "running")
    core.recover_tasks()
    notes = core.state.get("notifications") or []               # round 7: a system note, not a chat message
    assert notes and "download the paper" in notes[-1]["text"]
    assert any(r["tool"] == "task_failed_restart" for r in core.audit.records())


def test_cancel_queued_task(core):
    t = core.submit("open notepad")
    assert "Removed" in core.cancel_task(t.id)
    assert t.id not in [x.id for x in core._queue.snapshot()]


# ---- per-tool timeouts and network-only retries -----------------------------------------------------------------

def _fake_tool(fn):
    return SimpleNamespace(run=lambda args, core: fn())


def test_tool_timeout_is_enforced(core, monkeypatch):
    monkeypatch.setattr(core.settings, "get", lambda k, d=None: 0.2 if k == "tools.timeout.slowpoke" else d)
    with pytest.raises(ToolError, match="took longer"):
        run_tool(core, _fake_tool(lambda: time.sleep(2)), "slowpoke", {})


def test_only_network_tools_retry_and_only_on_transient_errors(core, monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise ToolError("site not reachable")
        return "ok"
    assert run_tool(core, _fake_tool(flaky), "browser_read", {}) == "ok" and calls["n"] == 3

    calls["n"] = 0
    with pytest.raises(ToolError):
        run_tool(core, _fake_tool(flaky), "write_file", {})      # local tool: never retried
    assert calls["n"] == 1

    def denied():
        calls["n"] += 1
        raise ToolError("permission denied")
    calls["n"] = 0
    with pytest.raises(ToolError):
        run_tool(core, _fake_tool(denied), "browser_read", {})   # not transient: never retried
    assert calls["n"] == 1


def test_tool_thread_keeps_the_caller_identity(core):
    """Gemini's privacy checks read call_origin inside tools; the timeout thread must not lose it."""
    token = call_origin.set("brain:gemini")
    try:
        assert run_tool(core, _fake_tool(lambda: call_origin.get()), "time_now", {}) == "brain:gemini"
    finally:
        call_origin.reset(token)


def test_tool_latency_is_logged_and_served(core):
    from friday.webapi.data import perf
    run_tool(core, _fake_tool(lambda: "x"), "time_now", {})
    line = json.loads((core.paths.logs / "perf.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert line["tool"] == "time_now" and line["ok"] and line["time"][:10] == date.today().isoformat()
    rows = perf(core, {})["tools"]
    assert rows[0]["tool"] == "time_now" and rows[0]["calls"] == 1


# ---- DPAPI at rest ----------------------------------------------------------------------------------------------

def test_dpapi_round_trip_and_plain_files_still_load(tmp_path):
    blob = secure.protect(b"hello")
    assert blob.startswith(secure.MAGIC) and b"hello" not in blob
    assert secure.unprotect(blob) == b"hello"
    plain = tmp_path / "old.json"
    plain.write_text('{"a": 1}', encoding="utf-8")
    assert secure.load_json(plain) == {"a": 1}


def test_contacts_are_encrypted_on_disk(core):
    from friday.contacts import contacts
    path = core.paths.data / "contacts.json"
    path.write_text(json.dumps([{"name": "Ansh Mehta", "whatsapp": "Ansh Mehta"}]), encoding="utf-8")
    c = contacts(core)
    assert c.all()[0]["name"] == "Ansh Mehta"                 # an old plain file is read ...
    assert path.read_bytes().startswith(secure.MAGIC)          # ... and encrypted at once
    c.save_all(c.all() + [{"name": "Riya", "email": "riya@example.com"}])
    assert b"Riya" not in path.read_bytes() and len(c.all()) == 2


def test_private_memories_are_encrypted_and_never_recalled(core):
    mem = core.services["memory"]
    mem.add("likes masala chai", "food")
    pid = mem.add_private("doctor appointment for knee pain")
    raw = (core.paths.data / "memory.db").read_bytes()
    assert b"knee pain" not in raw
    assert mem.search("knee pain") == [] and mem.relevant("doctor appointment") == []
    assert all(r["id"] != pid for r in mem.list())                     # the brain's list
    assert any(r.get("private") and "knee" in r["text"] for r in mem.list(private=True))   # the panel's list
    assert "knee" not in text(call(core, "list_memories"))
    assert mem.update(pid, "doctor appointment moved to Friday")
    assert "moved" in [r for r in mem.list(private=True) if r["id"] == pid][0]["text"]
    assert mem.search("moved") == []
    assert "Remembered" in text(call(core, "remember", text="bank branch is Hazratganj", private=True))
    assert mem.search("Hazratganj") == []


# ---- backup and restore -----------------------------------------------------------------------------------------

def test_backup_has_data_but_no_secrets_and_restore_needs_approval(core):
    from friday import backup
    core.services["vault"].set("some_key", "s3cret-value")
    core.services["memory"].add("first memory")
    (core.paths.root / "schedules.yaml").write_text("schedules: []\n", encoding="utf-8")
    out = text(call(core, "backup_create"))
    zpath = next(backup.backups_dir(core).glob("friday-*.zip"))
    assert zpath.name in out
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
        blob = b"".join(z.read(n) for n in names)
    assert "data/memory.db" in names and "schedules.yaml" in names and "config-copy/policy.yaml" in names
    assert b"s3cret-value" not in blob
    assert core.policy.tool_tier("backup_restore") == "confirm"
    t, res = call_async(core, "backup_restore", name=zpath.name)
    p = wait_pending(core)
    assert p["payload"]["Backup"] == zpath.name and "config" in p["payload"]["Not restored"]
    core.broker.resolve(p["id"], "reject")                       # the user says no: nothing is touched
    t.join(3)
    assert not res["r"]["ok"] and "rejected" in text(res["r"])
    assert len(list(backup.backups_dir(core).glob("friday-*.zip"))) == 1


def test_restore_puts_data_back_and_ignores_config_and_zip_slip(core, tmp_path):
    from friday import backup
    dest = backup.backups_dir(core) / "friday-20261101-090000.zip"
    with zipfile.ZipFile(dest, "w") as z:
        z.writestr("data/state_note.txt", "restored")
        z.writestr("config/policy.yaml", "tiers: {}")
        z.writestr("data/../../evil.txt", "nope")
    before = (core.paths.root / "config" / "policy.yaml").read_text(encoding="utf-8")
    files = backup.restore(core, dest.name)
    assert files == ["data/state_note.txt"]
    assert (core.paths.data / "state_note.txt").read_text(encoding="utf-8") == "restored"
    assert (core.paths.root / "config" / "policy.yaml").read_text(encoding="utf-8") == before
    assert not (core.paths.root.parent / "evil.txt").exists()
    with pytest.raises(ToolError):
        backup.restore(core, "../policy.yaml")


# ---- plugins ----------------------------------------------------------------------------------------------------

def test_plugins_are_auto_registered_but_denied_without_a_tier(core):
    assert "roll_dice" in REGISTRY and "backup_create" in REGISTRY and "reminder_add" in REGISTRY
    r = call(core, "roll_dice", sides=6, count=2)
    assert not r["ok"] and "Denied" in text(r)
    assert REGISTRY["roll_dice"].run({"sides": 6, "count": 3}, core).count(",") == 2


# ---- log rotation and config checks -----------------------------------------------------------------------------

def test_logs_keep_30_days(core):
    old = (date.today() - timedelta(days=40)).isoformat()
    recent = (date.today() - timedelta(days=3)).isoformat()
    f = core.audit.file
    f.write_text(f'{{"time": "{old}T10:00:00+05:30", "tool": "a"}}\n{{"time": "{recent}T10:00:00+05:30", "tool": "b"}}\n',
                 encoding="utf-8")
    (core.paths.logs / "perf.jsonl").write_text(f'{{"time": "{old}T09:00:00+05:30", "tool": "a", "ms": 1}}\n',
                                               encoding="utf-8")
    assert core.audit.rotate(30) == 2
    tools = [r["tool"] for r in core.audit.records()]
    assert tools[:1] == ["b"] and "a" not in tools and tools[-1] == "log_rotate"
    assert (core.paths.logs / "perf.jsonl").read_text(encoding="utf-8") == ""


def test_config_checks_explain_problems(sandbox, tmp_path):
    from friday.config_check import check_policy, check_settings
    assert check_policy(sandbox.policy_file, sandbox.folders) == ""
    bad = tmp_path / "policy.yaml"
    bad.write_text(sandbox.policy_file.read_text(encoding="utf-8").replace("    - edit_policy\n", ""), encoding="utf-8")
    assert "edit_policy" in check_policy(bad, sandbox.folders)
    s = tmp_path / "friday.yaml"
    s.write_text("brain:\n  model: [unclosed\n", encoding="utf-8")
    assert "line" in check_settings(s)[0]
    s.write_text("bogus: 1\nlocal:\n  ram_budget_gb: 50\n", encoding="utf-8")
    msgs = " ".join(check_settings(s))
    assert "bogus" in msgs and "ram_budget_gb" in msgs


def test_settings_survive_a_broken_friday_yaml(tmp_path):
    from friday.settings import Settings
    p = tmp_path / "friday.yaml"
    p.write_text("a: [b\n", encoding="utf-8")
    assert Settings(p).get("brain.model", "default") == "default"


# ---- watchdog and doctor ----------------------------------------------------------------------------------------

def test_watchdog_sees_live_and_dead_processes():
    from friday.watchdog import _alive
    assert _alive(os.getpid())
    assert not _alive(4_000_000)


def test_doctor_reports_every_part_without_crashing(core, monkeypatch, capsys):
    from friday import doctor
    monkeypatch.setattr(core.brains["local"], "status", lambda: (False, "Ollama not running"))
    results = doctor.run(core)
    names = [n for _, n, _ in results]
    assert names == ["brain", "vault", "browsers", "gmail", "telegram", "ollama", "amizone", "services", "disk space",
                     "onedrive", "policy integrity", "settings"]
    status = dict((n, s) for s, n, _ in results)
    assert status["vault"] == "PASS" and status["policy integrity"] == "PASS" and status["gmail"] == "WARN"
    assert not core.services["vault"].has("doctor_check")
