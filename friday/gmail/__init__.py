"""Gmail (Phase 17): official Gmail API, OAuth for the user's own account, tokens only in the vault.

    .venv\\Scripts\\python -m friday.gmail.setup     the setup wizard (you run it; it hands off to you)
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday
    from friday.gmail.api import GmailAPI


def client(core: "Friday") -> "GmailAPI":
    """The shared Gmail client (created on first use; tests put a fake-backed one in core.services)."""
    from friday.gmail.api import GmailAPI
    from friday.gmail.oauth import TokenProvider
    if "gmail" not in core.services:
        core.services["gmail"] = GmailAPI(TokenProvider(core))
    return core.services["gmail"]
