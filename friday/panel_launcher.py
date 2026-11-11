"""Starts the desktop chat panel on demand, and never more than one (2026-11-06 fix).

Every way of opening the panel (orb click, tray Open, the open-panel hotkey, Telegram /open, Ctrl+K commands, a new
approval, a second start of Friday) ends up in PanelLauncher.open(). Under one lock it:
  1. records the requested tab (the page switches to it on its next poll, ~1 s);
  2. if our panel process is alive and its window exists: restores and focuses that window (instance.focus);
  3. if it is alive but still starting (no window yet): does nothing more, the new window gets the tab;
  4. if it is alive but has had no window for START_GRACE seconds (hung): kills it and starts a fresh one;
  5. if another process holds the panel mutex (a panel left from an earlier run): removes it first.
The panel process itself also refuses to start while the FridayPanel mutex is held (friday/panel.py), so two
daemons or two racing callers can still never produce two windows.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time

from friday import instance

CREATE_NO_WINDOW = 0x08000000
TITLE = "Friday panel"
START_GRACE = 20.0


def request_tab(core, tab: str = "", focus: bool = False) -> None:
    """The page applies the newest request once (by seq): switch to `tab`, "palette" opens Ctrl+K."""
    prev = getattr(core, "ui_request", None) or {}
    core.ui_request = {"seq": int(prev.get("seq", 0)) + 1, "tab": instance.clean_tab(tab), "focus": bool(focus),
                       "t": time.time()}


def ui_request(core) -> dict | None:
    r = getattr(core, "ui_request", None)
    if not r:
        return None
    return dict(r, age=round(time.time() - r["t"], 1))


class PanelLauncher:
    def __init__(self, core, orb, spawn=None, finder=None, focuser=None, clock=time.monotonic):
        self.core, self.orb, self.clock = core, orb, clock
        self.spawn = spawn or self._spawn
        self.finder = finder or (lambda pids: instance.find_window(TITLE, pids))
        self.focuser = focuser or instance.focus
        self.proc = None
        self.started_at = 0.0
        self.counts = {"spawned": 0, "focused": 0, "starting": 0, "replaced": 0}
        self._lock = threading.Lock()

    @property
    def webview_dir(self):
        return self.core.paths.runtime / "panel-webview"

    def _alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _pids(self) -> set[int]:
        pids = {self.proc.pid}
        try:
            import psutil
            pids |= {c.pid for c in psutil.Process(self.proc.pid).children(recursive=True)}
        except Exception:  # noqa: BLE001
            pass
        return pids

    def open(self, mini: bool = False, user: bool = False, tab: str = "") -> str:
        if mini:
            from friday import prefs
            prefs.set_pref(self.core, "ui.mini", True)   # the panel reads it and shrinks to mini mode
        with self._lock:
            if tab or user:
                request_tab(self.core, tab)
            if self._alive():
                hwnd = self.finder(self._pids())
                if hwnd:
                    self.focuser(hwnd)
                    self.counts["focused"] += 1
                    return "focused"
                if self.clock() - self.started_at < START_GRACE:
                    self.counts["starting"] += 1
                    return "starting"
                self._kill()                                  # alive, but no window for 20 s: hung
                self.counts["replaced"] += 1
            if instance.held_elsewhere(instance.PANEL):       # a panel from an earlier run is still around
                instance.cleanup_strays(self.core.paths.root, self.webview_dir)
            self.proc = self.spawn()
            self.started_at = self.clock()
            self.counts["spawned"] += 1
            return "spawned"

    def _spawn(self):
        from friday.brain.claude_cli import pythonw
        env = dict(os.environ, FRIDAY_PANEL="1")    # Phase 31: no HTTPS trust store needed (localhost only)
        proc = subprocess.Popen([pythonw(), "-m", "friday.panel"], stdin=subprocess.PIPE, env=env,
                                cwd=str(self.core.paths.root), creationflags=CREATE_NO_WINDOW)
        from friday import session
        cfg = {"port": self.core.port, "token": self.core.ui_token, "ticket": session.ticket(self.core),
               "orb": list(self.orb.rect()),
               "geometry": self.core.settings.get("panel.geometry", {}) or {},     # Phase 32: per monitor
               "webview_dir": str(self.webview_dir)}
        proc.stdin.write((json.dumps(cfg) + "\n").encode())
        proc.stdin.close()
        return proc

    def _kill(self) -> None:
        try:
            self.proc.kill()           # the venv launcher; its job object takes the real interpreter with it
            self.proc.wait(5)
        except Exception:  # noqa: BLE001
            pass
        instance.cleanup_strays(self.core.paths.root, self.webview_dir)

    def close(self) -> None:
        if self._alive():
            self.proc.terminate()
