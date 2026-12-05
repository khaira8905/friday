"""Panel API routes (user side only: every route needs the per-session UI token, checked in server.py).

Modules register handlers with @get / @post; server.start() copies them into the request handler.
The brain's MCP token can never reach these (server.py checks a different header for /mcp/*).
"""
from __future__ import annotations

from typing import Callable

GET: dict[str, Callable] = {}
POST: dict[str, Callable] = {}


def get(path: str):
    def deco(fn):
        GET[path] = fn
        return fn
    return deco


def post(path: str):
    def deco(fn):
        POST[path] = fn
        return fn
    return deco


def load_all() -> None:
    from friday.webapi import (admin, amizone, data, design, heartbeat, history, home, inbox, live, mail, messages, mode,  # noqa: F401
                               perms, phase51, power, quiet, screenmem, soul, tamper, voice, voicenotes)
