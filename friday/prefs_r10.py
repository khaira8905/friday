"""Round 10 panel preferences (Phases 48-52), merged into prefs.ALLOWED. Same rules: data/state.json only, each value
validated, nothing here touches permissions (those change only through the PIN-protected policy writer)."""
from __future__ import annotations

import re

from friday.prefs import _choice, _match, _names, _num

HOTKEY_SPACE = re.compile(r"^(?:(?:ctrl|alt|shift|win)\+){1,3}(?:[a-z0-9]|f\d{1,2}|space)$")
HHMM = re.compile(r"^([01]?\d|2[0-3]):[0-5]\d$")


def _times(v, most: int = 6) -> list[str]:
    items = v if isinstance(v, list) else str(v).replace(";", ",").split(",")
    out = sorted({str(x).strip().zfill(5) for x in items if str(x).strip()})
    for t in out:
        if not HHMM.match(t):
            raise ValueError(f"'{t}' isn't a time like 17:00")
    if not out or len(out) > most:
        raise ValueError(f"give 1 to {most} times like 17:00, 23:00")
    return out


def _weekly(v) -> str:
    m = re.fullmatch(r"(mon|tue|wed|thu|fri|sat|sun)\w*\s+(\d{1,2}:\d{2})", str(v).strip().lower())
    if not m or not HHMM.match(m.group(2)):
        raise ValueError("use a day and a time, like 'sun 20:00'")
    return f"{m.group(1)} {m.group(2).zfill(5)}"


def _hhmm_or_blank(v) -> str:
    v = str(v).strip()
    return _match(v.zfill(5), HHMM) if v else ""


def _workspace(v) -> dict:
    """Clap workspace: apps (names), sites (https URLs), one music link. Opening them is ordinary open_app/open_url."""
    if not isinstance(v, dict):
        raise ValueError("the workspace is apps, sites and a music link")
    urls = [str(u).strip()[:300] for u in (v.get("sites") or [])][:8]
    music = str(v.get("music") or "").strip()[:300]
    for u in urls + ([music] if music else []):
        if not u.startswith("https://"):
            raise ValueError(f"links must start with https:// ({u[:40]})")
    return {"apps": _names(v.get("apps") or [])[:8], "sites": urls, "music": music, "panel": bool(v.get("panel", True))}


EXTRA = {
    # Phase 48: power profiles, calmer orb, Quick Ask, heat guard thresholds
    "power.profile": lambda v: _choice(v, ("auto", "eco", "balanced", "performance")),
    "orb.still": lambda v: bool(v),
    "orb.click": lambda v: _choice(v, ("quick", "panel")),
    "hotkeys.quick_ask": lambda v: _match(str(v).lower().replace(" ", ""), HOTKEY_SPACE),
    "heat.cpu_friday": lambda v: _num(v, 40, 100),
    "heat.cpu_system": lambda v: _num(v, 60, 100),
    # Phase 49: local models
    "local.routing": lambda v: bool(v),
    "local.npu": lambda v: bool(v),
    "local.eco_on_battery": lambda v: bool(v),
    # Phase 50: Amizone through the extension
    "amizone.sync_times": lambda v: _times(v),
    "amizone.weekly": lambda v: _weekly(v),
    "amizone.weekly_on": lambda v: bool(v),
    "amizone.go_backup": lambda v: bool(v),                  # experimental go-amizone backup sync, off by default
    # Phase 51: wake word, clap launcher, briefs, planner
    "wake.enabled": lambda v: bool(v),
    "clap.enabled": lambda v: bool(v),
    "clap.workspace": lambda v: _workspace(v),
    "brief.morning": _hhmm_or_blank,
    "brief.evening": _hhmm_or_blank,
    "brief.speak": lambda v: bool(v),
    "planner.reminders": lambda v: bool(v),
    "planner.day": lambda v: _match(str(v), re.compile(r"^\d{2}:\d{2}-\d{2}:\d{2}$")),
}
