"""Console mode (start.bat): Friday runs in a terminal window and its panel opens in the default browser.

Turned on by the environment variable FRIDAY_CONSOLE=1 (start.bat sets it). Everything else is the normal daemon:
same orb, tray, hotkeys, gate and policy. Differences:
- log lines go to the terminal as well as logs/daemon.log;
- the panel opens in the browser with a one-time ticket (127.0.0.1, random port); no secret is ever printed;
- Ctrl+C or closing the terminal window quits Friday cleanly (the watchdog doesn't restart it in the background).
"""
from __future__ import annotations

import ctypes
import os
import sys
import threading
import webbrowser
from typing import Callable, TextIO

CTRL_C, CTRL_BREAK, CTRL_CLOSE = 0, 1, 2


def enabled() -> bool:
    return os.environ.get("FRIDAY_CONSOLE") == "1"


class Tee:
    """Writes to the terminal and to the log file."""

    def __init__(self, *streams: TextIO | None):
        self.streams = [s for s in streams if s is not None]

    def write(self, text: str) -> int:
        for s in self.streams:
            try:
                s.write(text)
                s.flush()
            except (OSError, ValueError):
                pass
        return len(text)

    def flush(self) -> None:
        for s in self.streams:
            try:
                s.flush()
            except (OSError, ValueError):
                pass


def panel_url(core) -> str:
    """Phase 38: a one-time ticket, never the token (friday/session.py)."""
    from friday import session
    return session.panel_url(core)


def announce(core, open_browser: bool = True, opener: Callable[[str], object] = webbrowser.open) -> str:
    """Says Friday is up and opens the panel. Nothing secret is printed: the address shown has no ticket, and works
    in the browser Friday opened (its reload cookie); anywhere else the orb or the tray icon opens the panel."""
    plain = f"http://127.0.0.1:{core.port}/ui"
    term = sys.__stderr__                    # the terminal only, never logs/daemon.log
    if term is not None:
        print("\n  Friday is running.", file=term)
        print(f"  Panel: {plain}  (opened for you; click the orb or the tray icon to open it again)", file=term)
        print("  Press Ctrl+C here (or close this window) to quit.\n", file=term, flush=True)
    if open_browser:
        opener(panel_url(core))
    return plain


LIVE_S = 10.0   # an open panel tab polls /api/state every 0.9 s (4 s when hidden); quiet this long = no tab open


class BrowserPanel:
    """Stands in for the desktop panel window in console mode: the panel opens as a browser tab.

    One tab only (2026-11-06 fix: every orb/tray click used to open another tab). While a panel tab is polling, any
    open (orb, tray, hotkey, Telegram /open, approvals) is sent to that tab instead: it switches to the requested tab
    and asks the browser to bring it forward (browsers may only flash it). A new tab opens only when none is live.
    """

    def __init__(self, core, opener: Callable[[str], object] = webbrowser.open, clock=None):
        import time
        self.core, self.opener, self.clock = core, opener, clock or time.monotonic
        self._lock = threading.Lock()

    def tab_open(self) -> bool:
        seen = getattr(self.core, "ui_seen", None)
        return seen is not None and self.clock() - seen < LIVE_S

    def open(self, mini: bool = False, user: bool = False, tab: str = "") -> str:
        from friday.panel_launcher import request_tab
        if mini:
            from friday import prefs
            prefs.set_pref(self.core, "ui.mini", True)   # the page reads it and switches to mini mode
        with self._lock:
            if self.tab_open():
                if user or tab:
                    request_tab(self.core, tab, focus=True)
                return "focused"
            if tab or user:
                request_tab(self.core, tab)
            self.core.ui_seen = self.clock()  # counts as live from now: a burst of events opens one tab, not five
            self.opener(panel_url(self.core))
            return "spawned"

    def close(self) -> None:   # browser tabs are the user's; the link stops working once Friday quits
        pass


_handler_ref = None   # keeps the ctypes callback alive


def on_close(quit_all: Callable[[], None], mark_clean: Callable[[], None]) -> None:
    """Ctrl+C / Ctrl+Break / closing the window -> a clean quit, like tray -> Quit."""
    global _handler_ref
    started = threading.Event()

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_uint)
    def handler(kind: int) -> bool:
        if kind not in (CTRL_C, CTRL_BREAK, CTRL_CLOSE):
            return False
        mark_clean()                       # first, so the watchdog never restarts Friday behind the user's back
        if not started.is_set():
            started.set()
            print("\n  Quitting Friday...", file=sys.stderr)
            threading.Thread(target=quit_all, daemon=True, name="friday-console-quit").start()
        if kind == CTRL_CLOSE:             # Windows ends the process ~5 s after this; give the quit that time
            threading.Event().wait(4.5)
        return True

    _handler_ref = handler
    ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, True)
