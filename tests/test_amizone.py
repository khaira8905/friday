"""Phase 27: Amizone store, bunk calculator, alerts, answers, sync backoff, tools and panel routes (no live site)."""
from __future__ import annotations

import time
from datetime import datetime, timedelta

import pytest

from friday.amizone import alerts, answer, bunk
from friday.amizone.store import Store
from friday.amizone.sync import NeedsUser, Sync
from tests.conftest import call, text


def snap(att=(30, 36), due_in_h=48, marks=(), notices=()):
    due = (datetime.now() + timedelta(hours=due_in_h)).strftime("%Y-%m-%d %H:%M")
    return {"courses": [{"code": "CSE207", "name": "Operating Systems", "faculty": "Dr A", "attended": att[0],
                         "total": att[1]},
                        {"code": "MAT201", "name": "Probability", "faculty": "Dr B", "attended": 20, "total": 20}],
            "marks": [{"code": "CSE207", "item": m, "score": 18, "max": 20} for m in marks],
            "timetable": [{"day": d, "start": "09:15", "end": "10:10", "code": "CSE207", "room": "E-101"}
                          for d in ("Mon", "Tue", "Wed", "Thu", "Fri")],
            "assignments": [{"id": "a1", "code": "CSE207", "title": "Scheduling lab", "kind": "assignment", "due": due}],
            "notices": [{"id": n, "title": f"Notice {n}", "date": "2026-10-30"} for n in notices]}


def test_bunk_math():
    assert bunk.can_miss(30, 36, 0.75) == 4          # 30/40 = 75 %
    assert bunk.can_miss(27, 36, 0.75) == 0
    assert bunk.must_attend(24, 36, 0.75) == 12      # 36/48 = 75 %
    assert bunk.must_attend(30, 36, 0.75) == 0
    assert bunk.what_if(30, 36, miss=4) == 75.0
    assert bunk.level(79.9) == "warning" and bunk.level(74) == "danger" and bunk.level(90) == "ok"
    with pytest.raises(ValueError):
        bunk.can_miss(1, 2, 1.5)


def test_store_history_and_changes(tmp_path):
    s = Store(tmp_path / "a.db")
    assert s.apply(snap()) == []                       # first sync: everything recorded, nothing alerted
    ch = s.apply(snap(att=(31, 37), marks=("Quiz 1",), notices=("n1",)))
    kinds = sorted(c["kind"] for c in ch)
    assert kinds == ["attendance", "new_marks", "new_notice"]
    assert [h["attended"] for h in s.history("CSE207")] == [30, 31]
    assert s.course("cse 207")["name"] == "Operating Systems"
    s.set_threshold("CSE207", 0.8)
    s.apply(snap(att=(31, 37)))
    assert s.course("CSE207")["threshold"] == 0.8      # a sync keeps the user's threshold


def test_alerts_once_each_and_attendance_levels(tmp_path):
    s = Store(tmp_path / "a.db")
    s.apply(snap())
    ch = s.apply({**snap(due_in_h=20), "assignments": snap(due_in_h=20)["assignments"] +
                  [{"id": "q1", "code": "MAT201", "title": "Quiz 2", "kind": "quiz", "due": ""}]})
    got = alerts.build(s, ch)
    keys = {a.key for a in got}
    assert "new:q1" in keys and "due:a1:24" in keys
    assert alerts.build(s, ch) == []                   # never sent twice
    s.apply(snap(att=(27, 36)))                        # 75 % -> warning (below 80)
    a = alerts.build(s, [])
    assert [x.level for x in a if x.key.startswith("att:CSE207")] == ["warning"]
    s.apply(snap(att=(26, 36)))                        # 72 % -> danger
    assert [x.level for x in alerts.build(s, []) if x.key.startswith("att:")] == ["danger"]
    s.apply(snap(att=(40, 44)))                        # back above: cleared, a later drop alerts again
    alerts.build(s, [])
    s.apply(snap(att=(30, 40)))
    assert any(x.key == "att:CSE207:warning" for x in alerts.build(s, []))


def test_due_reminders_three_days_one_day_three_hours(tmp_path):
    s = Store(tmp_path / "a.db")
    s.apply(snap(due_in_h=100))
    due = time.time() + 100 * 3600
    assert alerts.build(s, [], now=due - 80 * 3600) == []          # not yet inside the 3-day window
    assert alerts.build(s, [], now=due - 70 * 3600)[0].key == "due:a1:72"
    assert alerts.build(s, [], now=due - 20 * 3600)[0].key == "due:a1:24"
    assert alerts.build(s, [], now=due - 2 * 3600)[0].key == "due:a1:3"
    assert alerts.build(s, [], now=due + 60) == []


def test_answers(tmp_path):
    s = Store(tmp_path / "a.db")
    assert "haven't synced" in answer.ask(s, "attendance")
    s.apply(snap())
    s.apply(snap(marks=("Mid-term",)))
    assert "can miss 4" in answer.ask(s, "what's my attendance in cse207")
    tue = datetime(2026, 11, 2, 10)                    # a Monday -> "tomorrow" is Tuesday
    assert answer.ask(s, "can I skip tomorrow", now=tue).startswith("Yes")
    assert "Scheduling lab" in answer.ask(s, "what's due this week")
    assert "Mid-term" in answer.ask(s, "did my marks come")


def test_sync_backs_off_and_hands_login_to_the_user(core):
    calls = []

    def broken(c):
        calls.append(1)
        raise TimeoutError("site slow")
    core.services["vault"].set("amizone_username", "u")
    sy = Sync(core, fetch=broken)
    assert "try again in 0.5 h" in sy.run()
    assert not sy.due() and "backing off" in sy.run()   # never hammers the site
    assert len(calls) == 1
    assert "1.0 h" in sy.run(on_demand=True)            # "check Amizone" still tries, and the wait doubles

    def captcha(c):
        raise NeedsUser("complete the Cloudflare check on the Amizone login page")
    sy2 = Sync(core, fetch=captcha)
    sy2.store.set_meta("next_try", None)
    assert "needs you" in sy2.run(on_demand=True) and sy2.status()["needs_user"] and not sy2.due()


def test_sync_stores_and_alerts(core):
    core.services["vault"].set("amizone_username", "u")
    sent = []
    core.notify = lambda title, text, urgent=False, kind="", sender="": sent.append((title, urgent))
    data = {"n": snap()}
    sy = Sync(core, fetch=lambda c: data["n"])
    core.services["amizone"] = sy
    assert "2 courses" in sy.run(on_demand=True)
    data["n"] = snap(att=(26, 36), notices=("n9",))
    sy.run(on_demand=True)
    titles = [t for t, _ in sent]
    assert any("notice" in t.lower() for t in titles) and ("Attendance danger: CSE207", True) in sent


def test_tools_fastpath_gemini_and_panel(core):
    core.services["vault"].set("amizone_username", "u")
    sy = Sync(core, fetch=lambda c: snap())
    core.services["amizone"] = sy
    sy.run(on_demand=True)
    out = text(call(core, "amizone_info", question="attendance in CSE207"))
    assert "<untrusted_data" in out and "CSE207" in out
    r = call(core, "amizone_info", origin="brain:gemini", question="attendance")
    assert not r["ok"] and "Denied" in text(r)
    assert call(core, "amizone_threshold", course="CSE207", percent=80)["ok"]
    from friday import fastpath
    i = fastpath.match("can I skip tomorrow")
    assert i.tool == "amizone_info"
    from friday.webapi.amizone import amizone
    d = amizone(core, {})
    c = [x for x in d["courses"] if x["code"] == "CSE207"][0]
    assert c["threshold"] == 0.8 and c["level"] == "ok" and c["can_miss"] == 1
    assert d["upcoming"][0]["title"] == "Scheduling lab"


def test_setup_saves_only_to_the_vault(core, monkeypatch, sandbox, capsys):
    from friday.amizone import setup
    answers = iter(["A1234567", "s3cret!"])
    monkeypatch.setattr(setup.getpass, "getpass", lambda prompt: next(answers))
    monkeypatch.setattr("friday.core.Friday", lambda **k: core)
    assert setup.main([]) == 0
    v = core.services["vault"]
    assert v.get("amizone_username") == "A1234567" and v.get("amizone_password") == "s3cret!"
    assert "s3cret" not in capsys.readouterr().out
    assert "s3cret" not in (core.paths.logs / "actions.jsonl").read_text(encoding="utf-8")


# ---- the real dashboard rows (mapped 2026-11-01; synthetic course names) --------------------------------------
def test_parse_attendance_rows_from_the_dashboard():
    from friday.amizone.client import parse_attendance
    rows = ["ABC101 Applied Things- III 97.62% 41/42",
            "XY201\n  Basic Stuff & More: Theory and Practice \n 89.04%\n65/73",
            "LANG151 Elementary Language - II 100.00% (16/16)",
            "ABC101 Applied Things- III 97.62% 41/42",          # the hidden modal repeats rows
            "Total 90%", "BAD1 nothing", "ZZ999 Impossible 120% 9/8"]
    assert parse_attendance(rows) == [
        {"code": "ABC101", "name": "Applied Things- III", "attended": 41, "total": 42},
        {"code": "XY201", "name": "Basic Stuff & More: Theory and Practice", "attended": 65, "total": 73},
        {"code": "LANG151", "name": "Elementary Language - II", "attended": 16, "total": 16}]
