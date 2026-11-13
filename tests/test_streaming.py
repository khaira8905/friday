"""Streaming replies (Claude stream-json), the live task timeline, and the claude -p tool lockdown (live)."""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from friday.core import Task
from tests.conftest import call

FAKE = r'''
import json, sys
sys.stdin.read()
ev = lambda e: print(json.dumps({"type": "stream_event", "event": e}), flush=True)
print(json.dumps({"type": "system", "subtype": "init", "tools": ["WebFetch"]}), flush=True)
ev({"type": "message_start"})
for w in ["Hel", "lo ", "the", "re"]:
    ev({"type": "content_block_delta", "delta": {"type": "text_delta", "text": w}})
print(json.dumps({"type": "result", "subtype": "success", "result": "Hello there", "session_id": "s-1"}), flush=True)
'''


def test_claude_stream_json_partials_and_result(core, tmp_path, monkeypatch):
    script = tmp_path / "fake_claude.py"
    script.write_text(FAKE, encoding="utf-8")
    brain = core.brains["claude"]
    monkeypatch.setattr(brain, "command", lambda model, session, no_tools=False: [sys.executable, str(script)])
    monkeypatch.setattr("friday.brain.claude_cli.time.time", iter(range(0, 10_000, 1)).__next__)
    core.port = 1
    parts = []
    core.on("partial", lambda task, text: parts.append(text))
    res = brain.run(Task(text="hi"))
    assert res.ok and res.text == "Hello there" and brain.sessions["desktop"][0] == "s-1"
    assert parts and parts[-1].startswith("Hel") and all(p in "Hello there" for p in parts)


def test_claude_failure_without_result_line(core, tmp_path, monkeypatch):
    script = tmp_path / "broken.py"
    script.write_text("import sys; sys.stdin.read(); print('usage limit reached', file=sys.stderr); sys.exit(1)",
                      encoding="utf-8")
    monkeypatch.setattr(core.brains["claude"], "command", lambda m, s, no_tools=False: [sys.executable, str(script)])
    core.port = 1
    res = core.brains["claude"].run(Task(text="hi"))
    assert not res.ok and res.limit_hit and "usage limit" in res.error


def test_command_streams_and_stays_locked_down(core):
    core.port = 1
    cmd = core.brains["claude"].command("haiku", None)
    assert cmd[cmd.index("--output-format") + 1] == "stream-json" and "--include-partial-messages" in cmd
    assert "--strict-mcp-config" in cmd and cmd[cmd.index("--tools") + 1] == "WebSearch,WebFetch"


def test_timeline_and_partial_in_panel_state(core):
    from friday.server import api_state
    core.current = Task(text="x")
    call(core, "time_now", origin="brain:claude")
    core.emit("partial", task=core.current.id, text="Thinking about it")
    s = api_state(core)
    assert s["steps"][-1]["tool"] == "time_now" and s["steps"][-1]["decision"] == "auto"
    assert s["partial"] == "Thinking about it"
    core.current = None
    assert api_state(core)["steps"] == []


@pytest.mark.live
def test_live_claude_sees_no_claude_ai_connectors(core):
    """With Friday's real flags, claude -p must not load the user's claude.ai connectors (Gmail, Docs...)."""
    from friday.brain.claude_cli import child_env
    core.port = 1
    cmd = core.brains["claude"].command("haiku", None)
    p = subprocess.run(cmd, input=b"Reply with just: ok", capture_output=True, cwd=str(core.paths.brain_cwd),
                       env=child_env(), timeout=150)
    init = next(json.loads(l) for l in p.stdout.decode("utf-8", "replace").splitlines()
                if l.startswith("{") and '"subtype":"init"' in l.replace(" ", ""))
    tools = set(init["tools"])
    assert tools <= {"WebFetch", "WebSearch"} | {t for t in tools if t.startswith("mcp__friday__")}
    assert [s["name"] for s in init["mcp_servers"]] == ["friday"]
