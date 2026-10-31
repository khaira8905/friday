"""Re-sign-in reminder for Gmail accounts using OAuth while the Google app is in "Testing" (sign-ins last 7 days).

On day 6 after an account's sign-in, Friday shows a Windows notification and sends a Telegram message (if the phone
remote is on) with the one command that signs that account in again. Once per sign-in. IMAP accounts never expire.
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday

DAY = 86400
REMIND_AFTER_DAYS = 6


def command(label: str) -> str:
    return f".venv\\Scripts\\python -m friday.gmail.setup --label {label} --reauth"


def check(core: "Friday", now: float | None = None) -> list[str]:
    """Sends due reminders; returns the labels reminded. Called on Friday's tick."""
    from friday.gmail import accounts
    now = now or time.time()
    signed = dict(core.state.get("gmail_signed_in") or {})
    sent = dict(core.state.get("gmail_reminded") or {})
    done = []
    for label in accounts.labels(core):
        at = signed.get(label)
        if not at or accounts.backend(core, label) != "oauth":
            continue
        if now - float(at) < REMIND_AFTER_DAYS * DAY or sent.get(label) == at:
            continue
        msg = (f"Your Gmail '{label}' sign-in expires tomorrow (Google's 7-day limit for apps in Testing). "
               f"To keep it working, run in the Friday folder:\n{command(label)}")
        core.notify("Friday: Gmail sign-in", msg)
        phone = core.services.get("phone")
        if phone is not None:
            phone.reply(msg)
        core.audit.log("gmail_reminder", {"account": label}, "-", "auto", "re-sign-in reminder sent", origin="system")
        sent[label] = at
        done.append(label)
    if done:
        core.state.set("gmail_reminded", sent)
    return done
