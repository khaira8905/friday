"""Phase 42: the panel's Heartbeat card. Read and save HEARTBEAT.md (the user's own words, so the panel may write it;
Friday's tools never can), see when it last ran and why it isn't running, and "Run now".
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from friday import heartbeat, memscan
from friday.webapi import get, post

if TYPE_CHECKING:
    from friday.core import Friday


def _hb(core: "Friday") -> heartbeat.Heartbeat:
    hb = core.services.get("heartbeat")
    return hb if hb is not None else heartbeat.start(core)


@get("/api/heartbeat")
def status(core: "Friday", q: dict) -> dict:
    hb = _hb(core)
    heartbeat.ensure(core)
    try:
        text = heartbeat.path(core).read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    return {"text": text, "problems": memscan.scan(text[:heartbeat.MAX]),
            "enabled": core.settings.get("heartbeat.enabled", True) is not False, "minutes": hb.minutes(),
            "today": hb.count_today(), "cap": int(core.settings.get("heartbeat.max_per_day", 12)),
            "paused": hb.why_not(), "last": core.state.get("heartbeat_last") or {}, "max": heartbeat.MAX}


@post("/api/heartbeat")
def save(core: "Friday", body: dict) -> dict:
    text = str(body.get("text") or "")
    if len(text) > heartbeat.MAX:
        return {"ok": False, "error": f"Keep it under {heartbeat.MAX} characters; Friday reads only that much."}
    found = memscan.scan(text)
    if found:
        return {"ok": False, "error": "This looks like hidden instructions, so it wasn't saved: " + "; ".join(found[:2])}
    heartbeat.path(core).write_text(text, encoding="utf-8")
    core.audit.log("heartbeat_edit", {"chars": len(text)}, "-", "user", "saved from the panel", origin="user")
    return {"ok": True}


@post("/api/heartbeat/run")
def run_now(core: "Friday", body: dict) -> dict:
    """The user pressed Run now: one check right away (it still obeys quiet modes and the daily cap)."""
    from friday import errors
    try:
        out = _hb(core).run(force=True)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": errors.explain(e, "running the heartbeat")}
    if not out.get("ran"):
        return {"ok": False, "error": f"It didn't run: {out['why']}."}
    if not out.get("ok"):
        return {"ok": False, "error": "The brain didn't answer; nothing was sent. Try again in a minute."}
    return {"ok": True, "said": out["message"] if out["notify"] else "", "suggest": out["suggest"]}
