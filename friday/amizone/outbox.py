"""Phase 50: commands from Friday's daemon to the extension, through the native host's live port.

Daemon side: put() validates a command and drops it in %LOCALAPPDATA%\\Friday\\amizone-outbox\\cmd-<id>.json, then sets
Local\\FridayAmizoneCmd. Host side: relay() waits on that event (and looks every 2 s anyway), claims each file with an
atomic rename (so two browsers' hosts never both run it), validates it again and writes it to the extension.
connected() says whether a live port is open (a port-<pid>.json marker whose process is alive).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from friday import instance
from friday.amizone import inbox, schema

EVENT = instance.OPEN_EVENT.replace("FridayOpen", "FridayAmizoneCmd")
DEFAULT_TIMES = ["17:00", "23:00"]


def folder(runtime: Path) -> Path:
    d = Path(runtime) / "amizone-outbox"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---- the schedule the extension asks for when it connects ---------------------------------------------------------
def schedule(runtime: Path) -> list[str]:
    try:
        times = json.loads((inbox.folder(runtime) / "schedule.json").read_text(encoding="utf-8"))["times"]
        return [t for t in times if isinstance(t, str)][:6] or list(DEFAULT_TIMES)
    except (OSError, ValueError, KeyError, TypeError):
        return list(DEFAULT_TIMES)


def write_schedule(runtime: Path, times: list[str]) -> None:
    p = inbox.folder(runtime) / "schedule.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"times": list(times)}), encoding="utf-8")
    os.replace(tmp, p)


# ---- is the extension connected? ------------------------------------------------------------------------------------
def mark_port(runtime: Path, on: bool, pid: int | None = None) -> None:
    p = inbox.folder(runtime) / f"port-{pid or os.getpid()}.json"
    if on:
        p.write_text(json.dumps({"pid": pid or os.getpid(), "since": time.time()}), encoding="utf-8")
    else:
        p.unlink(missing_ok=True)


def connected(runtime: Path) -> bool:
    import psutil
    for p in inbox.folder(runtime).glob("port-*.json"):
        try:
            pid = int(json.loads(p.read_text(encoding="utf-8"))["pid"])
            if psutil.pid_exists(pid) and "python" in psutil.Process(pid).name().lower():
                return True
        except (OSError, ValueError, KeyError, psutil.Error):
            pass
        p.unlink(missing_ok=True)                        # Chrome died without closing the port
    return False


# ---- daemon: queue a command ------------------------------------------------------------------------------------------
def put(runtime: Path, cmd: dict) -> str:
    cmd = schema.validate_cmd(cmd)
    d = folder(runtime)
    tmp = d / f".{cmd['id']}.tmp"
    tmp.write_text(json.dumps(cmd), encoding="utf-8")
    os.replace(tmp, d / f"cmd-{cmd['id']}.json")
    k = instance.k32
    h = k.OpenEventW(instance.EVENT_MODIFY_STATE, False, EVENT)
    if h:
        k.SetEvent(h)
        k.CloseHandle(h)
    return cmd["id"]


def drop_stale(runtime: Path, older_than: float = 600.0) -> int:
    """Commands nobody picked up (Chrome closed) are not run hours later."""
    n = 0
    for f in folder(runtime).glob("cmd-*.json"):
        try:
            if time.time() - f.stat().st_mtime > older_than:
                f.unlink()
                n += 1
        except OSError:
            pass
    return n


# ---- host: relay commands to the extension ----------------------------------------------------------------------------
def take(runtime: Path) -> list[dict]:
    out = []
    for f in sorted(folder(runtime).glob("cmd-*.json"), key=lambda p: p.stat().st_mtime):
        claimed = f.with_name(f"{f.stem}.taken-{os.getpid()}")
        try:
            os.replace(f, claimed)                       # only one host wins the rename
        except OSError:
            continue
        try:
            out.append(schema.validate_cmd(json.loads(claimed.read_text(encoding="utf-8"))))
        except (OSError, ValueError, schema.Invalid):
            pass
        finally:
            claimed.unlink(missing_ok=True)
    return out


def relay(runtime: Path, stdout, lock, stop, log) -> None:
    from friday.amizone.native_host import write_msg
    k = instance.k32
    h = k.CreateEventW(None, False, False, EVENT)
    try:
        while not stop.is_set():
            k.WaitForSingleObject(h, 2000)
            for cmd in take(runtime):
                log(runtime, f"cmd {cmd['id']} {cmd['cmd']} ({', '.join(sorted(cmd['args'])) or 'no arguments'})")
                with lock:
                    write_msg(stdout, cmd)
    finally:
        k.CloseHandle(h)
