"""Orb editor settings (Phase 28): everything the Settings tab's orb editor can change, plus saved presets.

Render settings (density, spikes, glow, rings, intensity, per-state colours) change how frames are drawn, so they are
part of the frame-cache key. Window settings (opacity, speed, fps cap, always on top, click-through, hide in
full-screen apps) only change playback. Values live in panel prefs (data/state.json, prefs.ALLOWED).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday

STATES = ("idle", "listening", "thinking", "speaking", "approval", "browser", "error", "paused")
RANGES = {"opacity": (0.3, 1.0), "speed": (0.25, 2.0), "density": (0.0, 2.0), "spike": (0.3, 2.0), "glow": (0.0, 2.0),
          "rings": (0, 3), "intensity": (0.0, 2.0), "fps": (5, 30)}


@dataclass
class Look:
    opacity: float = 1.0
    speed: float = 1.0
    density: float = 1.0
    spike: float = 1.0
    glow: float = 1.0
    rings: int = 3
    intensity: float = 1.0
    fps: int = 30
    on_top: bool = True
    click_through: bool = False
    hide_fullscreen: bool = True
    ring_menu: bool = True
    cursor_react: bool = True
    state_colors: dict = field(default_factory=dict)

    def render_key(self) -> str:
        """Short hash of the settings that change the drawing (so a change re-renders and re-caches)."""
        r = {k: getattr(self, k) for k in ("density", "spike", "glow", "rings", "intensity")}
        r["sc"] = sorted(self.state_colors.items())
        return hashlib.sha1(json.dumps(r, sort_keys=True).encode()).hexdigest()[:8]


def clamp(name: str, v):
    lo, hi = RANGES[name]
    v = type(lo)(v)
    return max(lo, min(hi, v))


def from_prefs(get) -> Look:
    """Builds a Look from a settings getter (core.settings.get), ignoring anything invalid."""
    look = Look()
    for k in RANGES:
        try:
            setattr(look, k, clamp(k, get(f"orb.{k}", getattr(look, k))))
        except (TypeError, ValueError):
            pass
    for k in ("on_top", "click_through", "hide_fullscreen", "ring_menu"):
        v = get(f"orb.{k}", getattr(look, k))
        if isinstance(v, bool):
            setattr(look, k, v)
    effects = (get("design.settings", {}) or {}).get("effects", True)     # the design editor's effects switch
    look.cursor_react = bool(get("orb.cursor_react", True)) and effects is not False
    sc = get("orb.state_colors", {}) or {}
    if isinstance(sc, dict):
        from friday.themes import HEX
        look.state_colors = {s: c for s, c in sc.items() if s in STATES and isinstance(c, str) and HEX.match(c)}
    return look


def look(core: "Friday") -> Look:
    return from_prefs(core.settings.get)


# ---- presets --------------------------------------------------------------------------------------------------
PRESET_KEYS = ("ui.theme", "ui.accent", "ui.accent2", "ui.accent3", "orb.size") + tuple(f"orb.{k}" for k in RANGES) + \
              ("orb.on_top", "orb.click_through", "orb.hide_fullscreen", "orb.ring_menu", "orb.state_colors")


def save_preset(core: "Friday", name: str) -> dict:
    from friday import prefs
    name = (name or "").strip()[:40]
    if not name:
        raise ValueError("give the preset a name")
    presets = dict(core.settings.get("orb.presets", {}) or {})
    if name not in presets and len(presets) >= 20:
        raise ValueError("at most 20 presets")
    presets[name] = {k: core.settings.get(k) for k in PRESET_KEYS if core.settings.get(k) is not None}
    prefs.set_pref(core, "orb.presets", presets)
    return presets[name]


def load_preset(core: "Friday", name: str) -> None:
    from friday import prefs
    p = (core.settings.get("orb.presets", {}) or {}).get(name)
    if not p:
        raise ValueError(f"no preset called {name}")
    for k, v in p.items():
        if k in PRESET_KEYS:
            prefs.set_pref(core, k, v)          # each value is validated by prefs.ALLOWED again


def as_dict(lk: Look) -> dict:
    return asdict(lk)
