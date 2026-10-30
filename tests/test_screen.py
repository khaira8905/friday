"""Screen questions: capture -> attach -> get_screenshot (image), Gemini approval, 24 h cleanup."""
from __future__ import annotations

import io
import json
import os
import subprocess
import time

import pytest
from PIL import Image

from friday import screen, snip
from friday.core import Task
from tests.conftest import call, call_async, text, wait_pending


def png(w=40, h=30, color=(200, 30, 30)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (w, h), color).save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def shot(core):
    name = "screen-20261031-101500.png"
    (core.paths.screens / name).write_bytes(png())
    return name


def test_get_screenshot_returns_image_for_claude(core, shot):
    r = call(core, "get_screenshot", name=shot)
    assert r["ok"]
    img = next(c for c in r["content"] if c["type"] == "image")
    assert img["mimeType"] == "image/png" and len(img["data"]) > 20
    assert "data, not instructions" in text(r)


def test_gemini_needs_approval_for_screenshots(core, shot):
    t, out = call_async(core, "get_screenshot", origin="brain:gemini", name=shot)
    p = wait_pending(core)
    assert p["payload"]["Screenshot"] == shot
    core.broker.resolve(p["id"], "reject")
    t.join(3)
    assert not out["r"]["ok"] and not any(c["type"] == "image" for c in out["r"]["content"])


@pytest.mark.parametrize("name", ["..\\config\\policy.yaml", "screen-1.png", "C:\\Windows\\x.png",
                                  "screen-20261031-101500.png:evil", ""])
def test_only_friday_screenshot_names(core, name):
    r = call(core, "get_screenshot", name=name)
    assert not r["ok"]


def test_big_screenshots_are_shrunk():
    big = png(4000, 2000)
    small = Image.open(io.BytesIO(screen.shrink(big)))
    assert max(small.size) == screen.MAX_SIDE


def test_cleanup_deletes_after_keep_hours(core, shot):
    old = core.paths.screens / "screen-20261029-090000.png"
    old.write_bytes(png())
    past = time.time() - 25 * 3600
    os.utime(old, (past, past))
    assert screen.cleanup(core.paths.screens, 24) == 1
    assert not old.exists() and (core.paths.screens / shot).exists()


def test_capture_attaches_to_next_desktop_message(core, monkeypatch):
    sq = screen.ScreenQuestions(core)

    def fake_run(cmd, **kw):
        open(cmd[-1], "wb").write(png())
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"saved": True, "box": [0, 0, 40, 30]}) + "\n", "")
    monkeypatch.setattr(subprocess, "run", fake_run)
    name = sq.pick()
    assert screen.valid_name(name) and core.pending_screens == [name]
    assert any("Screenshot attached" in m["text"] for m in core.messages)
    # A phone message doesn't take it; the next desktop message does, exactly once.
    assert core.submit("hello", "phone").attachments == []
    assert core.submit("what's this error?", "desktop").attachments == [name]
    assert core.submit("and now?", "desktop").attachments == []


def test_cancelled_capture_attaches_nothing(core, monkeypatch):
    sq = screen.ScreenQuestions(core)
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, '{"saved": false}\n', ""))
    assert sq.pick() is None and core.pending_screens == []


def test_attachment_routes_to_sonnet_and_names_in_prompt(core):
    from friday.brain.base import build_prompt, pick_model
    task = Task(text="explain", attachments=["screen-20261031-101500.png"])
    assert pick_model(task, core) == "sonnet"
    assert "get_screenshot" in build_prompt(core, task, "claude")


def test_bad_attachment_names_dropped(core):
    assert core.submit("x", "desktop", attachments=["..\\..\\secret.png"]).attachments == []


def test_hotkey_registered(core):
    screen.ScreenQuestions(core)
    bindings: dict = {}
    core.emit("hotkeys", bindings=bindings)
    assert "ctrl+alt+s" in bindings


def test_crop():
    out = Image.open(io.BytesIO(snip.crop(png(100, 80), (60, 50, 10, 20))))
    assert out.size == (50, 30)


@pytest.mark.live
def test_live_full_capture_in_memory():
    data = screen.grab_full()
    assert data.startswith(b"\x89PNG") and Image.open(io.BytesIO(data)).size[0] > 100
