"""Watchdog (Phase 25): restarts Friday's daemon if it dies, and says why in logs/daemon.log.

Started by the daemon as a separate small pythonw process (one per session). A clean quit (tray Quit or
`python -m friday.quit`) sets state "clean_exit"; then the watchdog exits instead of restarting. It gives up after
3 restarts within 10 minutes, so a crash loop can't spin forever.
"""
from __future__ import annotations

import ctypes
import subprocess
import sys
import time

CHECK_S = 10
MAX_RESTARTS, WINDOW_S = 3, 600


def _alive(pid: int) -> bool:
    import psutil
    try:
        p = psutil.Process(pid)
        return p.is_running() and p.status() != psutil.STATUS_ZOMBIE and "python" in p.name().lower()
    except Exception:  # noqa: BLE001
        return False


def main() -> int:
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\FridayWatchdog")
    if ctypes.windll.kernel32.GetLastError() == 183:      # another watchdog already runs
        return 0
    try:                                                  # Phase 48: Efficiency mode, below-normal priority
        from friday import power
        power.set_efficiency(None, True)
    except Exception:  # noqa: BLE001
        pass
    from friday.brain.claude_cli import pythonw
    from friday.paths import Paths
    from friday.state import State
    paths = Paths()
    state = State(paths.data / "state.json")
    restarts: list[float] = []
    while True:
        time.sleep(CHECK_S)
        if state.get("clean_exit"):
            return 0
        try:
            pid = int((paths.run_dir / "friday.pid").read_text().strip())
        except (OSError, ValueError):
            continue
        if _alive(pid):
            continue
        restarts = [t for t in restarts if time.time() - t < WINDOW_S]
        with open(paths.logs / "daemon.log", "a", encoding="utf-8") as log:
            if len(restarts) >= MAX_RESTARTS:
                log.write(f"--- watchdog {time.ctime()}: Friday died {MAX_RESTARTS} times in 10 minutes; not restarting "
                          "again. See the errors above.\n")
                return 1
            log.write(f"--- watchdog {time.ctime()}: Friday's daemon (pid {pid}) stopped without a clean quit; "
                      "restarting it.\n")
        restarts.append(time.time())
        subprocess.Popen([pythonw(), "-m", "friday"], cwd=str(paths.root), creationflags=0x08000000)
        time.sleep(15)


if __name__ == "__main__":
    sys.exit(main())
