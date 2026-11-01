"""Phase 31: event bus, notifier, circuit breakers, offline queue, persistent jobs, missed schedules, doctor."""
from __future__ import annotations

import json
import time

import pytest

from friday import breaker, gate as gate_mod, offline_queue, quiet
from friday.bus import Bus
from friday.core import Task
from friday.jobs import Job, Jobs
from friday.tools.base import ToolError
from tests.conftest import call, call_async, text, wait_pending


def test_bus_isolates_failing_subscribers_and_remembers_events():
    b, got = Bus(), []
    b.subscribe("alert", lambda **d: 1 / 0)
    off = b.subscribe("alert", lambda **d: got.append(d["title"]))
    assert b.publish("alert", title="x") == 1 and got == ["x"]
    assert b.errors[-1][1] == "alert" and "ZeroDivisionError" in b.errors[-1][2]
    assert b.topics("alert") == [{"title": "x"}]
    off()
    b.publish("alert", title="y")
    assert got == ["x"]
    b.publish("tick")
    assert not b.topics("tick")                                      # chatty topics aren't kept


def test_alerts_are_published_and_the_notifier_delivers(core):
    shown, phone = [], []
    core.on("notify", lambda title, text: shown.append(title))
    core.services["phone"] = type("P", (), {"reply": lambda self, t: phone.append(t)})()
    core.emit("alert", kind="reminder", level="info", title="Friday", text="Reminder: water")
    assert shown == ["Friday"] and phone == ["Reminder: water"]
    quiet.start(core, "dnd", 10)
    core.emit("alert", kind="reminder", title="Friday", text="Reminder: later")
    assert len(shown) == 1 and len(phone) == 1                      # held by DND, phone copy too
    del core.services["phone"]


def test_breaker_opens_fails_fast_then_half_opens():
    b = breaker.Breaker("gmail", threshold=3)
    for _ in range(3):
        b.record(False, "not reachable")
    assert b.state == "open" and not b.allow() and "paused" in b.message()
    b.opened_at -= b.cooldown + 1
    assert b.state == "half-open" and b.allow()
    b.record(False, "timed out")
    assert b.state == "open" and b.cooldown == breaker.BASE_COOLDOWN * 2
    b.opened_at -= b.cooldown + 1
    b.record(True)
    assert b.state == "closed" and b.failures == 0


def test_gate_pauses_a_failing_service_instead_of_retrying(core, monkeypatch):
    calls = []

    def flaky(c, tool, name, args):
        calls.append(name)
        raise ToolError("Amizone not reachable (timed out)")
    monkeypatch.setattr(gate_mod, "run_tool", flaky)
    core.services["vault"].set("amizone_username", "u")
    for _ in range(3):
        call(core, "amizone_sync", origin="user")
    r = call(core, "amizone_sync", origin="user")
    assert len(calls) == 3 and "paused" in text(r)
    assert breaker.get(core, "amizone").state == "open"


def test_brain_circuit(core):
    b = breaker.get(core, "claude")
    for _ in range(3):
        b.record(False, "claude CLI not reachable")
    out = core.think(Task(text="hello"))
    assert "paused" in out


def test_offline_queue_replays_messages_with_the_same_rules(core, monkeypatch):
    sent = []
    real = gate_mod.run_tool
    monkeypatch.setattr(gate_mod, "run_tool", lambda c, t, n, a: sent.append(n) or "sent" if n == "send_whatsapp"
                        else real(c, t, n, a))
    core.undo_window = lambda title, payload: True
    (core.paths.data / "contacts.json").write_text(json.dumps([{"name": "Ansh Mehta", "whatsapp": "Ansh Mehta"}]),
                                                   encoding="utf-8")
    core.state.set("mode", "offline")
    core.current = Task(text="tell Ansh I'm late", channel="desktop")
    assert "queued" in text(call(core, "send_whatsapp", contact="Ansh Mehta", text="late"))
    core.current = Task(text="reply to the email", channel="desktop", flags={"tainted": "gmail_read_thread"})
    call(core, "send_whatsapp", contact="Ansh Mehta", text="from email")
    core.current = None
    assert not sent and len(offline_queue.items(core)) == 2
    assert offline_queue.flush(core, check=lambda: True) == 0         # still in Offline mode: nothing goes out
    core.state.set("mode", "claude")
    import threading
    th = threading.Thread(target=offline_queue.flush, args=(core,), kwargs={"check": lambda: True})
    th.start()
    p = wait_pending(core, 5)                                        # the tainted one asks again, as before
    assert "content Friday read" in p["payload"]["Why Friday is asking"]
    core.broker.resolve(p["id"], "reject")
    th.join(5)
    assert sent == ["send_whatsapp"] and offline_queue.items(core) == []


def test_offline_queue_holds_phone_alerts_and_drops_old_ones(core):
    phone = []
    core.services["phone"] = type("P", (), {"reply": lambda self, t: phone.append(t)})()
    core.state.set("mode", "offline")
    core.emit("alert", kind="amizone", title="New marks on Amizone", text="CSE207")
    assert not phone and offline_queue.items(core)[0]["kind"] == "phone"
    offline_queue.add(core, "phone", {"text": "ancient"})
    q = offline_queue.items(core)
    q[-1]["t"] -= 2 * 86400
    core.state.set("offline_queue", q)
    core.state.set("mode", "claude")
    offline_queue.flush(core, check=lambda: True)
    assert phone == ["New marks on Amizone\nCSE207"] and offline_queue.items(core) == []
    del core.services["phone"]


def test_missed_jobs_run_once_never_repeatedly(core):
    runs = []
    j = Jobs(core)
    j.add(Job("demo", lambda: 3600.0, lambda: runs.append(1)))
    assert j.run_due(wait=True) == []                                # first sight: just starts counting
    core.state.set("jobs_last", {"demo": time.time() - 10 * 3600})   # off for 10 hours = 10 missed periods
    assert j.run_due(wait=True) == ["demo"] and j.run_due(wait=True) == []
    assert runs == [1]
    assert "amizone_sync" in core.jobs.jobs and "log_rotate" in core.jobs.jobs


def test_missed_schedule_runs_once_late(core):
    from datetime import datetime, timedelta
    from friday.schedules import _get
    s = _get(core)
    s.save([{"name": "papers", "when": "every day at 07:00", "task": "find papers"}])
    core.state.set("schedules_last", {"papers": (datetime.now() - timedelta(days=3)).isoformat(timespec="seconds")})
    n = core._queue.qsize()
    s.tick()
    s.tick()
    notes = [x["text"] for x in core.state.get("notifications") or []]      # round 7: not in the chat
    assert core._queue.qsize() == n + 1 and any("late" in t for t in notes)


def test_doctor_amizone_and_services(core):
    from friday import doctor
    res = {n: (st, d) for st, n, d in doctor.run(core)}
    assert res["amizone"][0] == "WARN" and "not set up" in res["amizone"][1]
    assert res["services"][0] == "PASS"
    breaker.get(core, "gmail").record(False, "x")
    for _ in range(2):
        breaker.get(core, "gmail").record(False, "x")
    assert doctor.run(core) and "gmail open" in {n: d for _, n, d in doctor.RESULTS}["services"]
