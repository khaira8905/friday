"""Round 9b section 4: every user-facing error is one plain sentence (what failed, what to do next); raw exceptions,
class names, tracebacks and paths never reach the chat, Telegram or the panel. The raw detail goes to the audit log."""
from __future__ import annotations

import threading

import pytest

from friday import errors
from friday.core import Task
from friday.policy import PolicyDenied
from friday.tools.base import ToolError
from tests.conftest import call, text

RAW = ("Error:", "Traceback", "\\Users\\", ".py", "WinError")


@pytest.mark.parametrize("exc, want", [
    (TimeoutError("read timed out"), "took too long"),
    (ConnectionRefusedError("[WinError 10061] refused"), "couldn't reach"),
    (PermissionError("[WinError 32] being used by another process: 'C:\\x\\state.json'"), "another program"),
    (FileNotFoundError("[Errno 2] No such file or directory: 'C:\\x.txt'"), "isn't there"),
    (KeyError("new_name"), "missing: 'new_name'"),
    (ValueError("the RAM budget must be between 1 and 8 GB"), "The RAM budget must be"),
    (RuntimeError("weird internal state 0x1f"), "friday.doctor"),
])
def test_explain_is_plain_and_says_what_to_do(exc, want):
    msg = errors.explain(exc)
    assert want in msg and msg.endswith(".")
    assert not any(r in msg for r in ("Traceback", "WinError", "Errno", type(exc).__name__ + ":"))


def test_messages_written_for_the_user_pass_through():
    assert errors.explain(ToolError("'Zoya' isn't in your contacts")) == "'Zoya' isn't in your contacts."
    assert errors.explain(PolicyDenied("the daily WhatsApp limit (20) is reached")).startswith("The daily WhatsApp")


@pytest.mark.parametrize("raw, want", [
    ("Not logged in · Please run /login", "isn't signed in"),
    ("HTTP 429: rate limit exceeded", "limit is used up"),
    ("API key not valid. Please pass a valid API key.", "Gemini key"),
    ("ollama: connection refused 127.0.0.1:11434", "local model isn't running"),
    ("claude -p timed out after 300 s", "took too long"),
    ("something nobody planned for", "didn't give an answer"),
])
def test_brain_errors(raw, want):
    assert want in errors.brain_error(raw)


def test_clean_reply_rewrites_raw_lines_and_keeps_the_rest():
    out = errors.clean_reply("Here is what happened:\nError: KeyError: 'chat_id'\nEverything else is fine.")
    assert out.startswith("Here is what happened:") and out.endswith("Everything else is fine.") and "KeyError" not in out
    tb = 'Traceback (most recent call last):\n  File "C:\\x\\a.py", line 3, in f\nValueError: bad\nDone.'
    assert "Traceback" not in errors.clean_reply(tb) and "Done." in errors.clean_reply(tb)
    assert errors.clean_reply("All good.") == "All good."


def test_a_crash_inside_a_task_reaches_the_chat_as_a_sentence(core, monkeypatch):
    def boom(task):
        raise OSError("[WinError 5] Access is denied: 'C:\\Users\\x\\data\\state.json'")
    monkeypatch.setattr(core, "handle", boom)
    threading.Thread(target=core._worker, daemon=True).start()
    core.submit("do the thing", "desktop")
    replies: list[str] = []
    for _ in range(100):
        replies = [m["text"] for m in core.messages if m["role"] == "friday"]
        if replies:
            break
        threading.Event().wait(0.05)
    assert replies and "another program" in replies[-1] and not any(r in replies[-1] for r in RAW)
    log = (core.paths.logs / "actions.jsonl").read_text(encoding="utf-8")
    assert "task_crash" in log and "WinError 5" in log                       # the raw detail is for the guardian


def test_tool_crash_is_plain_for_the_brain_and_raw_in_the_log(core):
    r = call(core, "rename_file", path="x")
    assert "missing: 'new_name'" in text(r) and "KeyError" not in text(r)
    assert "crash:rename_file" in (core.paths.logs / "actions.jsonl").read_text(encoding="utf-8")


def test_fast_path_reply_with_raw_error_is_cleaned(core, monkeypatch):
    from friday import fastpath

    class Intent:
        tool, args = "time_now", {}

        @staticmethod
        def reply(res, hinglish):
            return "Error: TypeError: unsupported operand"
    monkeypatch.setattr(fastpath, "match", lambda text, core=None: Intent)
    out = core.handle(Task("what time is it"))
    assert "TypeError" not in out and out.endswith(".")


def test_state_survives_two_processes_writing_at_once(tmp_path):
    """The doctor's vault check failed once with WinError 5 renaming state.tmp while the daemon wrote the same file:
    two writers shared one temp name and Windows refused the rename while the other had state.json open."""
    import json
    import subprocess
    import sys

    from friday.state import State
    path = tmp_path / "state.json"
    from friday.paths import ROOT
    code = (f"import sys; sys.path.insert(0, {str(ROOT)!r})\nfrom friday.state import State\ns = State({str(path)!r})\n"
            "for i in range(150): s.set('other', i)\n")
    p = subprocess.Popen([sys.executable, "-c", code], stderr=subprocess.PIPE)
    s, stop, errs = State(path), threading.Event(), []

    def reader():
        while not stop.is_set():
            try:
                with open(path, "rb") as f:
                    f.read()
            except OSError:
                pass

    r = threading.Thread(target=reader, daemon=True)
    r.start()
    try:
        for i in range(150):
            s.set("mine", i)
    except Exception as e:  # noqa: BLE001
        errs.append(e)
    stop.set()
    _, err = p.communicate(timeout=60)
    assert not errs and p.returncode == 0, (errs, err.decode()[-400:])
    assert json.loads(path.read_text(encoding="utf-8"))
    assert not list(tmp_path.glob("*.tmp"))                                   # no temp files left behind
