"""Panel routes for the Focus tab (Phase 29): the current quiet mode, held notifications, stats, start/stop."""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from friday import quiet
from friday.webapi import get, post

if TYPE_CHECKING:
    from friday.core import Friday


@get("/api/quiet")
def read_quiet(core: "Friday", q: dict) -> dict:
    cur = quiet.current(core)
    stats = quiet.summary(core, cur or {"mode": "", "held": []}, 0)
    out = {"modes": quiet.MODES, "defaults": quiet.DEFAULT_MIN, "active": None, "last": core.state.get("quiet_summary"),
           "today": stats["today"], "week": stats["week"], "streak": stats["streak"],
           "log": (core.state.get("focus_log") or [])[-20:][::-1],
           "allow_contacts": core.settings.get("quiet.allow_contacts", []) or [],
           "allow_kinds": core.settings.get("quiet.allow_kinds", quiet.DEFAULT_KINDS) or [],
           "block_apps": core.settings.get("quiet.block_apps", []) or [],
           "focus_sites": core.settings.get("focus.sites", []) or []}
    if cur:
        out["active"] = {"mode": cur["mode"], "label": quiet.MODES[cur["mode"]], "until": cur["until"],
                         "left": max(0, int(cur["until"] - time.time())), "held": cur.get("held", [])[-50:],
                         "pomodoro": cur.get("pomodoro")}
    return out


@post("/api/quiet")
def set_quiet(core: "Friday", body: dict) -> dict:
    if body.get("stop"):
        return {"ok": True, "text": quiet.stop(core)}
    try:
        return {"ok": True, "text": quiet.start(core, str(body.get("mode") or ""), body.get("minutes"))}
    except (ValueError, TypeError) as e:
        return {"ok": False, "error": str(e)}
