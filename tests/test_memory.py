"""Phase 4: memory (SQLite FTS5)."""
from __future__ import annotations

import json
import urllib.request

from conftest import call, call_async, text, wait_pending

from friday import server
from friday.brain.base import build_prompt
from friday.core import Task


def test_remember_and_recall(core):
    assert call(core, "remember", text="My exam for Data Structures is on 12 November", tags="exam")["ok"]
    assert call(core, "remember", text="Mujhe chai bina cheeni ke pasand hai")["ok"]
    r = text(call(core, "recall", query="when is the data structures exam"))
    assert "12 November" in r and "<untrusted_data" in r
    assert "chai" in text(call(core, "recall", query="chai"))
    assert "No matching" in text(call(core, "recall", query="volcano"))


def test_relevant_notes_go_into_claude_prompt_only(core):
    core.services["memory"].add("Favourite editor is VS Code")
    task = Task("which editor do I like?")
    assert "Favourite editor is VS Code" in build_prompt(core, task, "claude")
    assert "Favourite editor" not in build_prompt(core, task, "gemini")


def test_secrets_are_refused(core):
    for s in ("my password is hunter2", "gemini api key: AIzaSyA1234567890abcdefghijklmnopqrstu",
              "otp = 482913"):
        r = call(core, "remember", text=s)
        assert not r["ok"] and "vault" in text(r), s
    assert core.services["memory"].list() == []


def test_forget_needs_approval(core):
    mid = core.services["memory"].add("temporary note")
    t, out = call_async(core, "forget", id=mid)
    p = wait_pending(core)
    assert "temporary note" in p["payload"]["Memory"]
    core.broker.resolve(p["id"], "approve")
    t.join(3)
    assert out["r"]["ok"] and core.services["memory"].get(mid) is None


def test_gemini_cannot_read_memory(core):
    core.services["memory"].add("private fact")
    for name, args in (("recall", {"query": "private"}), ("list_memories", {})):
        r = call(core, name, origin="brain:gemini", **args)
        assert not r["ok"] and "Gemini" in text(r)


def test_panel_memory_endpoints(core):
    httpd = server.start(core)
    try:
        mid = core.services["memory"].add("panel visible note")
        h = {"X-Friday-Token": core.ui_token, "Content-Type": "application/json"}
        req = urllib.request.Request(f"http://127.0.0.1:{core.port}/api/memories?q=panel", headers=h)
        rows = json.loads(urllib.request.urlopen(req, timeout=5).read())["memories"]
        assert rows and rows[0]["text"] == "panel visible note"
        req = urllib.request.Request(f"http://127.0.0.1:{core.port}/api/memory/delete", headers=h,
                                     data=json.dumps({"id": mid}).encode())
        assert json.loads(urllib.request.urlopen(req, timeout=5).read())["ok"]
        assert core.services["memory"].get(mid) is None
        assert core.audit.tail(1)[0]["tool"] == "forget"
    finally:
        httpd.shutdown()
