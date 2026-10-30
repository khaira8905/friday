"""Friday's background daemon: core + local server + tray + hotkeys + the orb.

Start with:  .venv\\Scripts\\pythonw -m friday     (no console window)
The chat panel is a separate process (friday.panel) started only when needed.
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import traceback
from datetime import date

from friday import server
from friday.brain.claude_cli import pythonw
from friday.core import Friday
from friday.hotkeys import Hotkeys
from friday.orb import Orb
from friday.tray import Tray

ERROR_ALREADY_EXISTS = 183
CREATE_NO_WINDOW = 0x08000000


def single_instance() -> bool:
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\FridayDaemon")
    return ctypes.windll.kernel32.GetLastError() != ERROR_ALREADY_EXISTS


def ticker(core: Friday, stop: threading.Event) -> None:
    """Every 30 s: reload policy if edited, write yesterday's summary, and let other parts do housekeeping."""
    last_day = date.today()
    while not stop.wait(30):
        core.policy.maybe_reload()
        if date.today() != last_day:
            core.audit.write_daily_summary(last_day, core.usage.day(last_day))
            last_day = date.today()
        core.emit("tick")


class PanelLauncher:
    """Starts the chat panel process on demand; brings it forward if it is already open."""

    def __init__(self, core: Friday, orb: Orb):
        self.core, self.orb = core, orb
        self.proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def open(self) -> None:
        with self._lock:
            if self.proc and self.proc.poll() is None:
                hwnd = ctypes.windll.user32.FindWindowW(None, "Friday panel")
                if hwnd:
                    ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                    ctypes.windll.user32.SetForegroundWindow(hwnd)
                return
            self.proc = subprocess.Popen([pythonw(), "-m", "friday.panel"], stdin=subprocess.PIPE,
                                         cwd=str(self.core.paths.root), creationflags=CREATE_NO_WINDOW)
            cfg = {"port": self.core.port, "token": self.core.ui_token, "orb": list(self.orb.rect())}
            self.proc.stdin.write((json.dumps(cfg) + "\n").encode())
            self.proc.stdin.close()

    def close(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


def main() -> int:
    if not single_instance():
        return 0
    core = Friday()
    sys.stderr = open(core.paths.logs / "daemon.log", "a", encoding="utf-8", buffering=1)  # pythonw has no console
    print(f"--- start {time.ctime()}", file=sys.stderr)
    server.start(core)
    (core.paths.run_dir / "friday.pid").write_text(str(os.getpid()), encoding="utf-8")
    quit_event = threading.Event()

    panel: PanelLauncher | None = None
    orb = Orb(on_click=lambda: panel and panel.open())
    panel = PanelLauncher(core, orb)
    core.services["panel"] = panel
    try:
        from friday.voice import Voice
        core.services["voice"] = Voice(core)   # registers Ctrl+Alt+F via the "hotkeys" event below
    except ImportError as e:
        print(f"voice disabled: {e}", file=sys.stderr)
    try:
        from friday.screen import ScreenQuestions
        core.services["screen"] = ScreenQuestions(core)   # registers Ctrl+Alt+S, deletes old screenshots
    except ImportError as e:
        print(f"screen questions disabled: {e}", file=sys.stderr)
    try:
        from friday.telegram import start_remote
        if start_remote(core) is None:
            print("phone remote off (run: python -m friday.telegram.setup)", file=sys.stderr)
    except Exception as e:  # noqa: BLE001 — the remote is optional; Friday runs without it
        print(f"phone remote disabled: {e}", file=sys.stderr)

    def refresh_orb(**_) -> None:
        pending = len(core.broker.list())
        mood = ("paused" if core.paused else "attention" if pending or core.handoff_info
                else "busy" if core.current else "idle")
        orb.set_state(mood, pending, core.brain_name == "gemini")

    core.on("state", refresh_orb)
    core.on("pending", lambda kind, data: (refresh_orb(), panel.open() if kind == "new" else None))
    core.on("handoff", lambda **_: panel.open())

    def quit_all() -> None:
        quit_event.set()
        core.kill()
        panel.close()
        tray.stop()
        hotkeys.stop()
        orb.close()

    tray = Tray(core, panel.open, quit_all)
    tray.run_detached()
    orb.start()
    orb.wait_ready()
    refresh_orb()
    bindings = {core.settings.get("hotkeys.kill", "ctrl+shift+f12"): lambda: core.say(core.kill())}
    core.emit("hotkeys", bindings=bindings)   # voice and screen-question add theirs here
    hotkeys = Hotkeys(bindings)
    hotkeys.start()
    failed = hotkeys.wait_ready()
    if failed:
        core.notify("Friday", "These hotkeys are taken by another app: " + ", ".join(failed))
    threading.Thread(target=lambda: core.audit.catch_up(core.usage.day), daemon=True).start()
    threading.Thread(target=ticker, args=(core, quit_event), daemon=True, name="friday-tick").start()
    from friday import quit as quitmod
    quit_handle = quitmod.create_event()   # `python -m friday.quit` sets it: a clean quit like tray → Quit
    if quit_handle:
        threading.Thread(target=lambda: (quitmod.wait(quit_handle), quit_all()), daemon=True,
                         name="friday-quit").start()
    core.emit("started")
    try:
        quit_event.wait()
    except Exception:  # noqa: BLE001
        traceback.print_exc(file=sys.stderr)
    finally:
        if not quit_event.is_set():
            quit_all()
    return 0


if __name__ == "__main__":
    sys.exit(main())
