"""Phase 45: the panel's Screen memory card: status and today's cost (CPU, snapshots, disk), pause, delete all.
Turning it on/off and the interval, keep days and exclusions are ordinary prefs (POST /api/prefs)."""
from __future__ import annotations

from typing import TYPE_CHECKING

from friday.webapi import get, post

if TYPE_CHECKING:
    from friday.core import Friday


@get("/api/screenmem")
def status(core: "Friday", q: dict) -> dict:
    from friday import screenmem
    sm = screenmem.get(core)
    return {**sm.stats(), "ocr_minutes": sm.ocr_every() / 60, "keep_days": sm.keep_days(),
            "exclude": core.settings.get("screenmem.exclude") or [],
            "hotkey": core.settings.get("hotkeys.screen_memory_pause", "ctrl+alt+p")}


@post("/api/screenmem/pause")
def pause(core: "Friday", body: dict) -> dict:
    from friday import screenmem
    screenmem.get(core).toggle_pause()
    return {"ok": True, "paused": bool(core.state.get("screenmem_paused"))}


@post("/api/screenmem/clear")
def clear(core: "Friday", body: dict) -> dict:
    from friday import screenmem
    screenmem.get(core).store.clear()
    core.audit.log("screenmem_clear", {}, "-", "user", "all screen memory deleted from the panel", origin="user")
    return {"ok": True}
