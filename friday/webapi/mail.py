"""Gmail accounts for the panel: list with unread counts, add (opens the wizard for the user), disconnect."""
from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

from friday.webapi import get, post

if TYPE_CHECKING:
    from friday.core import Friday

CREATE_NEW_CONSOLE = 0x00000010


@get("/api/gmail/accounts")
def accounts_list(core: "Friday", q: dict) -> dict:
    from friday.gmail import accounts
    from friday.gmail.api import GmailError
    out = []
    for a in accounts.registry(core):
        item = {"label": a["label"], "email": a.get("email", ""), "default": a["label"] == accounts.default(core),
                "connected": core.services["vault"].has(accounts.secret_name(a["label"])), "unread": None}
        if q.get("unread") and item["connected"]:
            try:
                item["unread"] = accounts.client(core, a["label"]).label_info("INBOX").get("messagesUnread")
            except (GmailError, OSError):
                item["unread"] = None
        out.append(item)
    return {"accounts": out}


@post("/api/gmail/disconnect")
def disconnect(core: "Friday", body: dict) -> dict:
    from friday.gmail import accounts
    ok = accounts.remove(core, str(body.get("label") or ""))
    return {"ok": ok, "error": "" if ok else "no such account"}


@post("/api/gmail/default")
def set_default(core: "Friday", body: dict) -> dict:
    from friday.gmail import accounts
    label = str(body.get("label") or "")
    if label not in accounts.labels(core):
        return {"ok": False, "error": "no such account"}
    core.state.set("gmail_default", label)
    core.audit.log("gmail_default", {"account": label}, "-", "user", "", origin="user")
    return {"ok": True}


@post("/api/gmail/add")
def add(core: "Friday", body: dict) -> dict:
    """Opens the setup wizard in its own console window for the user (sign-in happens in their browser)."""
    from friday.brain.claude_cli import pythonw
    from friday.gmail.accounts import LABEL_RX
    label = str(body.get("label") or "").strip().lower()
    if not LABEL_RX.match(label):
        return {"ok": False, "error": "labels are short lower-case words, like personal or academic"}
    python = pythonw().replace("pythonw.exe", "python.exe")
    subprocess.Popen([python, "-m", "friday.gmail.setup", "--label", label], cwd=str(core.paths.root),
                     creationflags=CREATE_NEW_CONSOLE)
    core.audit.log("gmail_add", {"account": label}, "-", "user", "opened the setup wizard", origin="user")
    return {"ok": True}
