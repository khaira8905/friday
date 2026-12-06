"""The Friday button on Amizone pages (2026-12-06, user request): wake Friday from the extension's native host.

The user clicks the button the extension puts on s.amizone.net (a real click: button.js checks event.isTrusted). The
extension sends {"v": 1, "kind": "wake"} to the host, and the host:
  - if Friday's daemon is running: asks it to bring its panel forward on the Amizone tab (the same open request a
    second `pythonw -m friday` sends, friday/instance.py);
  - if not: leaves that open request in run\\ and starts `.venv\\Scripts\\pythonw -m friday`; the daemon reads the
    request when it starts and opens the Amizone tab.
The message carries nothing but its kind: the host always opens the Amizone tab, never a page or a command chosen by
the extension. It starts nothing but Friday itself, at most once per START_GUARD_S, with no handle to Chrome's pipes
(stdin/stdout/stderr are NUL), and outside Chrome's job object when Windows allows it, so closing Chrome doesn't close
Friday. Starting or showing Friday approves nothing: every tool still goes through the gate.
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from friday import instance
from friday.amizone import inbox

ROOT = Path(__file__).resolve().parents[2]
TAB = "amizone"
START_GUARD_S = 20.0
GUARD_FILE = "wake-start.json"
DETACHED_PROCESS, CREATE_NEW_PROCESS_GROUP, CREATE_BREAKAWAY_FROM_JOB = 0x00000008, 0x00000200, 0x01000000
CREATE_NO_WINDOW = 0x08000000
ASFW_ANY = 0xFFFFFFFF


def pythonw() -> str:
    w = ROOT / ".venv" / "Scripts" / "pythonw.exe"
    if w.exists():
        return str(w)
    exe = Path(sys.executable)
    return str(exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe)


def _env() -> dict:
    """Chrome's environment without PYTHON* variables (the host itself runs with -E for the same reason)."""
    return {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}


def start_friday(popen=subprocess.Popen) -> bool:
    """Start Friday's daemon, detached from Chrome. True if the process started."""
    cmd = [pythonw(), "-m", "friday"]
    base = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    for flags in (base | CREATE_BREAKAWAY_FROM_JOB, base):     # breakaway is refused if Chrome's job forbids it
        try:
            popen(cmd, cwd=str(ROOT), env=_env(), creationflags=flags, close_fds=True,
                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except OSError:
            continue
    return False


def _allow_foreground() -> None:
    """Chrome (in front, the user just clicked) started this host, so it may let Friday's panel come to the front."""
    try:
        ctypes.windll.user32.AllowSetForegroundWindow(ASFW_ANY)
    except (AttributeError, OSError):
        pass


def _recently_started(run_dir: Path) -> bool:
    try:
        t = float(json.loads((run_dir / GUARD_FILE).read_text(encoding="utf-8")).get("t") or 0)
    except (OSError, ValueError, AttributeError):
        return False
    return 0 <= time.time() - t < START_GUARD_S


def wake(run_dir: Path, start=None) -> dict:
    """Show Friday's Amizone tab, starting Friday first if it isn't running."""
    start = start or start_friday
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    _allow_foreground()
    if inbox.running():
        shown = instance.signal_open(run_dir, TAB)
        return {"ok": True, "friday_running": True, "started": False, "shown": shown}
    if _recently_started(run_dir):                 # a second click while Friday is still starting
        return {"ok": True, "friday_running": False, "started": False, "starting": True}
    instance.signal_open(run_dir, TAB)             # leaves run\open-request.json for the daemon to read at start
    started = start()
    if started:
        try:
            (run_dir / GUARD_FILE).write_text(json.dumps({"t": time.time()}), encoding="utf-8")
        except OSError:
            pass
    return {"ok": started, "friday_running": False, "started": started,
            **({} if started else {"error": "couldn't start Friday (try .venv\\Scripts\\pythonw -m friday)"})}
