"""Ask a running Friday to quit cleanly (same as tray → Quit):

    .venv\\Scripts\\python -m friday.quit

The daemon waits on the named event Local\\FridayQuit (only this Windows session can see it).
"""
from __future__ import annotations

import ctypes
import sys

EVENT_NAME = "Local\\FridayQuit"
EVENT_MODIFY_STATE = 0x0002
SYNCHRONIZE = 0x00100000


def create_event() -> int:
    """Daemon side: a manual-reset event, initially not set."""
    return ctypes.windll.kernel32.CreateEventW(None, True, False, EVENT_NAME)


def wait(handle: int) -> None:
    ctypes.windll.kernel32.WaitForSingleObject(handle, 0xFFFFFFFF)


def main() -> int:
    k32 = ctypes.windll.kernel32
    h = k32.OpenEventW(EVENT_MODIFY_STATE | SYNCHRONIZE, False, EVENT_NAME)
    if not h:
        print("Friday is not running.")
        return 1
    k32.SetEvent(h)
    k32.CloseHandle(h)
    print("Asked Friday to quit.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
