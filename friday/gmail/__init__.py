"""Gmail (Phases 17 + 20): official Gmail API, OAuth for the user's own accounts, tokens only in the vault.

    .venv\\Scripts\\python -m friday.gmail.setup --label personal      connect an account (you run it)
    .venv\\Scripts\\python -m friday.gmail.setup --label academic --reauth   sign in again with the stored client

Several accounts are supported, each with a label; see friday/gmail/accounts.py.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday
    from friday.gmail.api import GmailAPI


def client(core: "Friday", label: str | None = None) -> "GmailAPI":
    """The Gmail client for one account (the default account if label is None)."""
    from friday.gmail import accounts
    return accounts.client(core, label or accounts.resolve(core, None, False)[0])
