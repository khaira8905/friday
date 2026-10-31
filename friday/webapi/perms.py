"""Panel routes for Phase 26: read the Auto/Ask/Off settings, reset the hourly cap, and Undo a pending auto send.

Saving settings is NOT here: the panel's own process builds the new policy text and hands it, with the user's PIN, to
the one-shot policy helper (friday/panel.py). This server can only read the policy.
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from friday import permissions as P
from friday.webapi import get, post

if TYPE_CHECKING:
    from friday.core import Friday


@get("/api/permissions")
def read_permissions(core: "Friday", q: dict) -> dict:
    p = P.settings(core)
    acts = p.get("actions") or {}
    from friday.contacts import contacts
    from friday.gmail import accounts
    recent = [t for t in core.state.get("auto_messages") or [] if t > time.time() - 3600]
    return {
        "actions": [{"key": k, "label": label, "default": d, "value": P.norm(acts.get(k, d)) or d}
                    for k, (label, d) in P.ACTIONS.items()],
        "contacts": {k: P.norm(v) for k, v in (p.get("contacts") or {}).items()},
        "accounts": {k: P.norm(v) for k, v in (p.get("accounts") or {}).items()},
        "sites": {k: P.norm(v) for k, v in (p.get("sites") or {}).items()},
        "fixed": P.FIXED,
        "cap": {"limit": min(int(p.get("hourly_auto_cap", P.MAX_HOURLY)), P.MAX_HOURLY), "used": len(recent),
                "paused": bool(core.state.get("auto_paused"))},
        "whatsapp_daily": int(core.policy.section("whatsapp", {}).get("daily_limit", 20)),
        "contact_names": [c["name"] for c in contacts(core).all()],
        "account_labels": accounts.labels(core),
    }


@post("/api/permissions/reset-cap")
def reset_cap(core: "Friday", body: dict) -> dict:
    P.reset_cap(core)
    core.audit.log("auto_cap_reset", {}, "-", "user", "automatic messages allowed again", origin="user")
    return {"ok": True}


@post("/api/sending/undo")
def undo_sending(core: "Friday", body: dict) -> dict:
    return {"ok": core.undo_send(str(body.get("id") or ""))}
