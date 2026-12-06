"""Friday's background daemon: core + local server + tray + hotkeys + the orb.

Start with:  .venv\\Scripts\\pythonw -m friday     (no console window)
The chat panel is a separate process (friday.panel) started only when needed.
"""
from __future__ import annotations

import ctypes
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

from friday import instance
from friday.panel_launcher import PanelLauncher

CREATE_NO_WINDOW = 0x08000000


def single_instance() -> bool:
    return instance.claim(instance.DAEMON)


def ticker(core: Friday, stop: threading.Event) -> None:
    """Every 30 s: reload policy if edited, write yesterday's summary, and let other parts do housekeeping."""
    last_day = date.today()
    while not stop.wait(30):
        core.policy.maybe_reload()
        if date.today() != last_day:
            core.audit.write_daily_summary(last_day, core.usage.day(last_day))
            last_day = date.today()
        core.emit("tick")


def main() -> int:
    from friday import console
    if not single_instance():           # already running: bring its panel forward instead of a second Friday
        from friday.paths import Paths
        told = instance.signal_open(Paths().run_dir)
        if console.enabled():
            print("Friday is already running" + (": its panel is coming to the front." if told else
                  " (look for the orb or the tray icon).") + "\nTo restart it: .venv\\Scripts\\python -m friday.quit, "
                  "then start it again.", file=sys.stderr)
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
    import faulthandler                       # 2026-12-06: a native crash (e.g. in the audio library) leaves every
    faulthandler.enable(file=log_file, all_threads=True)   # thread's stack in daemon.log instead of vanishing
    if core.state.get("clean_exit") is False:  # the previous run stopped without a clean quit (crash or killed)
        core.system_note("Friday restarted", "Friday stopped unexpectedly and the watchdog restarted it. Details are in "
                         "logs/daemon.log; bring them to the guardian if it keeps happening.", important=True)
    try:   # Phase 48: panels, WebView2, Ollama and helpers left from earlier runs (Friday's own only)
        from friday import cleanup
        n = cleanup.run(paths.root, paths.run_dir, paths.runtime / "panel-webview")
        if any(n.values()):
            print(f"removed leftovers from an earlier run: {n}", file=sys.stderr)
    except Exception as e:  # noqa: BLE001
        print(f"leftover check failed: {e}", file=sys.stderr)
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
    from friday.quickask import QuickAsk         # Phase 48: the default way to ask (Alt+Space or an orb click)
    quick = QuickAsk(core, open_chat=lambda: panel.open(user=True, tab="chat"))
    quick.start()
    core.services["quickask"] = quick

    def orb_click() -> None:
        if str(core.settings.get("orb.click", "quick")) == "quick":
            quick.show()
        elif panel:
            panel.open(user=True)

    orb = Orb(on_click=orb_click, position=tuple(pos) if pos else None, logical_size=osize,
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
    from friday import power, profiles
    profiles.install(core)                     # Phase 48: Eco / Balanced / Performance (auto by power source)
    from friday import heat
    heat.install(core)                         # Phase 48: sustained high CPU (or 90 °C) -> Eco for 15 min, notify once
    try:
        power.install(core)                    # Phase 48: Efficiency mode except the Friday window being typed into
    except Exception as e:  # noqa: BLE001 — never stop Friday over a priority hint
        print(f"efficiency mode unavailable: {e}", file=sys.stderr)
    from friday import soul
    soul.ensure(core)                          # FridayData/SOUL.md exists for the user to edit
    from friday import screenmem
    screenmem.get(core)                        # Phase 45: screen memory (off unless the user turns it on)
    from friday import heartbeat
    heartbeat.start(core)                      # Phase 42: every 30 min, notify or suggest only (text-only brain call)
    try:
        from friday.voice import Voice
        core.services["voice"] = Voice(core)   # registers Ctrl+Alt+F via the "hotkeys" event below
        from friday.voicenotes import notes
        notes(core)                            # Phase 40: so old voice notes are cleaned up on the tick
        from friday import dictation
        dictation.start(core, core.services["voice"])   # Phase 41: hold Right Ctrl to dictate into any app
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
        orb.set_limits(profiles.orb_fps(core), bool(core.settings.get("orb.still", False)))   # Phase 48
        orb.set_state(*orb_control.orb_state(core))
        from friday import quiet
        orb.set_countdown(quiet.progress(core))          # Phase 29: quiet-mode countdown on the orb ring

    core.on("state", refresh_orb)
    core.on("profile", refresh_orb)
    core.on("tick", refresh_orb)
    core.on("step", refresh_orb)          # browser vs thinking can change with each tool call
    core.on("voice_level", lambda level: orb.set_level(level))
    core.on("screenmem", lambda on: orb.set_recording_dot(on))       # Phase 45: red dot while screen memory records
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
        if core.services.get("ollama_server"):    # Phase 37: never leave Friday's ollama serve behind
            core.services["ollama_server"].stop()
        try:                                      # Phase 48: and nothing else of Friday's either
            from friday import cleanup
            cleanup.run(core.paths.root, core.paths.run_dir, core.paths.runtime / "panel-webview")
        except Exception:  # noqa: BLE001
            pass
        try:                                      # Phase 38: this session's MCP token doesn't outlive it
            (core.paths.run_dir / "mcp.json").unlink(missing_ok=True)
        except OSError:
            pass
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
    bindings = {core.settings.get("hotkeys.kill", "ctrl+shift+f12"): lambda: core.say(core.kill()),
                core.settings.get("hotkeys.panel", "ctrl+alt+k"): lambda: panel.open(user=True, tab="palette")}
    quick_key = str(core.settings.get("hotkeys.quick_ask", "alt+space"))
    bindings.setdefault(quick_key, quick.toggle)
    core.emit("hotkeys", bindings=bindings)   # voice and screen-question add theirs here
    hotkeys = Hotkeys(bindings)
    hotkeys.start()
    failed = hotkeys.wait_ready()
    if quick_key in failed:                   # Phase 48: Alt+Space is often PowerToys Run's: fall back, and say so
        spare = Hotkeys({"ctrl+alt+space": quick.toggle})
        spare.start()
        ok = not spare.wait_ready()
        core.state.set("quick_ask_key", "ctrl+alt+space" if ok else "")
        core.notify("Friday Quick Ask", f"{quick_key.title()} is used by another app (the ChatGPT app or PowerToys Run use it). "
                    + ("Quick Ask is on Ctrl+Alt+Space; " if ok else "Click the orb to ask; ")
                    + "change the key in Settings > General > Hotkeys.")
        failed = [f for f in failed if f != quick_key]
    else:
        core.state.set("quick_ask_key", quick_key)
    if failed:
        core.notify("Friday", "These hotkeys are taken by another app: " + ", ".join(failed))
    threading.Thread(target=lambda: core.audit.catch_up(core.usage.day), daemon=True).start()
    threading.Thread(target=ticker, args=(core, quit_event), daemon=True, name="friday-tick").start()
    from friday import quit as quitmod
    quit_handle = quitmod.create_event()   # `python -m friday.quit` sets it: a clean quit like tray → Quit
    if quit_handle:
        threading.Thread(target=lambda: (quitmod.wait(quit_handle), quit_all()), daemon=True,
                         name="friday-quit").start()
    instance.listen(core.paths.run_dir, lambda tab: panel.open(user=True, tab=tab), quit_event)  # 2nd start
    asked_tab = instance.read_request(core.paths.run_dir, max_age=120)   # 2026-12-06: the Amizone button started us
    if asked_tab:
        panel.open(user=True, tab=asked_tab)
    from friday.amizone import inbox as amizone_inbox
    amizone_inbox.listen(core, quit_event)       # Phase 36: pages from the Friday for Amizone extension
    from friday.amizone import autosync, weekly
    autosync.install(core)                       # Phase 50: sync times, Chrome at a slot, "didn't sync" warning
    core.on("tick", lambda **_: weekly.tick(core))   # Phase 50: Sunday 20:00 summary
    from friday import briefs, listen, planner, workspace
    core.on("tick", lambda **_: briefs.tick(core))   # Phase 51: morning and evening brief
    core.on("tick", lambda **_: planner.tick(core))  # Phase 51: study block reminders
    voice = core.services.get("voice")
    core.on("mic_listening", lambda on: orb.set_mic_dot(on))     # registered before the listener can start
    listen.install(core, on_wake=lambda: voice and not voice.recording and voice.toggle(),   # Phase 51 (both off
                   on_clap=lambda: workspace.open_workspace(core, open_panel=lambda: panel.open(user=True)))  # by default)
    core.emit("started")
    from friday import perf                       # Phase 48: thread names for `friday.doctor --perf`
    perf.write_threads(core.paths.run_dir)
    core.on("tick", lambda **_: perf.write_threads(core.paths.run_dir))
    if console.enabled():
        console.announce(core)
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
