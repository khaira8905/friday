"""Phase 47: the Inbox feed. Approvals, alerts (everything Friday told the user), sent messages and unread mail in one
list, newest first, for the panel's Inbox screen and its filters (All, Needs you, Mail, Messages, Alerts).

Mail: unread headers (From, Subject, time) from each connected account, fetched in the background at most every
5 minutes while the panel asks, never in Offline mode, kept in memory only; the request never waits for the network.
"""
from __future__ import annotations

import threading
import time
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING

from friday.webapi import get

if TYPE_CHECKING:
    from friday.core import Friday

SENDS = {"send_whatsapp", "telegram_send", "gmail_send", "send_voice_note"}
MAIL = {"t": 0.0, "items": [], "busy": False, "error": ""}
MAIL_EVERY = 300


def _refresh_mail(core: "Friday") -> None:
    from friday import errors, modes
    from friday.gmail import accounts
    from friday.gmail.api import headers
    items, err = [], ""
    try:
        if modes.offline(core):
            return
        for label in accounts.labels(core):
            for m in accounts.client(core, label).search("is:unread in:inbox", 10):
                h = headers(m)
                try:
                    t = parsedate_to_datetime(h.get("date", "")).timestamp()
                except (TypeError, ValueError):
                    t = int(m.get("internalDate", 0) or 0) / 1000
                items.append({"kind": "mail", "t": t, "title": h.get("subject") or "(no subject)",
                              "text": h.get("from", ""), "sub": label, "id": f"{label}/{m.get('id', '')}"})
        core.audit.log("inbox_mail_refresh", {"accounts": len(accounts.labels(core))}, "-", "auto",
                       f"{len(items)} unread", origin="user")
    except Exception as e:  # noqa: BLE001 — shown as one plain line in the Mail filter
        err = errors.explain(e, "checking mail")
    finally:
        MAIL.update(items=items if not err else MAIL["items"], t=time.time(), busy=False, error=err)


def _mail(core: "Friday") -> list[dict]:
    from friday.gmail import accounts
    if not accounts.labels(core):
        return []
    if time.time() - MAIL["t"] > MAIL_EVERY and not MAIL["busy"]:
        MAIL["busy"] = True
        threading.Thread(target=_refresh_mail, args=(core,), daemon=True, name="friday-inbox-mail").start()
    return list(MAIL["items"])


@get("/api/inbox")
def inbox(core: "Friday", q: dict) -> dict:
    from friday.gmail import accounts
    items: list[dict] = []
    for n in (core.state.get("notifications") or [])[-120:]:
        if (n.get("kind") or "") == "approval":
            continue                                     # live approvals come from the broker
        items.append({"kind": "alert", "t": n["t"], "title": n.get("title", ""), "text": n.get("text", ""),
                      "sub": n.get("kind") or "", "held": bool(n.get("held")), "action": n.get("action") or None})
    for r in core.audit.records()[-400:]:
        if r.get("tool") in SENDS and r.get("decision") in ("approved", "auto", "auto-setting", "edited"):
            a = r.get("args") or {}
            try:
                t = time.mktime(time.strptime(r["time"][:19], "%Y-%m-%dT%H:%M:%S"))
            except (KeyError, ValueError):
                t = 0
            items.append({"kind": "message", "t": t, "title": f"To {a.get('to') or a.get('contact') or ''}",
                          "text": a.get("text") or a.get("body") or "",
                          "sub": r["tool"].replace("send_", "").replace("_send", "")})
    items += _mail(core)
    items.sort(key=lambda x: -float(x.get("t") or 0))
    return {"items": items[:200], "pending": len(core.broker.list()), "mail_accounts": accounts.labels(core),
            "mail_error": MAIL["error"], "mail_checked": MAIL["t"],
            "counts": {k: sum(1 for i in items if i["kind"] == k) for k in ("mail", "message", "alert")}}
