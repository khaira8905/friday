"""Phase 41: dictation. The key machine (hold, cancel on another key, double tap), refusals (password fields, never-list
apps, focus moved), Roman Hinglish, cleanup options (Gemini never used), the audit log without the words, and a live
run into Notepad (-m live)."""
from __future__ import annotations

import numpy as np
import pytest

from friday.desktop import Win
from friday.dictation import Dictation, tidy
from friday.keywatch import KeyMachine


# ---- the key ----------------------------------------------------------------------------------------------------
def run(machine, steps):
    out = []
    for t, down, other in steps:
        out += machine.feed(t, down, other)
    return out


def test_hold_starts_after_250_ms_and_ends_on_release():
    assert run(KeyMachine(), [(0, True, False), (0.2, True, False), (0.26, True, False), (1.5, True, False),
                              (1.6, False, False)]) == ["key_hold_start", "key_hold_end"]


def test_a_shortcut_like_ctrl_c_never_starts_dictation():
    assert run(KeyMachine(), [(0, True, False), (0.1, True, True), (0.5, True, False), (0.6, False, False)]) == []
    assert run(KeyMachine(), [(0, True, False), (0.3, True, False), (0.4, True, True), (0.6, False, False)]) == \
        ["key_hold_start", "key_hold_cancel"]


def test_double_tap():
    assert run(KeyMachine(), [(0, True, False), (0.08, False, False), (0.2, True, False), (0.27, False, False)]) == \
        ["key_double"]
    assert run(KeyMachine(), [(0, True, False), (0.08, False, False), (0.9, True, False), (0.97, False, False)]) == []


# ---- dictation with fakes ------------------------------------------------------------------------------------------
class Focus:
    def __init__(self, app="notepad.exe", title="Untitled - Notepad", password=False):
        self.win = Win(101, title, app, 4242)
        self.ctl = {"kind": "Edit", "name": "Text editor", "password": password, "hwnd": 101}
        self.typed: list[str] = []

    def foreground(self):
        return self.win

    def focused_control(self):
        return self.ctl

    def type_text(self, text):
        self.typed.append(text)
        return len(text)


class Mic:
    def start(self, sink):
        self.sink = sink

    def stop(self):
        self.sink(np.full(16000, 0.1, dtype=np.float32))          # one second of "speech"


class Ears:
    def __init__(self, words="um send the report by friday"):
        self.words = words

    def transcribe(self, audio):
        return self.words, "en"


@pytest.fixture
def told(core, monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(core, "notify", lambda title, text, **k: seen.append(text))
    return seen


def dictate(core, focus, ears=None):
    d = Dictation(core, ears or Ears(), focus=focus, recorder=Mic())
    d.begin()
    d.end(wait=True)
    return d


def test_words_are_typed_into_the_focused_app_and_the_log_has_no_words(core):
    f = Focus()
    dictate(core, f)
    assert f.typed == ["um send the report by friday"]                   # cleanup is off by default: exact words
    log = (core.paths.logs / "actions.jsonl").read_text(encoding="utf-8")
    assert '"dictation"' in log and '"chars": 28' in log and "report" not in log


def test_password_fields_are_refused_before_recording(core, told):
    f = Focus(password=True)
    d = Dictation(core, Ears(), focus=f, recorder=Mic())
    d.begin()
    assert not d.active and not f.typed and told == ["Dictation is off in password fields."]


def test_focus_moving_to_a_password_field_while_talking_types_nothing(core, told):
    f = Focus()
    d = Dictation(core, Ears(), focus=f, recorder=Mic())
    d.begin()
    f.ctl["password"] = True
    d.end(wait=True)
    assert not f.typed and told == ["Dictation is off in password fields."]


def test_lock_screen_is_never_typed_into(core, told):
    f = Focus(app="lockapp.exe", title="Windows Default Lock Screen")
    dictate(core, f)
    assert not f.typed and "lock screen" in told[-1]


def test_never_list_apps_and_another_window_are_refused(core, told):
    f = Focus(app="powershell.exe", title="Windows PowerShell")
    dictate(core, f)
    assert not f.typed and "never list" in told[-1]
    f = Focus()
    d = Dictation(core, Ears(), focus=f, recorder=Mic())
    d.begin()
    f.win = Win(202, "Other", "notepad.exe", 1)
    d.end(wait=True)
    assert not f.typed and "focus moved" in told[-1]
    from friday.features import store
    assert store.store(core).notes()[0]["text"] == "um send the report by friday"   # kept, not lost


def test_hindi_comes_out_in_roman_and_rules_cleanup(core):
    from friday import prefs
    f = Focus()
    dictate(core, f, Ears("मैं दस मिनट लेट आऊंगा"))
    assert f.typed and not any("ऀ" <= ch <= "ॿ" for ch in f.typed[0])
    prefs.set_pref(core, "dictation.cleanup", "rules")
    f2 = Focus()
    dictate(core, f2)
    assert f2.typed == ["Send the report by friday."]
    assert tidy("uh so, I mean we meet at 5") == "So, we meet at 5."


def test_brain_cleanup_never_uses_gemini(core, monkeypatch):
    from friday import prefs
    prefs.set_pref(core, "dictation.cleanup", "brain")
    calls = []

    class B:
        sessions: dict = {}

        def run(self, task):
            calls.append(task)
            raise AssertionError("must not be called")
    monkeypatch.setitem(core.brains, "gemini", B())
    monkeypatch.setattr(type(core), "mode", property(lambda self: "gemini"))
    monkeypatch.setattr(type(core), "brain_name", property(lambda self: "gemini"))
    f = Focus()
    dictate(core, f)
    assert not calls and f.typed == ["Send the report by friday."]


def test_off_does_nothing(core):
    from friday import prefs
    prefs.set_pref(core, "dictation.enabled", False)
    f = Focus()
    d = dictate(core, f)
    assert not d.active and not f.typed


@pytest.mark.live
def test_live_dictation_into_notepad(core):
    """Real Notepad, real SendInput, real UI Automation; the words come from a fake transcriber. Skipped if Notepad is
    already open, so the user's own Notepad tabs are never touched."""
    import ctypes
    import subprocess
    import time

    import psutil

    from friday import focuswin
    from friday.desktop import UIABackend
    if focuswin.foreground() is None or focuswin.foreground().app in ("lockapp.exe", "logonui.exe"):
        pytest.skip("the screen is locked")
    if any(p.info["name"] and p.info["name"].lower() == "notepad.exe" for p in psutil.process_iter(["name"])):
        pytest.skip("Notepad is already open; not touching the user's windows")
    subprocess.Popen(["notepad.exe"])
    w = None
    try:
        for _ in range(30):
            time.sleep(0.3)
            w = next((x for x in UIABackend().windows() if x.app == "notepad.exe"), None)
            if w:
                break
        assert w, "Notepad didn't open"
        u32 = ctypes.windll.user32
        u32.keybd_event(0x12, 0, 0, 0)            # a tap of Alt lets this process move focus (foreground lock)
        u32.keybd_event(0x12, 0, 2, 0)
        u32.SetForegroundWindow(w.hwnd)
        if u32.GetForegroundWindow() != w.hwnd:
            from pywinauto import Desktop as _D
            _D(backend="uia").window(handle=w.hwnd).set_focus()   # attaches input queues to get past the lock
        time.sleep(0.8)
        if u32.GetForegroundWindow() != w.hwnd:   # never type unless OUR Notepad is in front
            pytest.skip("Windows didn't bring the test Notepad to the front; nothing was typed")
        d = Dictation(core, Ears("Friday dictation test 42"), focus=focuswin, recorder=Mic())
        d.begin()
        assert d.active, (core.paths.logs / "actions.jsonl").read_text(encoding="utf-8")[-400:]
        d.end(wait=True)
        time.sleep(0.6)
        from pywinauto import Desktop
        win = Desktop(backend="uia").window(handle=w.hwnd)
        edits = win.descendants(control_type="Document") or win.descendants(control_type="Edit")
        doc = edits[0]
        try:                                       # Windows 11 Notepad: the text is in the TextPattern, not the name
            got = doc.iface_text.DocumentRange.GetText(-1)
        except Exception:  # noqa: BLE001
            got = doc.window_text()
        assert "Friday dictation test 42" in got, got
    finally:
        if w:
            psutil.Process(w.pid).kill()            # only the Notepad this test started (none was open before)
