"""Contacts editor and recent sends for the panel (the user's own edits: direct, but audited)."""
from __future__ import annotations

from typing import TYPE_CHECKING

from friday.contacts import contacts
from friday.webapi import get, post

if TYPE_CHECKING:
    from friday.core import Friday

SEND_TOOLS = {"send_whatsapp", "telegram_send", "gmail_send", "send_message", "send_voice_note"}


@get("/api/contacts")
def list_contacts(core: "Friday", q: dict) -> dict:
    return {"contacts": contacts(core).all()}


@post("/api/contacts")
def save_contacts(core: "Friday", body: dict) -> dict:
    try:
        items = contacts(core).save_all(list(body.get("contacts") or []))
    except (ValueError, TypeError, AttributeError) as e:
        return {"ok": False, "error": str(e)}
    core.audit.log("contacts_saved", {"count": len(items)}, "-", "user", "edited in the panel", origin="user")
    return {"ok": True, "contacts": items}


@get("/api/messages/recent")
def recent_sends(core: "Friday", q: dict) -> dict:
    out = [{"time": r["time"], "tool": r["tool"], "decision": r["decision"], "args": r.get("args", {}),
            "result": r.get("result", "")}
           for r in core.audit.records() if r.get("tool") in SEND_TOOLS and r.get("tool") != "send_message"]
    return {"sends": out[-50:][::-1]}
