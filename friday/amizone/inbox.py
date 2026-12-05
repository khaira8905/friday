"""Hand-over between the extension's native host and Friday's daemon (Phase 36).

The host (a short-lived process Chrome starts for each message) validates the page and drops it into
%LOCALAPPDATA%\\Friday\\amizone-inbox\\<id>.json, then sets the Local\\FridayAmizone event. The daemon wakes up,
validates the page again (it trusts nothing it didn't check itself), parses it with friday/amizone/pages.py, applies
it to the same store as the scraper (history kept, alerts sent) and writes status.json, which the host reads back
to tell the popup what changed. If Friday isn't running, pages wait in the inbox until it starts.
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from pathlib import Path

from friday import instance
from friday.amizone import pages, schema

EVENT = instance.OPEN_EVENT.replace("FridayOpen", "FridayAmizone")
KEEP = 50
PAGE_FILE = re.compile(r"^\d+-\d+\.json$")                 # pages; res-/evt- files are the live port's (Phase 50)


def folder(runtime: Path) -> Path:
    d = Path(runtime) / "amizone-inbox"
    d.mkdir(parents=True, exist_ok=True)
    return d


def put(runtime: Path, page: dict) -> str:
    """Queue a validated page; returns its id. Oldest files beyond KEEP are dropped."""
    d = folder(runtime)
    pid = f"{time.time_ns()}-{os.getpid()}"
    tmp = d / f".{pid}.tmp"
    tmp.write_text(json.dumps(page), encoding="utf-8")
    os.replace(tmp, d / f"{pid}.json")
    queued = sorted(p for p in d.glob("*.json") if PAGE_FILE.match(p.name))
    for old in queued[:-KEEP]:
        old.unlink(missing_ok=True)
    return pid


def put_message(runtime: Path, msg: dict) -> str:
    """Phase 50: a command result or an event from the live port, for the daemon (validated again there)."""
    d = folder(runtime)
    name = f"res-{msg['id']}" if msg["kind"] == "result" else f"evt-{time.time_ns()}-{os.getpid()}"
    tmp = d / f".{name}.tmp"
    tmp.write_text(json.dumps(msg), encoding="utf-8")
    os.replace(tmp, d / f"{name}.json")
    return name


def signal() -> bool:
    k = instance.k32
    h = k.OpenEventW(instance.EVENT_MODIFY_STATE, False, EVENT)
    if not h:
        return False
    try:
        return bool(k.SetEvent(h))
    finally:
        k.CloseHandle(h)


def running() -> bool:
    """Is Friday's daemon listening for pages? (Looks for its event; does not set it.)"""
    k = instance.k32
    h = k.OpenEventW(instance.EVENT_MODIFY_STATE, False, EVENT)
    if h:
        k.CloseHandle(h)
    return bool(h)


def status(runtime: Path) -> dict:
    try:
        return json.loads((folder(runtime) / "status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_status(runtime: Path, st: dict) -> None:
    p = folder(runtime) / "status.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(st), encoding="utf-8")
    os.replace(tmp, p)


def process(core) -> list[dict]:
    """Daemon side: apply every queued page, oldest first."""
    from friday.amizone.sync import get
    sync, runtime, done = get(core), core.paths.runtime, []
    for f in sorted(folder(runtime).glob("*.json")):
        if f.name.startswith(("res-", "evt-")):               # Phase 50: the live port's results and events
            from friday.amizone import bridge
            bridge.get(core).receive(f)
            continue
        if not PAGE_FILE.match(f.name):
            continue
        page: dict = {}
        try:
            page = schema.validate(json.loads(f.read_text(encoding="utf-8")))
            snap = pages.snapshot(page)
            result = sync.apply_snapshot(snap, source="extension") if snap else {"changes": 0, "alerts": 0}
            ok, err = True, ""
        except (OSError, ValueError, KeyError, TypeError) as e:
            snap, result, ok, err = {}, {"changes": 0, "alerts": 0}, False, str(e)[:200]
        f.unlink(missing_ok=True)
        prev = status(runtime)
        st = {"id": f.stem, "ok": ok, "error": err, "page_type": page.get("page_type", ""),
              "counts": pages.counts(snap), "changes": result["changes"], "alerts": result["alerts"],
              "t": time.time(), "last_sync": time.time() if ok and snap else prev.get("last_sync"),
              "fresh": int(prev.get("fresh", 0)) + (1 if ok and result["changes"] else 0)}
        _write_status(runtime, st)
        core.audit.log("amizone_extension", {"page": st["page_type"], "counts": st["counts"]}, "-",
                       "auto" if ok else "error", err or f"{st['changes']} changes", origin="system")
        done.append(st)
    return done


def listen(core, stop: threading.Event) -> threading.Thread:
    k = instance.k32
    h = k.CreateEventW(None, False, False, EVENT)

    def loop() -> None:
        try:
            process(core)                                # pages that arrived while Friday was off
        except Exception as e:  # noqa: BLE001
            print(f"amizone inbox: {e}", file=sys.stderr)
        while not stop.is_set():
            if k.WaitForSingleObject(h, 1000) == instance.WAIT_OBJECT_0:
                try:
                    process(core)
                except Exception as e:  # noqa: BLE001 — never stop listening
                    print(f"amizone inbox: {e}", file=sys.stderr)
        k.CloseHandle(h)

    t = threading.Thread(target=loop, daemon=True, name="friday-amizone-inbox")
    t.start()
    return t


def wait_for(runtime: Path, pid: str, timeout: float = 4.0) -> dict | None:
    """Host side: the daemon's result for this page, if it arrives in time."""
    end = time.time() + timeout
    while time.time() < end:
        st = status(runtime)
        if st.get("id") == pid:
            return st
        time.sleep(0.1)
    return None
