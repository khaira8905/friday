"""MCP server <-> local server <-> gate, the claude command line, and the fast path."""
from __future__ import annotations

import json
import subprocess
import urllib.error
import urllib.request

import pytest

from friday import fastpath, server
from friday.brain.claude_cli import DISALLOWED, child_env, pythonw
from friday.core import Task
from friday.paths import ROOT


@pytest.fixture
def live(core):
    httpd = server.start(core)
    yield core
    httpd.shutdown()


def _rpc(proc, msg: dict) -> dict:
    proc.stdin.write((json.dumps(msg) + "\n").encode())
    proc.stdin.flush()
    return json.loads(proc.stdout.readline())


def test_mcp_server_over_stdio_with_pythonw(live):
    env = {"FRIDAY_PORT": str(live.port), "FRIDAY_MCP_TOKEN": live.mcp_token, "PYTHONPATH": str(ROOT),
           "SYSTEMROOT": "C:\\Windows"}
    proc = subprocess.Popen([pythonw(), "-m", "friday.mcp_server"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, env=env)
    try:
        init = _rpc(proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                           "params": {"protocolVersion": "2025-06-18", "capabilities": {}}})
        assert init["result"]["serverInfo"]["name"] == "friday"
        tools = _rpc(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
        names = {t["name"] for t in tools}
        assert {"time_now", "read_file", "write_file"} <= names
        assert "delete_permanent" not in names
        r = _rpc(proc, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                        "params": {"name": "time_now", "arguments": {}}})["result"]
        assert not r["isError"] and r["content"][0]["text"]
        r = _rpc(proc, {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                        "params": {"name": "read_file", "arguments": {"path": r"C:\Windows\win.ini"}}})["result"]
        assert r["isError"] and "Denied" in r["content"][0]["text"]
    finally:
        proc.kill()


def _post(core, path, body, headers):
    req = urllib.request.Request(f"http://127.0.0.1:{core.port}{path}", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", **headers}, method="POST")
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def test_tokens_are_separate(live):
    # The brain-side token cannot drive user-only endpoints like switching brains.
    with pytest.raises(urllib.error.HTTPError) as e:
        _post(live, "/api/control", {"cmd": "brain", "arg": "gemini"}, {"X-Friday-Token": live.mcp_token})
    assert e.value.code == 403
    with pytest.raises(urllib.error.HTTPError):
        _post(live, "/mcp/call", {"name": "time_now"}, {"X-Friday-MCP": live.ui_token})
    assert _post(live, "/mcp/call", {"name": "time_now"}, {"X-Friday-MCP": live.mcp_token})["ok"]


def test_claude_command_is_locked_down(core, monkeypatch):
    core.port = 1
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    cmd = core.brains["claude"].command("haiku", None)
    assert cmd[cmd.index("--tools") + 1] == "WebSearch,WebFetch"
    assert "--strict-mcp-config" in cmd and "Bash" in DISALLOWED and "Write" in DISALLOWED
    assert "ANTHROPIC_API_KEY" not in child_env()
    mcp = json.loads((core.paths.run_dir / "mcp.json").read_text())
    assert mcp["mcpServers"]["friday"]["args"] == ["-m", "friday.mcp_server"]


@pytest.mark.parametrize("text,tool,args", [
    ("what time is it", "time_now", {}),
    ("Friday, kitne baje hain?", "time_now", {}),
    ("aaj ki date kya hai", "time_now", {}),
    ("volume badhao", "set_volume", {"action": "up"}),
    ("set volume to 30", "set_volume", {"action": "set", "level": 30}),
    ("lock the screen", "lock_screen", {}),
    ("open github.com", "open_url", {"url": "https://github.com"}),
    ("open notepad", "open_app", {"name": "notepad"}),
    ("downloads kholo", "open_path", None),
])
def test_fastpath_matches(core, text, tool, args):
    intent = fastpath.match(text, core)
    assert intent and intent.tool == tool
    if args is not None:
        assert intent.args == args


@pytest.mark.parametrize("text", ["open amizone and fill the feedback", "what time is my exam tomorrow",
                                  "search arxiv for transformers", "open the file report.docx"])
def test_fastpath_leaves_real_tasks_to_the_brain(core, text):
    assert fastpath.match(text, core) is None


@pytest.mark.parametrize("text,cmd", [("Friday, switch to Gemini", ("brain", "gemini")), ("/brain claude", ("brain", "claude")),
                                      ("stop", ("kill", "")), ("ruko", ("kill", "")), ("undo the last 3", ("undo", "3")),
                                      ("undo that", ("undo", "")), ("ho gaya", ("continue", ""))])
def test_control_commands(text, cmd):
    assert fastpath.control(text) == cmd


def test_fastpath_runs_without_brain(core):
    reply = core.handle(Task("what time is it"))
    assert reply.startswith("It's") and core.usage.today() == {}
