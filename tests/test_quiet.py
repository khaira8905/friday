"""Phase 29: Do Not Disturb, Focus, Study (Pomodoro) and Sleep."""
from __future__ import annotations

import time

import pytest

from friday import fastpath, prefs, quiet
from friday.policy import PolicyDenied


@pytest.fixture
def shown(core):
    out = []
    core.on("notify", lambda title, text: out.append((title, text)))
    return out


def test_dnd_holds_notifications_and_voice_then_summarises(core, shown):
    assert "Do Not Disturb on" in quiet.start(core, "dnd", 30)
    core.notify("Friday", "Reminder: call home", kind="reminder")
    core.notify("Friday", "Approval needed: send email")            # approvals still get through by default
    assert [t for _, t in shown] == ["Approval needed: send email"]
    voiced = []
    core.on("message", lambda msg, voice: voiced.append(voice))
    core.say("hello", voice=True)
    assert voiced == [False]
    text = quiet.stop(core)
    assert "Held back: 1" in text and core.state.get("quiet_summary")["held"][0]["text"] == "Reminder: call home"


def test_allow_lists_for_contacts_and_kinds(core, shown):
    prefs.set_pref(core, "quiet.allow_contacts", "Ansh Mehta")
    prefs.set_pref(core, "quiet.allow_kinds", "reminder")
    quiet.start(core, "focus", 30)
    core.notify("WhatsApp", "Ansh: running late", sender="Ansh Mehta")
    core.notify("WhatsApp", "Spam: offer", sender="Shop")
    core.notify("Friday", "Reminder: water", kind="reminder")
    assert [t for t, _ in shown] == ["WhatsApp", "Friday"]


def test_sleep_lets_only_alarms_and_danger_alerts_through(core, shown):
    quiet.start(core, "sleep")
    core.notify("Friday", "Approval needed", kind="approval")
    core.notify("Friday", "Reminder: x", kind="reminder")
    core.notify("Friday", "Alarm: 6:30", kind="alarm")
    core.notify("Attendance danger: CSE207", "below 75%", urgent=True, kind="amizone_danger")
    core.notify("New marks", "CSE207", kind="amizone")
    assert [t for t, _ in shown] == ["Friday", "Attendance danger: CSE207"]
    assert shown[0][1] == "Alarm: 6:30"


def test_focus_blocks_sites_and_minimises_listed_apps(core, monkeypatch):
    from friday.tools.extras import focus_check
    prefs.set_pref(core, "focus.sites", "youtube.com")
    focus_check(core, "https://www.youtube.com/watch?v=1")           # not in focus: allowed
    minimised = []
    monkeypatch.setattr(quiet, "minimise_blocked_apps", lambda c: minimised.append(1) or 0)
    quiet.start(core, "focus", 20)
    with pytest.raises(PolicyDenied):
        focus_check(core, "https://m.youtube.com/")
    assert minimised
    quiet.stop(core)
    focus_check(core, "https://youtube.com/")


def test_study_pomodoro_phases_and_log(core, shown, monkeypatch):
    monkeypatch.setattr(quiet, "minimise_blocked_apps", lambda c: 0)
    quiet.start(core, "study", 120)
    q = core.state.get("quiet")
    q["pomodoro"]["phase_end"] = time.time() - 1
    core.state.set("quiet", q)
    quiet.tick(core)
    assert "Pomodoro 1 done" in shown[-1][1] and core.state.get("quiet")["pomodoro"]["phase"] == "break"
    q = core.state.get("quiet")
    q["pomodoro"]["phase_end"] = time.time() - 1
    q["started"] -= 30 * 60
    core.state.set("quiet", q)
    quiet.tick(core)
    assert core.state.get("quiet")["pomodoro"]["phase"] == "work"
    quiet.stop(core)
    log = core.state.get("focus_log")
    assert log[-1]["mode"] == "study" and log[-1]["minutes"] >= 30 and log[-1]["pomodoros"] == 1
    s = quiet.summary(core, {"mode": "study", "held": []}, 0)
    assert s["today"] >= 30 and s["streak"] == 1


def test_session_ends_by_itself_and_orb_countdown(core):
    quiet.start(core, "dnd", 10)
    frac, color = quiet.progress(core)
    assert 0.95 < frac <= 1 and color == quiet.COLORS["dnd"]
    q = core.state.get("quiet")
    q["until"] = time.time() - 1
    core.state.set("quiet", q)
    assert quiet.current(core) is None and quiet.progress(core) is None
    quiet.tick(core)
    assert core.state.get("quiet") is None


def test_started_by_voice_text_telegram_menu_and_schedule_phrases(core):
    for text, mode in (("focus for 50 minutes", "focus"), ("do not disturb", "dnd"), ("study mode", "study"),
                       ("sleep mode", "sleep"), ("/dnd 30", "dnd")):
        c = fastpath.control(text)
        assert c and c[0] == "quiet", text
        core.control("quiet", c[1])
        assert quiet.active_mode(core) == mode
    assert "off" in core.control("quiet", "stop focus").lower()
    assert quiet.parse("focus for 2 hours") == ("focus", 120.0)
    assert fastpath.control("focus on the code please") is None
    from friday import orb_control
    items = dict((i[0], i[1]) for i in orb_control.menu(core) if isinstance(i, tuple))
    assert any(a == "quiet:sleep" for _, a, _ in items["Quiet"])


def test_amizone_danger_alert_reaches_the_phone_in_sleep_but_marks_dont(core, shown):
    from friday.amizone import alerts
    phone = []
    core.services["phone"] = type("P", (), {"reply": lambda self, t: phone.append(t)})()
    quiet.start(core, "sleep")
    alerts.send(core, [alerts.Alert("a", "danger", "Attendance danger: X", "t"),
                       alerts.Alert("b", "info", "New marks on Amizone", "t")])
    assert len(phone) == 1 and phone[0].startswith("Attendance danger")
    del core.services["phone"]
