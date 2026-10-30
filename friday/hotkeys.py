"""Global hotkeys via Win32 RegisterHotKey (no extra packages).

Hotkeys("ctrl+shift+f12" -> fn, ...) runs a message loop on its own thread; callbacks run on short-lived threads.
"""
from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes
from typing import Callable

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
MOD = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}
MOD_NOREPEAT = 0x4000
NAMED_VK = {"space": 0x20, "enter": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09,
            "pause": 0x13, "home": 0x24, "end": 0x23, "insert": 0x2D, "delete": 0x2E}


def parse(combo: str) -> tuple[int, int]:
    mods, vk = 0, 0
    for part in combo.lower().replace(" ", "").split("+"):
        if part in MOD:
            mods |= MOD[part]
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
        elif part.startswith("f") and part[1:].isdigit() and 1 <= int(part[1:]) <= 24:
            vk = 0x70 + int(part[1:]) - 1
        elif part in NAMED_VK:
            vk = NAMED_VK[part]
        else:
            raise ValueError(f"unknown key '{part}' in hotkey '{combo}'")
    if not vk:
        raise ValueError(f"hotkey '{combo}' has no key")
    return mods, vk


class Hotkeys(threading.Thread):
    def __init__(self, bindings: dict[str, Callable[[], None]]):
        super().__init__(daemon=True, name="friday-hotkeys")
        self.bindings = bindings
        self.failed: list[str] = []
        self._tid = 0
        self._ready = threading.Event()

    def run(self) -> None:
        user32 = ctypes.windll.user32
        self._tid = ctypes.windll.kernel32.GetCurrentThreadId()
        actions: dict[int, Callable[[], None]] = {}
        for i, (combo, fn) in enumerate(self.bindings.items(), start=1):
            mods, vk = parse(combo)
            if user32.RegisterHotKey(None, i, mods | MOD_NOREPEAT, vk):
                actions[i] = fn
            else:
                self.failed.append(combo)  # usually: another app already owns it
        self._ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in actions:
                threading.Thread(target=actions[msg.wParam], daemon=True).start()
        for i in actions:
            user32.UnregisterHotKey(None, i)

    def wait_ready(self, timeout: float = 2.0) -> list[str]:
        self._ready.wait(timeout)
        return self.failed

    def stop(self) -> None:
        if self._tid:
            ctypes.windll.user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
