"""`python -m friday.quit` signals the daemon's named quit event."""
from __future__ import annotations

import ctypes

from friday import quit as quitmod


def test_quit_sets_the_named_event(monkeypatch):
    monkeypatch.setattr(quitmod, "EVENT_NAME", "Local\\FridayQuitTest")
    h = quitmod.create_event()
    try:
        assert ctypes.windll.kernel32.WaitForSingleObject(h, 0) != 0      # not set yet
        assert quitmod.main() == 0
        assert ctypes.windll.kernel32.WaitForSingleObject(h, 0) == 0      # set
    finally:
        ctypes.windll.kernel32.CloseHandle(h)


def test_quit_when_not_running(monkeypatch):
    monkeypatch.setattr(quitmod, "EVENT_NAME", "Local\\FridayQuitNobodyHome")
    assert quitmod.main() == 1
