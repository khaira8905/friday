"""Panel routes for Phase 30: command history and favourites, the notification centre, and editors so nothing needs
a file opened by hand (trusted domains, routines, voice). The user's own panel actions; every change is audited.
"""
from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING

import yaml

from friday.webapi import get, post

if TYPE_CHECKING:
    from friday.core import Friday

HOST_RX = re.compile(r"^(?:[a-z0-9-]+\.)+[a-z]{2,}$")


@get("/api/history")
def history(core: "Friday", q: dict) -> dict:
    favs = core.state.get("cmd_favs") or []
    return {"history": core.state.get("cmd_history") or [], "favourites": favs}


@post("/api/history/fav")
def favourite(core: "Friday", body: dict) -> dict:
    text = str(body.get("text") or "").strip()[:300]
    favs = [f for f in core.state.get("cmd_favs") or [] if f != text]
    if body.get("on", True) and text:
        favs = [text] + favs[:49]
    core.state.set("cmd_favs", favs)
    return {"ok": True, "favourites": favs}


@post("/api/history/run")
def rerun(core: "Friday", body: dict) -> dict:
    text = str(body.get("text") or "").strip()
    if not text:
        return {"ok": False}
    core.submit(text, "desktop")          # exactly as if the user typed it again (same rules, same approvals)
    return {"ok": True}


@get("/api/notifications")
def notifications(core: "Friday", q: dict) -> dict:
    items = (core.state.get("notifications") or [])[::-1]
    needle, kind = (q.get("q") or "").lower(), q.get("kind") or ""
    if needle:
        items = [n for n in items if needle in (n["title"] + " " + n["text"]).lower()]
    if kind:
        items = [n for n in items if n.get("kind") == kind]
    if q.get("held") == "1":
        items = [n for n in items if n.get("held")]
    kinds = sorted({n.get("kind") or "" for n in core.state.get("notifications") or []} - {""})
    return {"items": items[:200], "kinds": kinds}


@post("/api/notifications/clear")
def clear_notifications(core: "Friday", body: dict) -> dict:
    core.state.set("notifications", [])
    core.audit.log("notifications_clear", {}, "-", "user", "cleared the notification centre", origin="user")
    return {"ok": True}


# ---- editors ------------------------------------------------------------------------------------------------
@get("/api/trusted")
def trusted(core: "Friday", q: dict) -> dict:
    from friday.trust import trust
    return {"domains": trust(core).load()}


@post("/api/trusted")
def edit_trusted(core: "Friday", body: dict) -> dict:
    from friday.trust import _lock, trust
    t = trust(core)
    host = str(body.get("add") or body.get("remove") or "").strip().lower().removeprefix("www.")
    if not HOST_RX.match(host):
        return {"ok": False, "error": "use a domain like example.com"}
    if body.get("add"):
        t.add(host, f"added in the panel {time.strftime('%Y-%m-%d')}")
    else:
        doms = t.load()
        doms.pop(host, None)
        with _lock:
            t._write(doms)
    core.audit.log("trusted_domains", {"add" if body.get("add") else "remove": host}, "-", "user", "", origin="user")
    return {"ok": True, "domains": t.load()}


@get("/api/routines/text")
def routine_text(core: "Friday", q: dict) -> dict:
    from friday.routines import NAME_RX
    name = q.get("name") or ""
    p = core.paths.routines / f"{name}.yaml"
    if not NAME_RX.match(name) or not p.exists():
        return {"error": "no such routine"}
    return {"name": name, "text": p.read_text(encoding="utf-8")}


@post("/api/routines/save")
def routine_save(core: "Friday", body: dict) -> dict:
    """Saves the user's edit of an existing routine after checking it still loads as a routine."""
    from friday.routines import NAME_RX, Routine
    name, text = str(body.get("name") or ""), str(body.get("text") or "")
    p = core.paths.routines / f"{name}.yaml"
    if not NAME_RX.match(name) or not p.exists():
        return {"ok": False, "error": "no such routine (record a new one from the Routines tab)"}
    try:
        d = yaml.safe_load(text) or {}
        r = Routine(**{k: v for k, v in d.items() if k in Routine.__dataclass_fields__})
    except (yaml.YAMLError, TypeError) as e:
        return {"ok": False, "error": f"not a valid routine: {e}"}
    if r.name != name or r.kind not in ("smart", "recorded"):
        return {"ok": False, "error": "the name and kind (smart or recorded) must stay valid"}
    p.write_text(text, encoding="utf-8")
    core.audit.log("routine_edit", {"name": name}, "-", "user", "edited in the panel", origin="user")
    return {"ok": True}


@get("/api/voices")
def voices(core: "Friday", q: dict) -> dict:
    try:
        import pythoncom
        import pyttsx3
        pythoncom.CoInitialize()
        engine = pyttsx3.init()
        out = [v.name for v in engine.getProperty("voices")]
        engine.stop()
    except Exception:  # noqa: BLE001 — no SAPI voices available
        out = []
    return {"voices": out}
