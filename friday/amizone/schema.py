"""The message format from the "Friday for Amizone" extension, checked before anything else looks at it (Phase 36).

Strict: unknown keys, wrong types, other sites and oversize parts are refused. Text is kept as plain strings
(control and direction characters removed, length-capped); anything that looks like a credential or session data is
replaced by "[removed]" (the extension never sends those; this is the second line of defence). It is data, never
instructions.

    {"v": 1, "kind": "page", "page_type": "attendance", "url": "https://s.amizone.net/Home",
     "title": "...", "captured_at": 1762400000000,
     "tables": [{"headers": ["Course Code", ...], "rows": [["CSE207", ...], ...]}],
     "lists": {"attendance": ["MATH242 Applied Mathematics-IV 95.83 % 46/48", ...]},
     "notices": [{"id": "07B1E3FD-...", "title": "...", "date": ""}],
     "events": [{"day": "Mon", "time": "09:15 - 10:10", "text": "IT414 E1-309"}]}
    {"v": 1, "kind": "status"}          {"v": 1, "kind": "ping"}
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

MAX_BYTES = 512 * 1024
HOSTS = ("s.amizone.net",)
KINDS = ("page", "status", "ping")
PAGE_TYPES = ("attendance", "home", "courses", "results", "timetable", "assignments", "unknown")
LIMITS = {"tables": 40, "rows": 400, "cells": 40, "cell": 500, "list": 200, "notices": 100, "events": 300, "title": 200}
CTRL_RX = re.compile(r"[\x00-\x08\x0b-\x1f\x7f​-‏‪-‮⁦-⁩]")
SECRETISH = re.compile(r"(?i)(__requestverificationtoken|asp\.net_sessionid|\.aspxauth|set-cookie|cookie\s*[:=]|"
                       r"bearer\s+[a-z0-9._-]{16,}|recaptchatoken|password\s*[:=]\s*\S|eyJ[a-z0-9_-]{20,}\.)")
REMOVED = "[removed]"


class Invalid(ValueError):
    pass


def _s(v, cap: int, what: str) -> str:
    if not isinstance(v, (str, int, float)) or isinstance(v, bool):
        raise Invalid(f"{what} must be text")
    v = CTRL_RX.sub("", str(v))[:cap]
    return REMOVED if SECRETISH.search(v) else v


def _list(v, cap: int, what: str) -> list:
    if not isinstance(v, list):
        raise Invalid(f"{what} must be a list")
    if len(v) > cap:
        raise Invalid(f"too many {what} ({len(v)} > {cap})")
    return v


def _only(d, allowed: set, what: str) -> None:
    if not isinstance(d, dict):
        raise Invalid(f"{what} must be an object")
    extra = set(d) - allowed
    if extra:
        raise Invalid(f"unexpected field(s) in {what}: {', '.join(sorted(map(str, extra)))[:100]}")


def check_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme != "https" or (parts.hostname or "").lower() not in HOSTS or parts.username or parts.port:
        raise Invalid("only pages on https://s.amizone.net are accepted")
    return f"https://{parts.hostname.lower()}{parts.path}"          # no query or fragment kept


def validate(msg) -> dict:
    """The cleaned message, or Invalid."""
    _only(msg, {"v", "kind", "page_type", "url", "title", "captured_at", "tables", "lists", "notices", "events"},
          "message")
    if msg.get("v") != 1:
        raise Invalid("unsupported message version")
    kind = msg.get("kind")
    if kind not in KINDS:
        raise Invalid("unknown message kind")
    if kind != "page":
        if set(msg) - {"v", "kind"}:
            raise Invalid(f"a {kind} message carries no data")
        return {"v": 1, "kind": kind}
    if msg.get("page_type") not in PAGE_TYPES:
        raise Invalid("unknown page type")
    url = msg.get("url")
    if not isinstance(url, str):
        raise Invalid("url must be text")
    out = {"v": 1, "kind": "page", "page_type": msg["page_type"], "url": check_url(url[:300]),
           "title": _s(msg.get("title", ""), LIMITS["title"], "title")}
    ts = msg.get("captured_at", 0)
    if not isinstance(ts, (int, float)) or isinstance(ts, bool) or ts < 0:
        raise Invalid("captured_at must be a number")
    out["captured_at"] = float(ts)
    out["tables"] = []
    for t in _list(msg.get("tables", []), LIMITS["tables"], "tables"):
        _only(t, {"headers", "rows"}, "table")
        headers = [_s(h, LIMITS["cell"], "header") for h in _list(t.get("headers", []), LIMITS["cells"], "headers")]
        rows = []
        for r in _list(t.get("rows", []), LIMITS["rows"], "rows"):
            rows.append([_s(c, LIMITS["cell"], "cell") for c in _list(r, LIMITS["cells"], "cells")])
        out["tables"].append({"headers": headers, "rows": rows})
    lists = msg.get("lists", {})
    _only(lists, {"attendance"}, "lists")
    out["lists"] = {"attendance": [_s(x, LIMITS["cell"], "list item")
                                   for x in _list(lists.get("attendance", []), LIMITS["list"], "list items")]}
    out["notices"] = []
    for n in _list(msg.get("notices", []), LIMITS["notices"], "notices"):
        _only(n, {"id", "title", "date"}, "notice")
        out["notices"].append({k: _s(n.get(k, ""), 200, f"notice {k}") for k in ("id", "title", "date")})
    out["events"] = []
    for e in _list(msg.get("events", []), LIMITS["events"], "events"):
        _only(e, {"day", "time", "text"}, "event")
        out["events"].append({k: _s(e.get(k, ""), 200, f"event {k}") for k in ("day", "time", "text")})
    return out
