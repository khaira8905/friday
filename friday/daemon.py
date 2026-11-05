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

    def open(self, mini: bool = False, user: bool = False) -> None:   # user: same behaviour here (see console.py)
        if mini:
            from friday import prefs
            prefs.set_pref(self.core, "ui.mini", True)   # the panel reads it and shrinks to mini mode
        with self._lock:
            if self.proc and self.proc.poll() is None:
                hwnd = ctypes.windll.user32.FindWindowW(None, "Friday panel")
                if hwnd:
                    ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                    ctypes.windll.user32.SetForegroundWindow(hwnd)
                return
            env = dict(os.environ, FRIDAY_PANEL="1")    # Phase 31: no HTTPS trust store needed (localhost only)
            self.proc = subprocess.Popen([pythonw(), "-m", "friday.panel"], stdin=subprocess.PIPE, env=env,
                                         cwd=str(self.core.paths.root), creationflags=CREATE_NO_WINDOW)
            cfg = {"port": self.core.port, "token": self.core.ui_token, "orb": list(self.orb.rect()),
                   "geometry": self.core.settings.get("panel.geometry", {}) or {}}   # Phase 32: per monitor
            self.proc.stdin.write((json.dumps(cfg) + "\n").encode())
            self.proc.stdin.close()

    def close(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


def main() -> int:
    from friday import console
    if not single_instance():
        if console.enabled():
            print("Friday is already running (look for the orb or the tray icon).\n"
                  "Quit it first (tray -> Quit Friday, or: .venv\\Scripts\\python -m friday.quit), then run start.bat "
                  "again.", file=sys.stderr)
            return 2
        return 0
    from friday.config_check import check_policy, check_settings
    from friday.paths import Paths
    paths = Paths()
    problem = check_policy(paths.policy_file, paths.folders)
    if problem:   # never run without a valid policy: explain instead of crashing
        with open(paths.logs / "daemon.log", "a", encoding="utf-8") as log:
            log.write(f"--- {time.ctime()}: not starting. {problem}\n")
        ctypes.windll.user32.MessageBoxW(None, problem + "\n\nFix it (or restore config\\policy.yaml.bak) and start "
                                         "Friday again.", "Friday can't start", 0x10)
        return 1
    core = Friday(paths)
    for warning in check_settings(paths.settings_file):
        core.notify("Friday settings", warning)
    log_file = open(core.paths.logs / "daemon.log", "a", encoding="utf-8", buffering=1)
    sys.stderr = console.Tee(sys.__stderr__, log_file) if console.enabled() else log_file  # pythonw has no console
    print(f"--- start {time.ctime()}", file=sys.stderr)
    server.start(core)
    (core.paths.run_dir / "friday.pid").write_text(str(os.getpid()), encoding="utf-8")
    core.state.set("clean_exit", False)
    subprocess.Popen([pythonw(), "-m", "friday.watchdog"], cwd=str(core.paths.root),
                     creationflags=CREATE_NO_WINDOW)   # restarts the daemon if it ever dies (one per session)
    core.recover_tasks()                              # unfinished tasks: resume queued, mark running as failed
    core.jobs.run_due()                               # Phase 31: jobs missed while off run once, now
    quit_event = threading.Event()

    from friday import orb_control, prefs
    panel: PanelLauncher | None = None

    def on_moved(x: int, y: int) -> None:
        try:
            prefs.set_pref(core, "orb.position", [x, y])
        except ValueError:
            pass

    def on_drop(paths: list[str]) -> None:
        if orb_control.drop_files(core, paths):
            panel.open(user=True)

    pos = core.settings.get("orb.position")
    from friday import orb_art
    orb_art.set_cache_dir(core.paths.runtime / "orb-cache")
    theme, accent, osize, olook, acc2, acc3 = orb_control.look(core)
    orb_art.set_theme(theme, accent, acc2, acc3)
    orb_art.set_look(olook)
    orb = Orb(on_click=lambda: panel and panel.open(user=True), position=tuple(pos) if pos else None, logical_size=osize,
              on_double_click=lambda: core.services.get("voice") and core.services["voice"].toggle(),
              on_drop=on_drop, on_moved=on_moved, menu=lambda: orb_control.menu(core),
              on_menu=lambda action: orb_control.run_menu(core, action, open_panel=lambda mini=False: panel.open(mini, user=True),
                                                          hide_orb=lambda: orb.set_hidden(True), quit_all=quit_all))
    orb.look = olook
    orb.hover_text = lambda: orb_control.hover_text(core)
    orb.ring_actions = lambda action: orb_control.run_menu(core, action, open_panel=lambda mini=False: panel.open(mini, user=True),
                                                           hide_orb=lambda: orb.set_hidden(True), quit_all=quit_all)
    panel = console.BrowserPanel(core) if console.enabled() else PanelLauncher(core, orb)   # start.bat: browser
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
    try:
        from friday.features.desk import start_watchers
        start_watchers(core)              # clipboard history (text only; password managers excluded)
    except Exception as e:  # noqa: BLE001
        print(f"clipboard history disabled: {e}", file=sys.stderr)

    current_look = {"v": orb_control.look(core)}

    def refresh_orb(**_) -> None:
        new_look = orb_control.look(core)
        if new_look != current_look["v"]:            # theme or size changed in Settings: live preview
            current_look["v"] = new_look
            orb.set_look(*new_look)
            threading.Thread(target=orb_art.warm, args=(orb.size,), daemon=True).start()
        orb.set_state(*orb_control.orb_state(core))
        from friday import quiet
        orb.set_countdown(quiet.progress(core))          # Phase 29: quiet-mode countdown on the orb ring

    core.on("state", refresh_orb)
    core.on("tick", refresh_orb)
    core.on("step", refresh_orb)          # browser vs thinking can change with each tool call
    core.on("voice_level", lambda level: orb.set_level(level))
    core.on("speech_word", lambda **_: orb.kick())
    core.on("task_error", lambda **_: orb.flash_error())
    core.services["orb"] = orb
    core.on("pending", lambda kind, data: (refresh_orb(), panel.open() if kind == "new" else None))
    core.on("handoff", lambda **_: panel.open())
    core.on("sending", lambda **info: panel.open() if info.get("channel") != "phone" else None)   # Undo toast

    def quit_all() -> None:
        core.state.set("clean_exit", True)        # the watchdog stops instead of restarting
        core.shutdown(10)                         # Phase 35: let the running task finish or save it
        quit_event.set()
        core.kill()
        panel.close()
        tray.stop()
        hotkeys.stop()
        orb.close()

    if console.enabled():   # start.bat: Ctrl+C / closing the window quits cleanly
        console.on_close(quit_all, lambda: core.state.set("clean_exit", True))

    tray = Tray(core, lambda *a, **k: panel.open(*a, user=True, **k), quit_all)
    tray.run_detached()
    orb.start()
    threading.Thread(target=lambda: (orb.wait_ready(), orb_art.warm(orb.size)), daemon=True,
                     name="friday-orb-warm").start()   # first run renders and caches every state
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
    if console.enabled():
        console.announce(core.port, core.ui_token)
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
