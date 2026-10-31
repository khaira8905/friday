"""Several Gmail accounts, each with a short label ("personal", "academic"...).

- Registry (label, address) in data/state.json "gmail_accounts"; the default label in "gmail_default".
- Each account's refresh token only in the vault, as gmail_token_<label>. Nothing secret in files.
- Message and thread ids handed to the brain carry their account ("academic/18f2c..."), so reading, replying,
  labelling and archiving always use the mailbox that received the message.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday
    from friday.gmail.api import GmailAPI

LABEL_RX = re.compile(r"^[a-z][a-z0-9]{1,15}$")
ALL_WORDS = {"", "both", "all", "every", "any"}


class AccountError(Exception):
    pass


def secret_name(label: str) -> str:
    return f"gmail_token_{label}"


def registry(core: "Friday") -> list[dict]:
    _migrate(core)
    return [dict(a) for a in core.state.get("gmail_accounts") or [] if LABEL_RX.match(str(a.get("label", "")))]


def labels(core: "Friday") -> list[str]:
    return [a["label"] for a in registry(core)]


def default(core: "Friday") -> str:
    labs = labels(core)
    d = core.state.get("gmail_default") or ("personal" if "personal" in labs else (labs[0] if labs else ""))
    return d if d in labs else (labs[0] if labs else "")


def email_of(core: "Friday", label: str) -> str:
    return next((a.get("email", "") for a in registry(core) if a["label"] == label), "")


def app_password_name(label: str) -> str:
    return f"gmail_app_password_{label}"


def backend(core: "Friday", label: str) -> str:
    """'oauth' (Gmail API) or 'imap' (IMAP/SMTP with an app password)."""
    return next((a.get("backend", "oauth") for a in registry(core) if a["label"] == label), "oauth")


def add(core: "Friday", label: str, email: str, make_default: bool = False, backend: str = "oauth") -> None:
    if not LABEL_RX.match(label):
        raise AccountError("account labels are short lower-case words, like personal or academic")
    accounts = [a for a in registry(core) if a["label"] != label] + [{"label": label, "email": email.lower(),
                                                                         "backend": backend}]
    core.state.set("gmail_accounts", accounts)
    if make_default or not core.state.get("gmail_default"):
        core.state.set("gmail_default", label)


def remove(core: "Friday", label: str) -> bool:
    """Disconnect: deletes that account's token from the vault and forgets it. Other accounts are untouched."""
    if label not in labels(core):
        return False
    core.services["vault"].delete(secret_name(label))
    core.services["vault"].delete(app_password_name(label))
    core.state.set("gmail_accounts", [a for a in registry(core) if a["label"] != label])
    if core.state.get("gmail_default") == label:
        rest = labels(core)
        core.state.set("gmail_default", rest[0] if rest else "")
    core.services.pop(f"gmail:{label}", None)
    core.audit.log("gmail_disconnect", {"account": label}, "-", "user", "token deleted from the vault", origin="user")
    return True


def resolve(core: "Friday", account: str | None, many: bool) -> list[str]:
    """Which accounts a call uses. many=True (search/summary): blank/'both' means all accounts."""
    labs = labels(core)
    if not labs:
        raise AccountError("Gmail isn't set up yet (run: python -m friday.gmail.setup)")
    a = (account or "").strip().lower()
    if a in ALL_WORDS:
        return labs if many else [default(core)]
    match = [l for l in labs if l == a or email_of(core, l) == a]
    if not match:
        raise AccountError(f"no Gmail account called '{account}'. Connected: {', '.join(labs)}")
    return match


def split_id(core: "Friday", ref: str, account: str | None = None) -> tuple[str, str]:
    """'academic/18f2c' -> ('academic', '18f2c'). A bare id uses the named account or the default."""
    ref = str(ref or "").strip()
    if "/" in ref:
        label, mid = ref.split("/", 1)
        if label not in labels(core):
            raise AccountError(f"unknown account '{label}' in id {ref}")
        if account and resolve(core, account, False)[0] != label:
            raise AccountError(f"that message belongs to the {label} account, not {account}")
        return label, mid
    return resolve(core, account, False)[0], ref


def client(core: "Friday", label: str) -> "GmailAPI":
    from friday.gmail.api import GmailAPI
    from friday.gmail.oauth import TokenProvider
    key = f"gmail:{label}"
    if key not in core.services:
        if backend(core, label) == "imap":
            from friday.gmail.imap import ImapGmail
            vault = core.services["vault"]
            core.services[key] = ImapGmail(email_of(core, label), lambda: vault.get(app_password_name(label)))
        else:
            core.services[key] = GmailAPI(TokenProvider(core, refresh_secret=secret_name(label)))
    return core.services[key]


def _migrate(core: "Friday") -> None:
    """A token stored by the first, single-account version becomes the 'personal' account."""
    from friday.gmail.oauth import REFRESH_SECRET
    vault = core.services.get("vault")
    if vault is None or core.state.get("gmail_accounts"):
        return
    old = vault.get(REFRESH_SECRET)
    if old:
        vault.set(secret_name("personal"), old)
        vault.delete(REFRESH_SECRET)
        core.state.set("gmail_accounts", [{"label": "personal", "email": ""}])
        core.state.set("gmail_default", "personal")
