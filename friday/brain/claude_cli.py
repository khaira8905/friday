"""Claude brain: runs the official `claude` CLI headless (`claude -p`) on the user's Pro login.

Friday never touches the OAuth token; it only runs the executable. ANTHROPIC_API_KEY and friends are
stripped from the child environment so nothing is billed per token. The only tools Claude gets are
Friday's MCP server plus WebSearch/WebFetch.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

import psutil

from friday.brain.base import LIMIT_RX, REFUSAL_RX, SYSTEM_PROMPT, BrainResult, build_prompt, pick_model

if TYPE_CHECKING:
    from friday.core import Friday, Task

CREATE_NO_WINDOW = 0x08000000

STRIP_ENV = {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT",
             "CLAUDE_CODE_SSE_PORT", "CLAUDE_AGENT_SDK_VERSION"}
BUILTIN_TOOLS = "WebSearch,WebFetch"
DISALLOWED = ("Bash,BashOutput,KillShell,Edit,MultiEdit,Write,Read,Glob,Grep,NotebookEdit,NotebookRead,"
              "Task,Agent,TodoWrite,SlashCommand,Skill,ExitPlanMode,EnterPlanMode,LS,PowerShell,Monitor")


def find_claude() -> str:
    exe = shutil.which("claude") or str(Path.home() / ".local" / "bin" / "claude.exe")
    if not os.path.exists(exe):
        raise FileNotFoundError("the claude CLI was not found on PATH")
    return exe


def child_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k.upper() not in STRIP_ENV}
    env["MCP_TOOL_TIMEOUT"] = str(6 * 3600 * 1000)   # confirmations and handoffs may wait a long time
    env["MCP_TIMEOUT"] = "30000"
    return env


def pythonw() -> str:
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return str(w if w.exists() else exe)


class ClaudeBrain:
    name = "claude"

    def __init__(self, core: "Friday"):
        self.core = core
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self.sessions: dict[str, tuple[str, float]] = {}

    # ---- config files (in %LOCALAPPDATA%\Friday\run, a deny zone for Friday's own tools) -------
    def _write_run_files(self) -> tuple[Path, Path]:
        run = self.core.paths.run_dir
        run.mkdir(parents=True, exist_ok=True)
        cfg = {"mcpServers": {"friday": {
            "type": "stdio",
            "command": pythonw(),
            "args": ["-m", "friday.mcp_server"],
            "env": {"FRIDAY_PORT": str(self.core.port), "FRIDAY_MCP_TOKEN": self.core.mcp_token,
                    "PYTHONPATH": str(self.core.paths.root)},
        }}}
        mcp = run / "mcp.json"
        mcp.write_text(json.dumps(cfg, indent=1), encoding="utf-8")
        system = run / "system_prompt.md"
        system.write_text(SYSTEM_PROMPT, encoding="utf-8")
        return mcp, system

    def _session(self, channel: str) -> str | None:
        sid, last = self.sessions.get(channel, ("", 0.0))
        idle = float(self.core.settings.get("brain.session_idle_minutes", 30)) * 60
        return sid if sid and time.time() - last < idle else None

    def command(self, model: str, session: str | None, no_tools: bool = False) -> list[str]:
        mcp, system = self._write_run_files()
        if no_tools:          # Round 9b: heartbeat and dictation cleanup only write text: no Friday server, no tools
            mcp = mcp.with_name("mcp_none.json")
            mcp.write_text('{"mcpServers": {}}', encoding="utf-8")
        tools = (["--tools", ""] if no_tools else
                 ["--tools", BUILTIN_TOOLS, "--allowedTools", "mcp__friday", "WebSearch", "WebFetch"])
        cmd = [find_claude(), "-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
               "--model", model,
               "--mcp-config", str(mcp), "--strict-mcp-config",
               *tools,
               "--disallowedTools", DISALLOWED,
               "--setting-sources", "local",
               "--permission-prompts", "none",
               "--system-prompt-file", str(system)]
        if session:
            cmd += ["--resume", session]
        return cmd

    def run(self, task: "Task") -> BrainResult:
        core = self.core
        if core.port is None:
            return BrainResult(False, error="Friday's local server is not running")
        model = pick_model(task, core)
        prompt = build_prompt(core, task, "claude")
        session = self._session(task.channel)
        try:
            cmd = self.command(model, session, no_tools=bool(task.flags.get("no_tools")))
        except FileNotFoundError as e:
            return BrainResult(False, error=str(e))
        core.count_usage(model)
        task.tried.append(f"claude -p --model {model}{' (resumed session)' if session else ''}")
        with self._lock:
            self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE, cwd=str(core.paths.brain_cwd),
                                          env=child_env(), creationflags=CREATE_NO_WINDOW)
            proc = self._proc
        try:
            data, out_s, err_s = self._read_stream(proc, prompt, task)
        finally:
            with self._lock:
                self._proc = None
        if core.cancel_event.is_set():
            return BrainResult(False, error="cancelled", model=model)
        if not data:
            msg = (err_s or out_s or f"exit code {proc.returncode}")[-600:]
            if session:
                self.sessions.pop(task.channel, None)
            return BrainResult(False, error=f"claude failed: {msg}", limit_hit=bool(LIMIT_RX.search(msg)), model=model)
        text = str(data.get("result") or "")
        if data.get("is_error") or data.get("subtype") not in (None, "success"):
            self.sessions.pop(task.channel, None)
            msg = text or str(data.get("subtype"))
            return BrainResult(False, error=msg[-600:], limit_hit=bool(LIMIT_RX.search(msg)), model=model)
        if data.get("session_id"):
            self.sessions[task.channel] = (data["session_id"], time.time())
            from friday import convo
            convo.after_turn(core, self, task.channel)            # Phase 43: compress long conversations
        return BrainResult(True, text=text.strip(), model=model, refused=bool(REFUSAL_RX.search(text[:200])))

    def _read_stream(self, proc: subprocess.Popen, prompt: str, task: "Task") -> tuple[dict, str, str]:
        """Reads `claude -p --output-format stream-json`: text deltas become "partial" events for the panel;
        the final {"type": "result"} line is returned (same fields as --output-format json)."""
        err_chunks: list[bytes] = []
        t = threading.Thread(target=lambda: err_chunks.append(proc.stderr.read()), daemon=True)
        t.start()
        proc.stdin.write(prompt.encode("utf-8"))
        proc.stdin.close()
        result: dict = {}
        text, other, last = "", [], 0.0
        for raw in proc.stdout:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("{"):
                other.append(line)
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                other.append(line)
                continue
            if d.get("type") == "result":
                result = d
            elif d.get("type") == "stream_event":
                ev = d.get("event") or {}
                if ev.get("type") == "message_start":
                    text = ""
                delta = ev.get("delta") or {}
                if ev.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
                    text += delta.get("text", "")
                    if time.time() - last > 0.15:
                        last = time.time()
                        self.core.emit("partial", task=task.id, text=text)
        proc.wait()
        t.join(5)
        return result, "\n".join(other)[-600:], b"".join(err_chunks).decode("utf-8", "replace").strip()

    def cancel(self) -> None:
        with self._lock:
            proc = self._proc
        if not proc:
            return
        try:
            parent = psutil.Process(proc.pid)
            for child in parent.children(recursive=True):
                child.kill()
            parent.kill()
        except psutil.Error:
            pass
