"""Panel page tamper report (round 7 resume).

The panel page carries exactly one script (Friday's bundle). `ui/js/tamper.js` reports any other script it finds:
something on this PC rewrote the page on its way from Friday's local server. Friday can't stop a program that sits
in the network path, so it tells the user (one important notification per 10 minutes) and names the hosts.
"""
from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING

from friday.webapi import post

if TYPE_CHECKING:
    from friday.core import Friday

HOST_RX = re.compile(r"^(inline|unknown|[a-z0-9.-]{1,80})$")
QUIET_S = 600
_last = {"t": 0.0}


@post("/api/tamper")
def tamper(core: "Friday", body: dict) -> dict:
    try:
        count = max(1, min(int(body.get("count") or 1), 999))
    except (TypeError, ValueError):
        count = 1
    raw = body.get("hosts") if isinstance(body.get("hosts"), list) else []
    hosts = [h for h in (str(x).lower()[:80] for x in raw[:5]) if HOST_RX.match(h)]
    now = time.time()
    if now - _last["t"] < QUIET_S:
        return {"ok": True, "reported": False}
    _last["t"] = now
    core.system_note(
        "Panel page was changed by another program",
        f"{count} script(s) that aren't Friday's were found in the panel page"
        + (f" (from: {', '.join(hosts)})" if hosts else "")
        + ". A program on this PC that filters or rewrites web pages (an ad blocker, proxy or security tool) is "
          "editing Friday's local pages. Consider removing it or excluding 127.0.0.1.",
        important=True, kind="security")
    return {"ok": True, "reported": True}
