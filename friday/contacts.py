"""Local contacts (Phase 18): data/contacts.json, editable in the panel. Friday adds a contact only after asking.
The file is DPAPI-encrypted at rest (Phase 25); an older plain file is encrypted the first time it is read.

    {"name": "Ansh Mehta", "nicknames": ["Ansh"], "whatsapp": "Ansh Mehta", "telegram": "@anshm",
     "email": "ansh@example.com"}

Telegram bots can only message people who have messaged the bot first, so the phone remote remembers the
chat IDs of private senders (state "telegram_seen": handle -> chat id) even though it ignores their messages.
"""
from __future__ import annotations

import difflib
import json
import re
import threading
from typing import TYPE_CHECKING

from friday import secure

if TYPE_CHECKING:
    from friday.core import Friday

FIELDS = ("name", "nicknames", "whatsapp", "telegram", "email", "email_account")
EMAIL_RX = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$")
HANDLE_RX = re.compile(r"^@?[A-Za-z0-9_]{5,32}$")
_lock = threading.Lock()


def clean(c: dict) -> dict:
    name = str(c.get("name") or "").strip()
    if not name or len(name) > 80:
        raise ValueError("a contact needs a name")
    nick = c.get("nicknames") or []
    if isinstance(nick, str):
        nick = [n for n in re.split(r"[,;]", nick)]
    out = {"name": name, "nicknames": [n.strip() for n in nick if n.strip()][:10],
           "whatsapp": str(c.get("whatsapp") or "").strip()[:80],
           "telegram": str(c.get("telegram") or "").strip(), "email": str(c.get("email") or "").strip(),
           "email_account": str(c.get("email_account") or "").strip().lower()[:16]}
    if out["email"] and not EMAIL_RX.match(out["email"]):
        raise ValueError(f"'{out['email']}' is not an email address")
    if out["telegram"]:
        if not HANDLE_RX.match(out["telegram"]):
            raise ValueError("Telegram handles look like @username")
        out["telegram"] = "@" + out["telegram"].lstrip("@")
    return out


class Contacts:
    def __init__(self, core: "Friday"):
        self.core = core
        self.path = core.paths.data / "contacts.json"

    def all(self) -> list[dict]:
        with _lock:
            try:
                items = secure.load_json(self.path, [])
            except (json.JSONDecodeError, ValueError, UnicodeDecodeError):
                return []
            if items and not self.path.read_bytes().startswith(secure.MAGIC):
                secure.save_json(self.path, items)    # an older plain file: encrypt it now (Phase 25, DPAPI)
            return items

    def save_all(self, items: list[dict]) -> list[dict]:
        items = [clean(c) for c in items]
        names = [c["name"].lower() for c in items]
        if len(set(names)) != len(names):
            raise ValueError("two contacts have the same name")
        with _lock:
            secure.save_json(self.path, items)        # DPAPI-encrypted at rest
        return items

    def find(self, who: str) -> tuple[dict | None, list[str]]:
        """(contact, near-miss names). Exact name/nickname (case-insensitive) or a unique first name."""
        w = who.strip().lower()
        items = self.all()
        keys = {}
        for c in items:
            for k in [c["name"]] + c.get("nicknames", []):
                keys.setdefault(k.lower(), []).append(c)
        if w in keys and len(keys[w]) == 1:
            return keys[w][0], []
        firsts = [c for c in items if c["name"].lower().split()[0] == w]
        if len(firsts) == 1:
            return firsts[0], []
        near = difflib.get_close_matches(w, list(keys), n=3, cutoff=0.6)
        return None, sorted({keys[n][0]["name"] for n in near} | {c["name"] for c in firsts})

    def channels(self, c: dict) -> list[str]:
        return [ch for ch, field in (("whatsapp", "whatsapp"), ("telegram", "telegram"), ("email", "email"))
                if c.get(field)]


def contacts(core: "Friday") -> Contacts:
    if "contacts" not in core.services:
        core.services["contacts"] = Contacts(core)
    return core.services["contacts"]
