"""Panel routes for Phase 48: the power profile (the user switches it) and the heat guard's status."""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from friday import profiles
from friday.webapi import get, post

if TYPE_CHECKING:
    from friday.core import Friday


@get("/api/power")
def power_status(core: "Friday", q: dict) -> dict:
    heat = core.services.get("heat")
    return {"chosen": profiles.chosen(core), "current": profiles.current(core), "label": profiles.label(core),
            "on_battery": profiles.on_battery(), "orb_fps": profiles.orb_fps(core),
            "still": bool(core.settings.get("orb.still", False)),
            "profiles": {k: {"label": v["label"], "local": v["local"], "threads": v["threads"], "orb_fps": v["orb_fps"],
                             "voice": v["voice"] or "your choice", "whisper": v["whisper"] or "your choice",
                             "jobs": list(v["jobs"]), "efficiency": v["efficiency"]}
                         for k, v in profiles.PROFILES.items()},
            "cooling_until": max(0.0, float(core.state.get("heat_until") or 0) - time.time()),
            "heat": heat.status() if heat is not None else {}}


@post("/api/power")
def power_set(core: "Friday", body: dict) -> dict:
    msg = profiles.switch(core, str(body.get("profile") or ""))
    return {"ok": msg.startswith("Power profile"), "reply": msg, "label": profiles.label(core)}
