"""Delivers "alert" events (Phase 31). Producers (Amizone alerts, reminders, mail checks, schedules) only publish
    core.emit("alert", kind=..., level=..., title=..., text=..., sender="", phone=True)
and this subscriber shows the Windows notification and sends the Telegram copy, following the quiet-mode rules
(Phase 29). A Telegram copy that can't go out now (Offline mode, or Telegram's circuit is open) waits in the
offline queue and is sent when Telegram is back.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday


def deliver(core: "Friday", kind: str = "", level: str = "info", title: str = "Friday", text: str = "",
            sender: str = "", phone: bool = True, **_) -> None:
    from friday import quiet
    core.notify(title, text, urgent=level == "danger", kind=kind, sender=sender)
    if not phone or "phone" not in core.services or not quiet.allows(core, kind, sender):
        return
    send_phone(core, f"{title}\n{text}" if title not in ("Friday", "") else text)


def send_phone(core: "Friday", text: str) -> bool:
    """Telegram copy now, or later through the offline queue. True if sent now."""
    from friday import breaker, offline_queue
    from friday.modes import offline
    if offline(core) or not breaker.get(core, "telegram").allow():
        offline_queue.add(core, "phone", {"text": text})
        return False
    try:
        core.services["phone"].reply(text)
        breaker.get(core, "telegram").record(True)
        return True
    except Exception as e:  # noqa: BLE001 — Telegram down: keep it for later, don't lose the alert
        breaker.get(core, "telegram").record(False, str(e))
        offline_queue.add(core, "phone", {"text": text})
        return False


def install(core: "Friday") -> None:
    core.on("alert", lambda **d: deliver(core, **d))
