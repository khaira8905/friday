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
KOKORO_VOICE = re.compile(r"^[a-z]{2}_[a-z0-9]{1,24}$")
KOKORO_MIX = re.compile(r"^([a-z]{2}_[a-z0-9]{1,24})?$")
HOTKEY = re.compile(r"^(?:(?:ctrl|alt|shift|win)\+){1,3}(?:[a-z0-9]|f\d{1,2})$")

# key -> validator returning the cleaned value or raising ValueError
ALLOWED: dict[str, Any] = {
    "local.ram_budget_gb": lambda v: _num(v, 1.0, 8.0),
    "local.ctx": lambda v: int(_num(v, 2048, 32768)) // 1024 * 1024,      # Phase 37: context, default 4096
    "local.model": lambda v: _match(v, re.compile(r"^[a-z0-9][a-z0-9._\-]*(:[a-z0-9._\-]+)?$")),
    "browser.default": lambda v: _choice(v, ("chrome", "brave")),
    "ui.theme": lambda v: _match(str(v).lower(), re.compile(r"^[a-z0-9_-]{1,30}$")),   # built-in, saved or "auto"
    "ui.auto_light": lambda v: _match(str(v).lower(), re.compile(r"^[a-z0-9_-]{1,30}$")),
    "ui.auto_dark": lambda v: _match(str(v).lower(), re.compile(r"^[a-z0-9_-]{1,30}$")),
    "orb.theme": lambda v: _match(str(v).lower(), re.compile(r"^[a-z0-9_-]{1,30}$")),
    "design.settings": lambda v: __import__("friday.design", fromlist=["x"]).clean_settings(v),
    "design.themes": lambda v: __import__("friday.design", fromlist=["x"]).clean_themes(v),
    "orb.size": lambda v: _choice(v, ("small", "medium", "large")),
    "focus.enabled": lambda v: bool(v),
    "focus.hours": lambda v: _match(v, re.compile(r"^\d{1,2}:\d{2}-\d{1,2}:\d{2}$")),
    "focus.sites": lambda v: [str(s).strip().lower()[:80] for s in (v if isinstance(v, list) else str(v).split(",")) if str(s).strip()][:50],
    "briefing.time": lambda v: _match(v, re.compile(r"^(\d{1,2}:\d{2})?$")),
    "ui.accent": lambda v: _match(v, HEX),
    "ui.mini": lambda v: bool(v),
    "voice.whisper_model": lambda v: _choice(v, ("tiny", "base")),
    "voice.speak_replies": lambda v: bool(v),
    "heartbeat.enabled": lambda v: bool(v),                                       # Phase 42
    "heartbeat.minutes": lambda v: _num(v, 10, 240),
    "heartbeat.max_per_day": lambda v: int(_num(v, 1, 48)),
    "dictation.enabled": lambda v: bool(v),                                       # Phase 41
    "dictation.key": lambda v: _choice(str(v).lower(), ("right ctrl", "left ctrl", "right alt", "right shift",
                                                        "caps lock", "scroll lock", "pause", "insert")),
    "dictation.cleanup": lambda v: _choice(v, ("off", "rules", "brain")),
    "dictation.script": lambda v: _choice(v, ("roman", "devanagari")),
    "hotkeys.push_to_talk": lambda v: _match(str(v).lower(), HOTKEY),
    "hotkeys.screen_question": lambda v: _match(str(v).lower(), HOTKEY),
    "hotkeys.panel": lambda v: _match(str(v).lower(), HOTKEY),
    "hotkeys.screen_memory_pause": lambda v: _match(str(v).lower(), HOTKEY),       # Phase 45
    "screenmem.enabled": lambda v: bool(v),
    "screenmem.ocr_minutes": lambda v: _num(v, 1, 30),
    "screenmem.keep_days": lambda v: _num(v, 1, 30),
    "screenmem.exclude": lambda v: [str(x).strip()[:60] for x in (v if isinstance(v, list) else str(v).split(","))
                                    if str(x).strip()][:50],
    "orb.position": lambda v: [int(v[0]), int(v[1])],
    # Phase 28: up to three custom colours and the orb editor
    "ui.accent2": lambda v: _match(v, HEX),
    "ui.accent3": lambda v: _match(v, HEX),
    "orb.opacity": lambda v: _num(v, 0.3, 1.0),
    "orb.speed": lambda v: _num(v, 0.2, 2.0),
    "orb.density": lambda v: _num(v, 0.0, 2.0),
    "orb.spike": lambda v: _num(v, 0.3, 2.0),
    "orb.glow": lambda v: _num(v, 0.0, 2.0),
    "orb.intensity": lambda v: _num(v, 0.0, 2.0),
    "orb.rings": lambda v: int(_num(v, 0, 3)),
    "orb.fps": lambda v: int(_num(v, 5, 30)),
    "orb.on_top": lambda v: bool(v),
    "orb.click_through": lambda v: bool(v),
    "orb.hide_fullscreen": lambda v: bool(v),
    "orb.ring_menu": lambda v: bool(v),
    "orb.cursor_react": lambda v: bool(v),
    "voice.rate": lambda v: int(_num(v, 100, 300)),
    "voice.tts_voice": lambda v: str(v).strip()[:80],
    # Phase 39: Kokoro voice (built-in voices only)
    "voice.engine": lambda v: _choice(v, ("kokoro", "sapi")),
    "voice.kokoro_voice": lambda v: _match(v, KOKORO_VOICE),
    "voice.kokoro_voice_hi": lambda v: _match(v, KOKORO_VOICE),
    "voice.kokoro_mix": lambda v: _match(v, KOKORO_MIX),
    "voice.kokoro_mix_percent": lambda v: int(_num(v, 0, 100)),
    "voice.speed": lambda v: _num(v, 0.5, 2.0),
    "voice.barge_in": lambda v: bool(v),
    "amizone.sync_hours": lambda v: _num(v, 1, 24),
    "amizone.mode": lambda v: _choice(v, ("both", "extension")),   # Phase 36: extension-only = no password
    "amizone.warn_percent": lambda v: _num(v, 50, 100),
    "amizone.danger_percent": lambda v: _num(v, 50, 100),
    "amizone.alert_offsets_h": lambda v: sorted({int(_num(x, 1, 336)) for x in
                                                 (v if isinstance(v, list) else str(v).split(",")) if str(x).strip()})[:5],
    "panel.geometry": lambda v: _geometry(v),
    "home.widgets": lambda v: _widgets(v),
    "home.scratch": lambda v: str(v)[:4000],
    "memory.budget_mb": lambda v: _num(v, 150, 1000),
    "ui.compact": lambda v: bool(v),
    "ui.onboarded": lambda v: bool(v),
    "profile": lambda v: __import__("friday.profile", fromlist=["clean"]).clean(v),    # Phase 47: Settings > Profile          # the first-run welcome was finished or skipped
    "ui.tab": lambda v: _match(v, re.compile(r"^[a-z]{0,20}$")),
    "orb.state_colors": lambda v: _state_colors(v),
    "orb.presets": lambda v: _presets(v),
    # Phase 29: quiet-mode allow-lists and the Focus app block list
    "quiet.allow_contacts": lambda v: _names(v),
    "quiet.allow_kinds": lambda v: [k for k in _names(v) if k in ("alarm", "reminder", "timer", "amizone",
                                                                  "amizone_danger", "approval", "handoff")],
    "quiet.block_apps": lambda v: [re.sub(r"[^a-z0-9._-]", "", n.lower()) for n in _names(v)][:30],
}


WIDGET_IDS = ("clock", "weather", "system", "attendance", "deadlines", "mail", "streak", "notes", "today", "actions")


def _widgets(v) -> list:
    """Home widget layout (Phase 35): [{id, w 1-3, h 1-2}], each widget at most once."""
    if not isinstance(v, list):
        raise ValueError("the widget layout must be a list")
    out, seen = [], set()
    for x in v[:12]:
        if isinstance(x, dict) and x.get("id") in WIDGET_IDS and x["id"] not in seen:
            seen.add(x["id"])
            out.append({"id": x["id"], "w": max(1, min(3, int(x.get("w", 1)))), "h": max(1, min(2, int(x.get("h", 1))))})
    return out


def _geometry(v) -> dict:
    """monitor id 'l,t,r,b' -> [left, top, right, bottom] of the panel on that monitor (Phase 32)."""
    if not isinstance(v, dict) or len(v) > 8:
        raise ValueError("geometry must map at most 8 monitors")
    out = {}
    for k, r in v.items():
        if re.fullmatch(r"-?\d+,-?\d+,-?\d+,-?\d+", str(k)) and isinstance(r, list) and len(r) == 4:
            out[str(k)] = [int(x) for x in r]
    return out


def _names(v) -> list:
    items = v if isinstance(v, list) else str(v).split(",")
    return [str(s).strip()[:60] for s in items if str(s).strip()][:50]
THEME_CHOICES = ("solar", "magma", "toxic", "nebula", "arctic", "bloodmoon", "holo", "monochrome", "arc", "crimson",
                 "emerald", "amber", "violet", "ice", "mono", "custom")


def _state_colors(v) -> dict:
    from friday.orb_look import STATES
    if not isinstance(v, dict):
        raise ValueError("state colours must be a mapping")
    return {s: c for s, c in v.items() if s in STATES and isinstance(c, str) and HEX.match(c)}


def _presets(v) -> dict:
    """name -> {pref key: value}; only orb/theme keys, and each value is validated again when a preset is loaded."""
    from friday.orb_look import PRESET_KEYS
    if not isinstance(v, dict) or len(v) > 20:
        raise ValueError("presets must be a mapping of at most 20 names")
    out = {}
    for name, p in v.items():
        if isinstance(p, dict):
            out[str(name)[:40]] = {k: x for k, x in p.items() if k in PRESET_KEYS and k != "orb.presets"
                                   and isinstance(x, (str, int, float, bool, dict))}
    return out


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


_MISSING = "__unset__"
NO_UNDO = {"orb.position", "panel.geometry", "ui.tab", "ui.mini", "home.scratch", "ui.onboarded"}     # moves and navigation aren't "edits"


def undo(core: "Friday") -> dict | None:
    """Puts the last changed setting back (removing it if it had no value before). Returns what was undone."""
    hist = list(core.state.get("prefs_history") or [])
    if not hist:
        return None
    last = hist.pop()
    prefs = get_all(core)
    if last["old"] == _MISSING:
        prefs.pop(last["key"], None)
    else:
        prefs[last["key"]] = last["old"]
    core.state.set("prefs", prefs)
    core.state.set("prefs_history", hist)
    core.audit.log("undo_pref", {"key": last["key"]}, "-", "user", "", origin="user")
    core.emit("state")
    return last


def get_all(core: "Friday") -> dict:
    return dict(core.state.get("prefs") or {})


def set_pref(core: "Friday", key: str, value: Any) -> Any:
    if key not in ALLOWED:
        raise ValueError(f"'{key}' can't be changed from the panel (edit config/friday.yaml yourself)")
    clean = ALLOWED[key](value)
    prefs = get_all(core)
    if key not in NO_UNDO and prefs.get(key, _MISSING) != clean:   # Phase 35: undo for settings and theme edits
        hist = list(core.state.get("prefs_history") or [])
        hist.append({"key": key, "old": prefs.get(key, _MISSING), "new": clean})
        core.state.set("prefs_history", hist[-50:])
    prefs[key] = clean
    core.state.set("prefs", prefs)
    core.audit.log("set_pref", {"key": key, "value": clean}, "-", "user", "", origin="user")
    core.emit("state")
    return clean


from friday.prefs_r10 import EXTRA as _ROUND10  # noqa: E402  (Round 10 keys live in their own file)

ALLOWED.update(_ROUND10)
