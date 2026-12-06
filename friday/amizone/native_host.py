"""Native-messaging host for the "Friday for Amizone" extension (Phase 36).

Chrome (or Brave) starts this through extension\\host\\friday_amizone_host.bat when the extension calls
chrome.runtime.sendNativeMessage("com.friday.amizone", ...). Only the extension ID in the host manifest's
allowed_origins can start it (registered by friday/amizone/extension_setup.py); the origin Chrome passes as the first
argument is checked again here.

Protocol: each message is a 4-byte little-endian length and that many bytes of UTF-8 JSON, both ways. Messages
bigger than schema.MAX_BYTES are refused without being read. Every message is validated (friday/amizone/schema.py)
before anything else looks at it; a page is then queued for Friday's daemon (friday/amizone/inbox.py), which
validates it again, stores it and sends alerts. The host never calls a brain and never opens a network connection.

Phase 50, the live port: when the extension connects with chrome.runtime.connectNative and says "hello", this process
stays up while Chrome runs. It then also relays Friday's commands: the daemon drops cmd-<id>.json into
%LOCALAPPDATA%\\Friday\\amizone-outbox and sets Local\\FridayAmizoneCmd; the host claims the file (an atomic rename, so
two browsers never both run it), validates it (schema.validate_cmd) and writes it to the extension. Results and events
from the extension go back to the daemon's inbox as res-<id>.json / evt-<time>.json. Every command is logged here
(names of the arguments only, never their values) and in Friday's audit log. A port-<pid>.json marker says the
extension is connected; it is removed when Chrome closes the port.
"""
from __future__ import annotations

import json
import os
import struct
import sys
import threading
import time
from pathlib import Path

from friday.amizone import inbox, outbox, pages, schema

HOST_NAME = "com.friday.amizone"


class TooBig(ValueError):
    pass


def read_msg(stream) -> bytes | None:
    head = stream.read(4)
    if not head:
        return None
    if len(head) < 4:
        raise schema.Invalid("truncated message header")
    (n,) = struct.unpack("<I", head)
    if n > schema.MAX_BYTES:
        raise TooBig(f"message too big ({n} bytes > {schema.MAX_BYTES})")
    data = stream.read(n)
    if len(data) < n:
        raise schema.Invalid("truncated message")
    return data


def write_msg(stream, obj: dict) -> None:
    b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    stream.write(struct.pack("<I", len(b)) + b)
    stream.flush()


def _public_status(st: dict) -> dict:
    keys = ("ok", "error", "page_type", "counts", "changes", "alerts", "t", "last_sync", "fresh")
    return {k: st[k] for k in keys if k in st}


def handle(raw: bytes, runtime: Path, wait: float = 4.0) -> dict:
    try:
        msg = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {"ok": False, "error": "not a JSON message"}
    try:
        msg = schema.validate(msg)
    except schema.Invalid as e:
        return {"ok": False, "error": str(e)}
    out = _handle(msg, runtime, wait)
    if out is not None and "rid" in msg:
        out["rid"] = msg["rid"]
    return out


def _handle(msg: dict, runtime: Path, wait: float) -> dict | None:
    if msg["kind"] == "hello":
        return {"ok": True, "host": HOST_NAME, "friday_running": inbox.running(), "times": outbox.schedule(runtime),
                "status": _public_status(inbox.status(runtime))}
    if msg["kind"] in ("result", "event"):                 # from the live port: hand to Friday, no reply needed
        inbox.put_message(runtime, msg)
        inbox.signal()
        _log(runtime, f"{msg['kind']} {msg.get('id') or msg.get('event')} " + ("ok" if msg.get("ok", True) else
                                                                                 f"failed: {msg.get('error', '')}"))
        return {"ok": True} if "rid" in msg else None
    if msg["kind"] == "ping":
        return {"ok": True, "host": HOST_NAME, "friday_running": inbox.running(),
                "status": _public_status(inbox.status(runtime))}
    if msg["kind"] == "status":
        return {"ok": True, "friday_running": inbox.running(), "status": _public_status(inbox.status(runtime))}
    if msg["kind"] == "wake":                              # the Friday button on an Amizone page (2026-12-06)
        from friday.amizone import wake
        out = wake.wake(runtime / "run")
        _log(runtime, "wake: " + ("Friday shown" if out.get("friday_running") else "Friday started"
                                  if out.get("started") else "Friday is starting" if out.get("starting")
                                  else f"failed: {out.get('error', '')}"))
        return out
    snap = pages.snapshot(msg)
    if not snap:
        return {"ok": True, "page_type": msg["page_type"], "counts": {}, "queued": False,
                "note": "nothing Friday knows how to read on this page"}
    pid = inbox.put(runtime, msg)
    told = inbox.signal()
    result = inbox.wait_for(runtime, pid, wait) if told else None
    out = {"ok": True, "page_type": msg["page_type"], "counts": pages.counts(snap), "queued": result is None,
           "friday_running": told}
    _log(runtime, f"page {msg['page_type']} {pages.counts(snap)} " + ("stored by Friday" if result and result.get("ok")
                   else "queued (Friday is running but busy)" if told else "queued (Friday is not running)"))
    if result:
        out.update(changes=result.get("changes", 0), alerts=result.get("alerts", 0), stored=result.get("ok", False),
                   status=_public_status(result))
    return out


def allowed_origin(argv: list[str], ids: list[str]) -> bool:
    origin = next((a for a in argv if a.startswith("chrome-extension://")), "")
    return any(origin.rstrip("/") == f"chrome-extension://{i}" for i in ids)


def _log(runtime: Path, text: str) -> None:
    try:
        p = inbox.folder(runtime) / "host.log"
        if p.exists() and p.stat().st_size > 200_000:
            p.write_text("", encoding="utf-8")
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text[:300]}\n")
    except OSError:
        pass


def main(argv: list[str] | None = None, stdin=None, stdout=None, runtime: Path | None = None,
         allowed: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    stdin, stdout = stdin or sys.stdin.buffer, stdout or sys.stdout.buffer
    if runtime is None:
        from friday.paths import Paths
        runtime = Paths().runtime
    if allowed is None:
        from friday.amizone.extension_setup import allowed_ids
        allowed = allowed_ids()
    if not allowed_origin(argv, allowed):
        _log(runtime, f"refused: caller {argv[:1]} is not the Friday for Amizone extension")
        write_msg(stdout, {"ok": False, "error": "this host only talks to the Friday for Amizone extension"})
        return 1
    lock, stop, relay = threading.Lock(), threading.Event(), None
    try:
        while True:
            try:
                raw = read_msg(stdin)
            except (TooBig, schema.Invalid) as e:          # can't trust the rest of the stream: answer and stop
                _log(runtime, f"refused: {e}")
                with lock:
                    write_msg(stdout, {"ok": False, "error": str(e)})
                return 1
            if raw is None:
                return 0
            reply = handle(raw, runtime)
            if reply is not None and not reply.get("ok"):
                _log(runtime, f"refused: {reply.get('error')}")
            if reply is not None:
                with lock:
                    write_msg(stdout, reply)
            if relay is None and reply is not None and "times" in reply:     # the live port said hello
                outbox.mark_port(runtime, True)
                relay = threading.Thread(target=outbox.relay, args=(runtime, stdout, lock, stop, _log), daemon=True)
                relay.start()
                _log(runtime, f"live port open (pid {os.getpid()})")
    finally:
        stop.set()
        if relay is not None:
            outbox.mark_port(runtime, False)
            _log(runtime, "live port closed")


if __name__ == "__main__":
    sys.exit(main())
