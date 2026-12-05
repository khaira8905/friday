"""Watch one key held on its own, or tapped twice (Phase 41 dictation, Phase 47 screen awareness).

Windows' RegisterHotKey can't report a lone modifier being held, so this polls GetAsyncKeyState for one key (default
Right Ctrl) every 40 ms; while the key is down it also checks whether any other key or mouse button went down, so a
normal shortcut like Right Ctrl+C never starts dictation. Events on the bus:
    key_hold_start / key_hold_end / key_hold_cancel   (held >= 250 ms with nothing else pressed)
    key_double                                       (two short taps within 350 ms)
KeyMachine is the pure state machine (tested with timestamps); KeyWatch is the polling thread.
"""
from __future__ import annotations

import ctypes
import threading
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday

KEYS = {"right ctrl": 0xA3, "left ctrl": 0xA2, "right alt": 0xA5, "right shift": 0xA1, "caps lock": 0x14,
        "scroll lock": 0x91, "pause": 0x13, "insert": 0x2D}
GENERIC = {0xA3: 0x11, 0xA2: 0x11, 0xA5: 0x12, 0xA4: 0x12, 0xA1: 0x10, 0xA0: 0x10}   # VK_CONTROL etc. go down too


class KeyMachine:
    def __init__(self, hold_ms: int = 250, double_ms: int = 350):
        self.hold, self.double = hold_ms / 1000, double_ms / 1000
        self.down = False
        self.t_down = 0.0
        self.other = False
        self.holding = False
        self.last_tap: float | None = None

    def feed(self, t: float, down: bool, other_down: bool = False) -> list[str]:
        ev: list[str] = []
        if down and not self.down:                       # pressed
            self.down, self.t_down, self.other, self.holding = True, t, other_down, False
        elif down:                                       # still held
            if other_down and not self.other:
                self.other = True
                if self.holding:
                    self.holding = False
                    ev.append("key_hold_cancel")
            if not self.holding and not self.other and t - self.t_down >= self.hold:
                self.holding = True
                ev.append("key_hold_start")
        elif self.down:                                  # released
            self.down = False
            if self.holding:
                self.holding = False
                ev.append("key_hold_end")
                self.last_tap = None
            elif not self.other and t - self.t_down < self.hold:
                if self.last_tap is not None and t - self.last_tap <= self.double:
                    ev.append("key_double")
                    self.last_tap = None
                else:
                    self.last_tap = t
            else:
                self.last_tap = None
        if self.last_tap is not None and not down and t - self.last_tap > self.double:
            self.last_tap = None
        return ev


class KeyWatch:
    """The polling thread. One per Friday; `key` is a name from KEYS (pref `dictation.key`)."""

    def __init__(self, core: "Friday", key: str = "right ctrl", interval: float = 0.04):
        self.core, self.vk = core, KEYS.get(key.lower().strip(), 0xA3)
        self.ignore = {self.vk, GENERIC.get(self.vk, 0)}
        self.machine = KeyMachine()
        self.interval = interval
        self._stop = threading.Event()
        self._get = ctypes.windll.user32.GetAsyncKeyState
        self._get.restype = ctypes.c_short
        self.thread = threading.Thread(target=self._run, daemon=True, name="friday-keywatch")

    def start(self) -> "KeyWatch":
        self.thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def _is_down(self, vk: int) -> bool:
        return bool(self._get(vk) & 0x8000)

    def _other_down(self) -> bool:
        return any(self._is_down(vk) for vk in range(0x01, 0xFF) if vk not in self.ignore)

    IDLE_INTERVAL = 0.15         # Phase 48: 6-7 wake-ups a second while nothing happens (was 25)

    def _run(self) -> None:
        wait = self.IDLE_INTERVAL
        while not self._stop.wait(wait):
            try:
                state = self._get(self.vk)
                down = bool(state & 0x8000)
                idle = not down and not self.machine.down and self.machine.last_tap is None
                if not down and not self.machine.down and state & 1:   # a tap shorter than the poll: down + up
                    t = time.monotonic()
                    for ev in self.machine.feed(t - 0.05, True) + self.machine.feed(t, False):
                        self.core.emit(ev)
                    wait = self.interval
                    continue
                if idle:
                    wait = self.IDLE_INTERVAL            # one call per tick, nothing else
                    continue
                wait = self.interval                     # key down or a tap pending: 40 ms for exact timing
                other = self._other_down() if down else False
                for ev in self.machine.feed(time.monotonic(), down, other):
                    self.core.emit(ev)
            except Exception:  # noqa: BLE001 — a polling hiccup must never stop the watcher
                time.sleep(0.5)
