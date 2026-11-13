"""Phase 44: vision fallback. Grid geometry and overlay; every action asks (card with window, cell, text); Gemini and
non-vision local models refused; never-list, Friday's own, security, payment windows refused; never types into a
password field or an OTP; the second screenshot comes back; a live click into Notepad (-m live)."""
from __future__ import annotations

import io
import threading

import pytest
from PIL import Image

from friday import desktop, vision
from friday.desktop import Win
from friday.tools import vision as V
from tests.conftest import call, text, wait_pending


def png(w=600, h=400, color=(30, 30, 30)) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (w, h), color).save(b, "PNG")
    return b.getvalue()


class Hands:
    def __init__(self):
        self.clicks, self.fronted = [], []

    def capture(self, hwnd):
        return png(), (100, 50, 700, 450)

    def rect(self, hwnd):
        return (100, 50, 700, 450)

    def front(self, hwnd):
        self.fronted.append(hwnd)
        return True

    def click_at(self, x, y):
        self.clicks.append((x, y))


@pytest.fixture
def screen_(core, monkeypatch):
    h = Hands()
    monkeypatch.setattr(V, "HANDS", h)
    wins = {"notepad": Win(11, "Untitled - Notepad", "notepad.exe", 5),
            "bank": Win(12, "NetBanking - Pay bills - Chrome", "chrome.exe", 6),
            "shell": Win(13, "Windows PowerShell", "powershell.exe", 7)}

    def find(q):
        if str(q).lower() not in wins:
            raise LookupError(f"no open window matches '{q}'")
        return wins[str(q).lower()]
    monkeypatch.setattr(desktop, "find_window", find)
    typed: list[str] = []
    monkeypatch.setattr(V.focuswin, "foreground", lambda: wins["notepad"])
    monkeypatch.setattr(V.focuswin, "focused_control", lambda: {"password": False})
    monkeypatch.setattr(V.focuswin, "type_text", lambda t: typed.append(t) or len(t))
    h.typed = typed
    return h


def approve(core, tool, decision="approve", **args):
    out: dict = {}
    t = threading.Thread(target=lambda: out.update(r=call(core, tool, **args)), daemon=True)
    t.start()
    card = wait_pending(core)
    core.broker.resolve(card["id"], decision)
    t.join(10)
    return card, out["r"]


def test_cells_and_spots():
    assert vision.point(1200, 800, "A1", 5) == (50, 50)
    assert vision.point(1200, 800, "L8", 9) == (1180, 780)
    assert vision.point(1200, 800, "d5", 1) == (320, 420)
    for bad in ("M1", "A9", "", "A"):
        with pytest.raises(ValueError):
            vision.parse_cell(bad)


def test_overlay_keeps_the_size_and_draws_a_grid():
    out = Image.open(io.BytesIO(vision.overlay(png()))).convert("RGB")
    assert out.size == (600, 400) and out.getpixel((50, 0)) != (30, 30, 30)


def test_look_asks_and_returns_a_gridded_screenshot(core, screen_):
    card, r = approve(core, "vision_look", window="notepad")
    assert card["title"] == "Look at 'Untitled - Notepad'" and card["payload"]["App"] == "notepad.exe"
    assert r["ok"] and r["content"][0]["type"] == "image" and "A-L" in text(r)
    assert list(core.paths.screens.glob("screen-*.png"))                           # cleaned after 24 h


def test_click_asks_acts_and_looks_again(core, screen_):
    card, r = approve(core, "vision_click", window="notepad", cell="D5", spot=5)
    assert card["payload"]["Where"] == "cell D5, spot 5 of 9"
    assert r["ok"] and screen_.clicks == [(100 + 175, 50 + 225)] and r["content"][0]["type"] == "image"


def test_rejected_click_does_nothing(core, screen_):
    _, r = approve(core, "vision_click", decision="reject", window="notepad", cell="D5")
    assert not r["ok"] and not screen_.clicks


def test_type_shows_the_text_and_types_it(core, screen_):
    card, r = approve(core, "vision_type", window="notepad", cell="B2", text="Hello from vision")
    assert card["payload"]["Text"] == "Hello from vision" and r["ok"] and screen_.typed == ["Hello from vision"]


def test_password_field_and_otp_are_never_typed(core, screen_, monkeypatch):
    monkeypatch.setattr(V.focuswin, "focused_control", lambda: {"password": True})
    _, r = approve(core, "vision_type", window="notepad", cell="B2", text="secret words")
    assert not r["ok"] and "password field" in text(r) and not screen_.typed
    r = call(core, "vision_type", window="notepad", cell="B2", text="482913")
    assert not r["ok"] and "one-time code" in text(r)


@pytest.mark.parametrize("window, why", [("bank", "payment"), ("shell", "never")])
def test_refused_windows_never_reach_a_card(core, screen_, window, why):
    r = call(core, "vision_click", window=window, cell="A1")
    assert not r["ok"] and why in text(r).lower() and not core.broker.list() and not screen_.clicks


def test_gemini_and_non_vision_local_models_are_refused(core, screen_):
    r = call(core, "vision_look", origin="brain:gemini", window="notepad")
    assert not r["ok"] and not core.broker.list()
    r = call(core, "vision_look", origin="brain:local", window="notepad")
    assert not r["ok"] and "can't see images" in text(r)


def test_vision_is_ask_by_default_in_permissions():
    from friday import permissions
    assert permissions.ACTIONS["vision"][1] == "ask"
    assert all(permissions.TOOL_ACTION[t] == "vision" for t in ("vision_look", "vision_click", "vision_type"))


@pytest.mark.live
def test_live_vision_click_in_notepad(core):
    """Real Notepad, real capture and click (approved in the test). Skips when locked or Notepad is already open."""
    import subprocess
    import time

    import psutil

    from friday import focuswin
    if focuswin.foreground() is None or focuswin.foreground().app in ("lockapp.exe", "logonui.exe"):
        pytest.skip("the screen is locked")
    if any((p.info["name"] or "").lower() == "notepad.exe" for p in psutil.process_iter(["name"])):
        pytest.skip("Notepad is already open; not touching the user's windows")
    subprocess.Popen(["notepad.exe"])
    w = None
    try:
        for _ in range(30):
            time.sleep(0.3)
            w = next((x for x in desktop.UIABackend().windows() if x.app == "notepad.exe"), None)
            if w:
                break
        assert w
        card, r = approve(core, "vision_click", window=str(w.hwnd), cell="F5")
        assert r["ok"] and r["content"][0]["type"] == "image"
    finally:
        if w:
            psutil.Process(w.pid).kill()
