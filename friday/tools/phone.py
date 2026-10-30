"""Sending to the user's phone (Telegram). The only tools that send anything from the laptop over the network.

Neither is offered to a brain (claude=False, gemini=False; the gate refuses brain calls to them). Each call
needs a one-time ticket that the phone remote issues only after a correct PIN, so they run only from the
user's own /screen and /get commands. send_file_to_phone is confirm-tier and reads only from the read zones.
"""
from __future__ import annotations

import os
from typing import TYPE_CHECKING

from friday.tools.base import S, Assessment, ToolError, tool

if TYPE_CHECKING:
    from friday.core import Friday

MAX_FILE = 49 * 1024 * 1024


def _remote(core: "Friday"):
    r = core.services.get("phone")
    if r is None:
        raise ToolError("the phone remote is not set up")
    return r


def _check_ticket(args: dict, core: "Friday", kind: str) -> None:
    if not _remote(core).ticket_valid(args.get("ticket") or "", kind):
        raise ToolError("this needs the PIN from the phone (/screen PIN or /get PIN path)")


def _size(n: int) -> str:
    return f"{n / 1024 / 1024:.1f} MB" if n >= 1024 * 1024 else f"{max(1, n // 1024)} KB"


def _assess_screen(args: dict, core: "Friday") -> Assessment:
    _check_ticket(args, core, "screen")
    return Assessment(title="Send a screenshot to your phone", payload={"What": "full screen", "To": "your Telegram"})


@tool("send_screen_to_phone", "Send a full screenshot to the user's Telegram (PIN-gated /screen command only).",
      {"ticket": S}, ["ticket"], assess=_assess_screen, claude=False, gemini=False)
def send_screen_to_phone(args: dict, core: "Friday"):
    from friday import screen
    remote = _remote(core)
    remote.use_ticket(args["ticket"], "screen")
    png = screen.grab_full()
    remote.send_photo(screen.shrink(png, 2560), "Your screen right now")
    return f"Sent a screenshot ({_size(len(png))})."


def _file(args: dict, core: "Friday") -> str:
    p = core.policy.check_read(args.get("path") or "")
    if not os.path.isfile(p):
        raise ToolError("no such file (folders can't be sent)")
    if os.path.getsize(p) > MAX_FILE:
        raise ToolError("the file is larger than Telegram's 50 MB limit")
    return p


def _assess_file(args: dict, core: "Friday") -> Assessment:
    _check_ticket(args, core, "get")
    p = _file(args, core)
    return Assessment(tier="confirm", title="Send a file to your phone",
                      payload={"File": args["path"], "Size": _size(os.path.getsize(p)), "To": "your Telegram"})


@tool("send_file_to_phone", "Send one file from the read zones to the user's Telegram (PIN-gated /get only).",
      {"path": S, "ticket": S}, ["path", "ticket"], assess=_assess_file, claude=False, gemini=False)
def send_file_to_phone(args: dict, core: "Friday"):
    from friday.policy import resolve
    remote = _remote(core)
    remote.use_ticket(args["ticket"], "get")
    p = _file(args, core)
    real = resolve(args["path"])
    with open(p, "rb") as f:
        data = f.read(MAX_FILE + 1)
    remote.send_document(os.path.basename(real), data, f"From your laptop: {real}")
    return f"Sent {os.path.basename(real)} ({_size(len(data))})."
