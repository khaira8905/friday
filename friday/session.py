"""Panel sessions (Phase 38): the UI token never travels in a URL.

The panel page is opened with a one-time ticket (`/ui?k=<ticket>`): good for one load within 60 s, useless afterwards,
so nothing in the browser's history, its command line or a terminal scroll-back can be replayed. The server answers
that load with the page (the real token sits in a <meta> tag only that page can read: no CORS, no framing) and an
HttpOnly, SameSite=Strict "reload" cookie, so F5 in the same browser works without a new ticket. The cookie is not
the API token: every /api call still needs the X-Friday-Token header, which no other site can send.
"""
from __future__ import annotations

import hmac
import secrets
import threading
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday

TICKET_LIFE_S = 60.0
MAX_TICKETS = 32
_lock = threading.Lock()


def _store(core: "Friday") -> dict:
    if not hasattr(core, "ui_tickets"):
        core.ui_tickets = {}
        core.ui_reload = secrets.token_urlsafe(32)
    return core.ui_tickets


def ticket(core: "Friday", clock=time.monotonic) -> str:
    """A fresh one-time ticket for one panel load."""
    with _lock:
        store, now = _store(core), clock()
        for k in [k for k, exp in store.items() if exp < now]:
            del store[k]
        while len(store) >= MAX_TICKETS:                 # oldest out: never an unbounded pile
            del store[next(iter(store))]
        t = secrets.token_urlsafe(24)
        store[t] = now + TICKET_LIFE_S
        return t


def redeem(core: "Friday", t: str, clock=time.monotonic) -> bool:
    """True once per ticket, within its minute."""
    if not t:
        return False
    with _lock:
        store = _store(core)
        for k in list(store):
            if hmac.compare_digest(k, t):
                return store.pop(k) >= clock()
        return False


def panel_url(core: "Friday", extra: str = "") -> str:
    return f"http://127.0.0.1:{core.port}/ui?k={ticket(core)}{extra}"


def cookie_name(core: "Friday") -> str:
    return f"friday_reload_{core.port}"                  # cookies ignore ports: the name keeps two Fridays apart


def set_cookie(core: "Friday") -> str:
    _store(core)
    return f"{cookie_name(core)}={core.ui_reload}; HttpOnly; SameSite=Strict; Path=/ui"


def cookie_ok(core: "Friday", header: str) -> bool:
    _store(core)
    for part in (header or "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == cookie_name(core) and hmac.compare_digest(value, core.ui_reload):
            return True
    return False


def origins(core: "Friday") -> tuple[str, str]:
    return f"http://127.0.0.1:{core.port}", f"http://localhost:{core.port}"
