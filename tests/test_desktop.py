"""Desktop app tools: protected apps/titles, confirm raising, password fields, close_app.
A fake backend stands in for UI Automation; one live test drives a real native Win32 window."""
from __future__ import annotations

import pytest

from friday import desktop
from tests.conftest import call, call_async, text, wait_pending


class FakeBackend:
    def __init__(self, wins, els):
        self.wins, self.els = wins, els
        self.clicked, self.typed, self.closed = [], [], []

    def windows(self):
        return list(self.wins)

    def elements(self, w):
        return list(self.els.get(w.hwnd, []))

    def element(self, w, ref):
        for e in self.els.get(w.hwnd, []):
            if e.ref == ref:
                return e
        raise LookupError("no element")

    def click(self, w, el):
        self.clicked.append((w.hwnd, el.name))

    def type(self, w, el, t, enter=False):
        self.typed.append((w.hwnd, el.name, t, enter))

    def close(self, w):
        self.closed.append(w.hwnd)


@pytest.fixture
def fake(monkeypatch):
    wins = [desktop.Win(1, "notes.txt - Notepad", "notepad.exe", 9001),
            desktop.Win(2, "Windows PowerShell", "powershell.exe", 9002),
            desktop.Win(3, "policy.yaml - Visual Studio Code", "code.exe", 9003),
            desktop.Win(4, "Inbox - Mail", "hxoutlook.exe", 9004)]
    els = {1: [desktop.El(1, "Edit", "Text editor", "hello"), desktop.El(2, "MenuItem", "File"),
               desktop.El(3, "Button", "Save"), desktop.El(4, "Edit", "Password", password=True),
               desktop.El(5, "Edit", "Enter OTP")],
           4: [desktop.El(1, "Button", "Send"), desktop.El(2, "Button", "Bookmarks")]}
    fb = FakeBackend(wins, els)
    monkeypatch.setattr(desktop, "backend", fb)
    return fb


def test_list_marks_protected_windows(core, fake):
    out = text(call(core, "desktop_list_windows"))
    assert "<untrusted_data" in out
    line = next(l for l in out.splitlines() if "PowerShell" in l)
    assert "protected" in line
    assert "protected" not in next(l for l in out.splitlines() if "Notepad" in l)


def test_read_window_and_refs(core, fake):
    out = text(call(core, "desktop_read_window", window="notepad"))
    assert "[1] Edit 'Text editor' = 'hello'" in out and "[password]" in out


@pytest.mark.parametrize("window", ["powershell", "policy.yaml", "2"])
def test_never_apps_and_titles_denied(core, fake, window):
    r = call(core, "desktop_read_window", window=window)
    assert not r["ok"] and "never acts" in text(r)
    r = call(core, "desktop_click", window=window, ref=1)
    assert not r["ok"] and not fake.clicked


def test_plain_click_is_auto_but_send_and_save_need_approval(core, fake):
    r = call(core, "desktop_click", window="notepad", ref=2)          # "File" menu
    assert r["ok"] and fake.clicked == [(1, "File")]
    t, out = call_async(core, "desktop_click", window="mail", ref=1)  # "Send"
    p = wait_pending(core)
    assert p["payload"]["button"] == "Send" and not fake.clicked[1:]
    core.broker.resolve(p["id"], "reject")
    t.join(3)
    assert not out["r"]["ok"] and fake.clicked == [(1, "File")]
    # "Bookmarks" contains "ok" but is not an OK button.
    assert call(core, "desktop_click", window="mail", ref=2)["ok"]


def test_typing_always_confirms_and_never_into_secret_fields(core, fake):
    t, out = call_async(core, "desktop_type", window="notepad", ref=1, text="dear sir")
    p = wait_pending(core)
    assert p["payload"]["text"] == "dear sir"
    core.broker.resolve(p["id"], "approve")
    t.join(3)
    assert out["r"]["ok"] and fake.typed == [(1, "Text editor", "dear sir", False)]
    for ref in (4, 5):
        r = call(core, "desktop_type", window="notepad", ref=ref, text="1234")
        assert not r["ok"] and "never types" in text(r)
    assert len(fake.typed) == 1


def test_close_app_confirm_and_protected(core, fake):
    t, out = call_async(core, "close_app", name="notepad")
    p = wait_pending(core)
    assert p["payload"]["windows"] == ["notes.txt - Notepad"]
    core.broker.resolve(p["id"], "approve")
    t.join(3)
    assert out["r"]["ok"] and fake.closed == [1]
    r = call(core, "close_app", name="powershell")
    assert not r["ok"] and fake.closed == [1]


def test_desktop_read_blocked_for_gemini(core, fake):
    r = call(core, "desktop_read_window", origin="brain:gemini", window="notepad")
    assert not r["ok"] and "Gemini" in text(r)


# ---- live: a real native window driven through UI Automation ---------------------------------
@pytest.mark.live
def test_live_uia_on_native_window(core):
    import ctypes
    import threading
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                       wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    ready, hw = threading.Event(), {}

    def ui():
        WS_VISIBLE, WS_OVERLAPPED, WS_CHILD = 0x10000000, 0x00CF0000, 0x40000000
        top = user32.CreateWindowExW(0, "#32770", "UIA test window", WS_OVERLAPPED | WS_VISIBLE,
                                     100, 100, 360, 160, None, None, None, None)
        hw["top"] = top
        hw["edit"] = user32.CreateWindowExW(0x200, "EDIT", "", WS_CHILD | WS_VISIBLE | 0x80, 10, 10, 200, 24,
                                            top, None, None, None)
        hw["btn"] = user32.CreateWindowExW(0, "BUTTON", "Tick me", WS_CHILD | WS_VISIBLE | 0x3, 10, 50, 120, 24,
                                           top, None, None, None)
        ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    th = threading.Thread(target=ui, daemon=True)
    th.start()
    ready.wait(5)
    try:
        b = desktop.UIABackend()
        w = next(x for x in b.windows() if x.hwnd == hw["top"])
        els = b.elements(w)
        edit = next(e for e in els if e.kind == "Edit")
        box = next(e for e in els if e.name == "Tick me")
        b.type(w, edit, "typed by friday")
        b.click(w, box)
        import time
        for _ in range(20):                    # UIA Toggle on a native checkbox is posted: give it a moment
            if user32.SendMessageW(hw["btn"], 0x00F0, 0, 0) == 1:  # BM_GETCHECK
                break
            time.sleep(0.05)
        assert user32.SendMessageW(hw["btn"], 0x00F0, 0, 0) == 1
        buf = ctypes.create_unicode_buffer(64)
        user32.GetWindowTextW(hw["edit"], buf, 64)
        assert buf.value == "typed by friday"
    finally:
        user32.PostMessageW(hw["top"], 0x0010, 0, 0)
        user32.PostThreadMessageW(th.native_id, 0x0012, 0, 0)
