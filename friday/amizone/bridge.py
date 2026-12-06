"""Phase 50: Friday's side of the live link to the "Friday for Amizone" extension.

send(cmd, args) queues a command (outbox.put), waits for the extension's answer (a res-<id>.json the host drops in the
inbox) and returns it. Every command goes to the audit log with the names of its arguments only (a password never
reaches a log). Events from the extension (sync started/done/failed, logged out, a Cloudflare or CAPTCHA check) become
plain notifications; a human check is always handed to the user, never retried behind their back.
"""
from __future__ import annotations

import json
import secrets
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

from friday.amizone import outbox, schema

if TYPE_CHECKING:
    from friday.core import Friday

NOTIFY_EVERY_S = 6 * 3600
NOT_CONNECTED = ("Chrome with the Friday for Amizone extension isn't connected. Open Chrome (the extension must be "
                 "loaded there), then try again.")


class Bridge:
    def __init__(self, core: "Friday"):
        self.core = core
        self.waiters: dict[str, tuple[threading.Event, dict]] = {}
        self._lock = threading.Lock()
        self.last_event: dict = {}

    @property
    def runtime(self) -> Path:
        return self.core.paths.runtime

    def connected(self) -> bool:
        return outbox.connected(self.runtime)

    def send(self, cmd: str, args: dict | None = None, timeout: float = 90.0, origin: str = "system") -> dict:
        args = dict(args or {})
        shown = {k: ("(hidden)" if k in ("password", "username") else v) for k, v in args.items()}
        if not self.connected():
            self._audit(cmd, shown, origin, "error", NOT_CONNECTED)
            return {"ok": False, "error": NOT_CONNECTED, "not_connected": True}
        cid = "c" + secrets.token_hex(6)
        ev, box = threading.Event(), {}
        with self._lock:
            self.waiters[cid] = (ev, box)
        try:
            outbox.put(self.runtime, {"v": 1, "kind": "cmd", "id": cid, "cmd": cmd, "args": args})
        except schema.Invalid as e:
            with self._lock:
                self.waiters.pop(cid, None)
            self._audit(cmd, shown, origin, "denied", str(e))
            return {"ok": False, "error": str(e)}
        ev.wait(timeout)
        with self._lock:
            self.waiters.pop(cid, None)
        res = box.get("res")
        if res is None:
            (outbox.folder(self.runtime) / f"cmd-{cid}.json").unlink(missing_ok=True)   # never run it later
            out = {"ok": False, "error": f"no answer from the extension within {timeout:.0f} s"}
        else:
            out = {"ok": res["ok"], "error": res.get("error", ""), **res.get("data", {})}
        self._audit(cmd, shown, origin, "auto" if out["ok"] else "error", out.get("error") or "done")
        return out

    def _audit(self, cmd: str, shown: dict, origin: str, decision: str, result: str) -> None:
        self.core.audit.log("amizone_ext_cmd", {"cmd": cmd, "args": sorted(shown)}, "-", decision, result[:200],
                            origin=origin)

    # ---- from the inbox: results and events --------------------------------------------------------------------------
    def receive(self, f: Path) -> None:
        try:
            msg = schema.validate(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError, schema.Invalid):
            msg = None
        f.unlink(missing_ok=True)
        if not msg:
            return
        self.core.state.set("amizone_ext_seen", time.time())
        if msg["kind"] == "result":
            with self._lock:
                w = self.waiters.get(msg["id"])
            if w:
                w[1]["res"] = msg
                w[0].set()
        elif msg["kind"] == "event":
            self.on_event(msg["event"], msg.get("detail", ""))

    def on_event(self, event: str, detail: str = "") -> None:
        core = self.core
        self.last_event = {"event": event, "detail": detail, "t": time.time()}
        core.audit.log("amizone_ext_event", {"event": event}, "-", "auto", detail[:200], origin="system")
        from friday.amizone.sync import get
        store = get(core).store
        if event in ("sync_done", "shared"):
            store.set_meta("ext_last_sync", time.time())
            store.set_meta("ext_problem", None)
            if event == "shared":                          # the Friday button (2026-12-06): the user asked, so say so
                core.notify("Amizone shared", f"{detail}. Attendance, deadlines and the bunk counter are in the "
                            "Amizone tab.", kind="amizone")
        elif event == "sync_failed":
            store.set_meta("last_error", f"extension sync failed: {detail}"[:300])
        elif event == "logged_out":
            store.set_meta("ext_problem", "logged_out")
            self._tell("logged_out", "Log in to Amizone", "Amizone logged you out, so the sync couldn't read anything. "
                       "Press “Open Amizone login” in Friday's Inbox (or say “log in to Amizone”); you type the CAPTCHA.",
                       action={"label": "Open Amizone login", "do": "amizone_login"})
        elif event == "challenge":
            store.set_meta("ext_problem", "challenge")
            self._tell("challenge", "Amizone needs you", "Amizone is showing a human check in a Chrome tab. Switch to "
                       "Chrome and finish it; Friday never tries to get past it. Then say “check Amizone”.")
        core.emit("state")

    def _tell(self, what: str, title: str, text: str, action: dict | None = None) -> None:
        sent = dict(self.core.state.get("amizone_ext_told") or {})
        if time.time() - float(sent.get(what, 0)) < NOTIFY_EVERY_S:
            return
        sent[what] = time.time()
        self.core.state.set("amizone_ext_told", sent)
        self.core.notify(title, text, kind="amizone")
        if action:
            items = list(self.core.state.get("notifications") or [])
            if items and items[-1].get("title") == title:
                items[-1]["action"] = action
                self.core.state.set("notifications", items)


def get(core: "Friday") -> Bridge:
    if "amizone_bridge" not in core.services:
        core.services["amizone_bridge"] = Bridge(core)
    return core.services["amizone_bridge"]
