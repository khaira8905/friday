"""Phase 8: routines (smart + recorded) and the Amizone routine files."""
from __future__ import annotations

import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import yaml
from conftest import call, call_async, text, wait_pending

from friday.core import Task
from friday.paths import ROOT
from friday.recorder import build_routine
from friday.routines import load_all, replay


@pytest.fixture
def amizone(core):
    for f in (ROOT / "routines").glob("amizone_*.yaml"):
        shutil.copy(f, core.paths.routines / f.name)
    return core


def test_amizone_routines_load(amizone):
    rs = load_all(amizone.paths.routines)
    assert {"amizone_feedback", "amizone_quizzes", "amizone_daily_check"} <= set(rs)
    assert all(r.stop_before_submit for r in rs.values())
    assert "ungraded" in rs["amizone_quizzes"].prompt and rs["amizone_daily_check"].daily_at == "09:00"
    assert "amizone_feedback (smart)" in text(call(amizone, "list_routines"))


def test_missing_params_are_asked_for(amizone):
    r = call(amizone, "run_routine", name="amizone_feedback")
    assert not r["ok"] and "rating" in text(r) and "run routine amizone_feedback rating=" in text(r)


def test_smart_routine_needs_approval_and_forbids_submit(amizone):
    amizone.current = Task("do my feedback")
    try:
        t, out = call_async(amizone, "run_routine", name="amizone_feedback", params={"rating": "Excellent"})
        p = wait_pending(amizone)
        assert p["payload"]["Param: rating"] == "Excellent" and p["payload"]["Final submit"] == "left to you"
        amizone.broker.resolve(p["id"], "approve")
        t.join(5)
        body = text(out["r"])
        assert out["r"]["ok"] and '"Excellent"' in body and "do NOT press the final submit" in body
        assert amizone.current.flags["no_submit"] is True
    finally:
        amizone.current = None


def test_run_routine_command_keeps_case(amizone, monkeypatch):
    seen: list[Task] = []

    def fake_think(task: Task) -> str:
        seen.append(task)
        return "ok"
    monkeypatch.setattr(amizone, "think", fake_think)
    out: dict = {}
    cmd = Task('run routine amizone_feedback rating=5 comments="Very Good teaching"')
    th = threading.Thread(target=lambda: out.setdefault("r", amizone.handle(cmd)), daemon=True)
    th.start()
    amizone.broker.resolve(wait_pending(amizone)["id"], "approve")
    th.join(5)
    assert out["r"] == "ok"
    task = seen[0]
    assert "Very Good teaching" in task.text and task.flags["no_submit"] and task.model == "sonnet"


def test_build_routine_params_and_secrets():
    steps = [{"action": "goto", "url": "https://x.test/"},
             {"action": "fill", "selector": "#q", "value": "py", "label": "Search"},
             {"action": "fill", "selector": "#q", "value": "python", "label": "Search"},
             {"action": "fill", "selector": "#em", "value": "me@x.test", "label": "Email"},
             {"action": "handoff", "instruction": "type your Password on x.test"},
             {"action": "click", "selector": "button", "text": "Send"}]
    r = build_routine("demo", steps)
    assert [s["action"] for s in r["steps"]] == ["goto", "fill", "fill", "handoff", "click"]
    assert r["params"] == [{"name": "search", "prompt": "Search", "default": "python"},
                           {"name": "email", "prompt": "Email"}]
    assert "me@x.test" not in yaml.safe_dump(r)


FORM = """<html><head><title>Form</title></head><body><form action="/done">
<label for="topic">Topic</label><input id="topic" name="topic">
<select id="lvl" name="lvl"><option>Low</option><option>High</option></select>
<button id="go" type="submit">Submit</button></form></body></html>"""


class _Site(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        body = (FORM if self.path.startswith("/form") else "<html><body>Done</body></html>").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def test_record_then_replay_stops_before_submit(core, monkeypatch):
    monkeypatch.setenv("FRIDAY_HEADLESS", "1")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}/form"
    try:
        assert "Recording 'demo_form'" in core.control("record", "demo_form", f"record routine demo_form at {url}")
        b = core.services["browser"]

        def user_does_task():          # what the user would do by hand
            p = b.page()
            p.fill("#topic", "Graphs")
            p.locator("#topic").dispatch_event("change")
            p.select_option("#lvl", label="High")
            p.wait_for_timeout(300)
        b.run(user_does_task)
        assert "Saved routine 'demo_form'" in core.control("stop_recording")
        r = load_all(core.paths.routines)["demo_form"]
        assert [s["action"] for s in r.steps] == ["goto", "fill", "select"]
        r.steps.append({"action": "click", "selector": "#go", "text": "Submit"})
        core.current = Task("replay", flags={"no_submit": True})
        out: dict = {}
        t = threading.Thread(target=lambda: out.setdefault("r", replay(core, r, {"topic": "Trees", "lvl": "High"})))
        t.start()
        p = wait_pending(core, timeout=30)          # the select step uses browser_fill_form -> approval
        core.broker.resolve(p["id"], "approve")
        t.join(60)
        assert "stopped before the final submit" in out["r"]
        assert b.run(lambda: b.page().input_value("#topic")) == "Trees"
    finally:
        core.current = None
        b = core.services.get("browser")
        if b:
            b.close()
        httpd.shutdown()


def test_daily_routine_runs_once(amizone):
    (amizone.paths.routines / "tiny.yaml").write_text(
        "name: tiny\nkind: smart\ndaily_at: '00:00'\nmodel: haiku\nprompt: say hi\n", encoding="utf-8")
    amizone._daily_routines()
    first = amizone._queue.qsize()
    amizone._daily_routines()
    assert first >= 1 and amizone._queue.qsize() == first
