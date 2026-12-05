"""Keep Windows from sleeping for one unattended session (user-approved 2026-12-05).

Calls SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED) so the system stays awake
(the display may still turn off). Writes its PID to FridayData\\keep_awake.pid and start/stop
times to FridayData\\keep_awake.log. Exits by itself after MAX_HOURS, or when
FridayData\\keep_awake.stop appears, and releases the request with ES_CONTINUOUS on exit.

Run:  .venv\\Scripts\\pythonw tools\\keep_awake.py
Stop: create FridayData\\keep_awake.stop (clean), or taskkill /PID <pid> (Windows drops the
      request when the process ends either way).

This is a guardian tool, not part of Friday: Friday itself never changes sleep behaviour.
"""
from __future__ import annotations

import ctypes
import os
import sys
import time
from datetime import datetime
from pathlib import Path

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
MAX_HOURS = 10.0
TICK_S = 30.0

DATA = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "FridayData"
PID_FILE = DATA / "keep_awake.pid"
LOG_FILE = DATA / "keep_awake.log"
STOP_FILE = DATA / "keep_awake.stop"


def _log(msg: str) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now().isoformat(timespec='seconds')} pid={os.getpid()} {msg}\n")


def _set_state(flags: int) -> int:
    fn = ctypes.windll.kernel32.SetThreadExecutionState
    fn.argtypes = [ctypes.c_uint32]
    fn.restype = ctypes.c_uint32
    return fn(flags)


def run(max_hours: float = MAX_HOURS, tick_s: float = TICK_S) -> str:
    """Hold the awake request until the deadline or a stop file. Returns the exit reason."""
    DATA.mkdir(parents=True, exist_ok=True)
    STOP_FILE.unlink(missing_ok=True)
    PID_FILE.write_text(str(os.getpid()), encoding="ascii")
    if _set_state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED) == 0:
        _log("start FAILED: SetThreadExecutionState returned 0")
        return "failed"
    _log(f"start (max {max_hours} h)")
    deadline = time.monotonic() + max_hours * 3600
    reason = "timeout"
    try:
        while time.monotonic() < deadline:
            if STOP_FILE.exists():
                reason = "stop-file"
                break
            time.sleep(tick_s)
    except KeyboardInterrupt:
        reason = "interrupted"
    finally:
        _set_state(ES_CONTINUOUS)
        _log(f"stop ({reason}); sleep request released")
        STOP_FILE.unlink(missing_ok=True)
        try:
            if PID_FILE.read_text(encoding="ascii").strip() == str(os.getpid()):
                PID_FILE.unlink()
        except OSError:
            pass
    return reason


if __name__ == "__main__":
    hours = float(sys.argv[1]) if len(sys.argv) > 1 else MAX_HOURS
    run(min(hours, MAX_HOURS))
