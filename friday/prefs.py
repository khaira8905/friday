"""Preferences the user changes from the orb/panel (RAM budget, theme, default browser...).

config/friday.yaml stays the user's own file: Friday never writes it. Changes made in the UI are stored in
data/state.json under "prefs" and override friday.yaml for an allowlisted set of keys only. Nothing here
touches permissions; those live in config/policy.yaml and change only through the PIN-protected helper.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from friday.core import Friday

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
HOTKEY = re.compile(r"^(?:(?:ctrl|alt|shift|win)\+){1,3}(?:[a-z0-9]|f\d{1,2})$")

# key -> validator returning the cleaned value or raising ValueError
ALLOWED: dict[str, Any] = {
    "local.ram_budget_gb": lambda v: _num(v, 1.0, 8.0),
    "local.model": lambda v: _match(v, re.compile(r"^[a-z0-9][a-z0-9._\-]*(:[a-z0-9._\-]+)?$")),
    "browser.default": lambda v: _choice(v, ("chrome", "brave")),
    "ui.theme": lambda v: _choice(v, ("arc", "crimson", "emerald", "amber", "violet", "ice", "mono", "custom")),
    "orb.size": lambda v: _choice(v, ("small", "medium", "large")),
    "focus.enabled": lambda v: bool(v),
    "focus.hours": lambda v: _match(v, re.compile(r"^\d{1,2}:\d{2}-\d{1,2}:\d{2}$")),
    "focus.sites": lambda v: [str(s).strip().lower()[:80] for s in (v if isinstance(v, list) else str(v).split(",")) if str(s).strip()][:50],
    "briefing.time": lambda v: _match(v, re.compile(r"^(\d{1,2}:\d{2})?$")),
    "ui.accent": lambda v: _match(v, HEX),
    "ui.mini": lambda v: bool(v),
    "voice.whisper_model": lambda v: _choice(v, ("tiny", "base")),
    "voice.speak_replies": lambda v: bool(v),
    "hotkeys.push_to_talk": lambda v: _match(str(v).lower(), HOTKEY),
    "hotkeys.screen_question": lambda v: _match(str(v).lower(), HOTKEY),
    "orb.position": lambda v: [int(v[0]), int(v[1])],
}


def _num(v, lo, hi):
    v = float(v)
    if not lo <= v <= hi:
        raise ValueError(f"must be between {lo} and {hi}")
    return round(v, 1)


def _choice(v, options):
    v = str(v).lower()
    if v not in options:
        raise ValueError("must be one of " + ", ".join(options))
    return v


def _match(v, rx):
    v = str(v)
    if not rx.match(v):
        raise ValueError("invalid value")
    return v


def get_all(core: "Friday") -> dict:
    return dict(core.state.get("prefs") or {})


def set_pref(core: "Friday", key: str, value: Any) -> Any:
    if key not in ALLOWED:
        raise ValueError(f"'{key}' can't be changed from the panel (edit config/friday.yaml yourself)")
    clean = ALLOWED[key](value)
    prefs = get_all(core)
    prefs[key] = clean
    core.state.set("prefs", prefs)
    core.audit.log("set_pref", {"key": key, "value": clean}, "-", "user", "", origin="user")
    core.emit("state")
    return clean
