"""Full themes and design settings (Phase 33, rebuilt on DESIGN.md's tokens in Phase 47).

A full theme is a neutral greyscale (a few percent of tint at most) plus ONE accent, built by friday.tokens.build so
every text token meets WCAG AA. Light: Cream, Paper, Sakura, Sage, Sand, Linen. Dark: Graphite, Neon, Midnight,
Obsidian, Forest, Plum, Mocha, Nord. The Phase 28 orb themes (Solar, Magma, ...) also give the panel a neutral dark
base plus their accent. "auto" follows Windows' light/dark app setting with a chosen pair. User themes from the design
editor are stored as validated prefs; themes saved before Phase 47 are converted (tokens.migrate).

Design settings are limited to what DESIGN.md allows: text font, size step, density, reduce motion, effects.
"""
from __future__ import annotations

import re
import winreg

from friday import themes, tokens

HEX = themes.HEX
TOKENS = tokens.TOKENS


def _t(label, mode, accent, tint="", orb=None, particles="dust"):
    tk = tokens.build(mode, accent, tint)
    core = list(orb) if orb else list(themes.derive(tk["accent"])["core"])
    return {"label": label, "mode": mode, "tokens": tk, "orb": {"core": core, "particles": particles}}


FULL = {
    # ---- light ----
    "cream":    _t("Cream", "light", "#a84a24", "#f7f1e6", ("#fff3e6", "#c96a3f", "#5a2a14"), "embers"),
    "paper":    _t("Paper", "light", "#1f5fd6", "", ("#eef4ff", "#2f6fe0", "#0b2a66"), "dust"),
    "sakura":   _t("Sakura", "light", "#b4466b", "#fdf7f8", ("#fff0f4", "#e07a9b", "#5c1f33"), "shards"),
    "sage":     _t("Sage", "light", "#2f6b47", "#eef2ee", ("#f0fbf3", "#4f9a6b", "#173823"), "bubbles"),
    "sand":     _t("Sand", "light", "#7a570c", "#f3ead9", ("#fff7e2", "#c79a2e", "#4a3307"), "sparks"),
    "linen":    _t("Linen", "light", "#1f3c88", "#eff1f4", ("#eef3ff", "#3d5fb5", "#0f1d45"), "snow"),
    # ---- dark ----
    "graphite": _t("Graphite", "dark", "#ff8a3d", "", ("#ffe6d4", "#ff8a3d", "#4a1f05"), "sparks"),
    "neon":     _t("Neon", "dark", "#ff2e93", "#0a0818", ("#ffe3f3", "#ff2e93", "#2a0f4d"), "shards"),
    "midnight": _t("Midnight", "dark", "#3ad3ff", "#0a1020", ("#dff8ff", "#3ad3ff", "#06304a"), "dust"),
    "obsidian": _t("Obsidian", "dark", "#e6b84a", "", ("#fff6dc", "#e6b84a", "#3d2b03"), "sparks"),
    "forest":   _t("Forest", "dark", "#5fe3a8", "#0c1a14", ("#e6fff3", "#5fe3a8", "#0a3a25"), "bubbles"),
    "plum":     _t("Plum", "dark", "#ffb38a", "#1a1022", ("#fff0e6", "#ffb38a", "#4a1d3d"), "shards"),
    "mocha":    _t("Mocha", "dark", "#e8c39e", "#1c1410", ("#fff4e6", "#d9a675", "#3d2414"), "embers"),
    "nord":     _t("Nord-style", "dark", "#88c0d0", "#232831", ("#eaf6fb", "#88c0d0", "#1f3b47"), "snow"),
}

DEFAULT_SETTINGS = {
    "font_text": "Segoe UI Variable Text", "font_mono": "Cascadia Code", "base_size": 14.0, "density": "comfortable",
    "reduce_motion": False, "effects": True, "mono_readouts": True,
}
RANGES = {"base_size": (13.0, 16.0)}
CHOICES = {"density": ("compact", "comfortable")}
FONT_RX = re.compile(r"^[A-Za-z0-9 .\-]{1,60}$")


def tokens_for(name: str, custom: dict | None = None) -> dict:
    """Every token for a built-in full theme, a user theme, or an accent-only orb theme (neutral dark base)."""
    if custom and name in custom:
        t = custom[name]
        return tokens.migrate(t["tokens"], t.get("mode", "dark"))
    if name in FULL:
        return dict(FULL[name]["tokens"])
    p = themes.palette(name)
    return {k: p[k] for k in TOKENS}


def on_accent(accent: str) -> str:
    return tokens.on_accent(accent)


def problems(t: dict) -> list[str]:
    return tokens.problems(t)


def windows_light_mode() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return bool(winreg.QueryValueEx(k, "AppsUseLightTheme")[0])
    except OSError:
        return False


def resolve_name(get) -> str:
    """The theme to show now ('auto' picks the light or dark one by Windows' setting)."""
    name = str(get("ui.theme", themes.DEFAULT) or themes.DEFAULT)
    if name == "auto":
        return str(get("ui.auto_light", "paper") if windows_light_mode() else get("ui.auto_dark", "graphite"))
    return name


def settings(get) -> dict:
    s = dict(DEFAULT_SETTINGS)
    s.update({k: v for k, v in (get("design.settings", {}) or {}).items() if k in DEFAULT_SETTINGS})
    return s


def clean_settings(v: dict) -> dict:
    """Validates design settings; keys from before Phase 47 (radius, glass, background...) are dropped, not errors."""
    if not isinstance(v, dict):
        raise ValueError("design settings must be a mapping")
    out = {}
    for k, x in v.items():
        if k in RANGES:
            lo, hi = RANGES[k]
            out[k] = max(lo, min(hi, float(x)))
        elif k in CHOICES:
            if x not in CHOICES[k]:
                raise ValueError(f"{k} must be one of {', '.join(CHOICES[k])}")
            out[k] = x
        elif k in ("font_text", "font_mono"):
            if not FONT_RX.match(str(x)):
                raise ValueError("font names are letters, digits, spaces, dots and dashes")
            out[k] = str(x)
        elif k in ("mono_readouts", "reduce_motion", "effects"):
            out[k] = bool(x)
    return out


def clean_theme(t: dict) -> dict:
    """A user theme: label, light/dark, every token a #rrggbb colour (old-format themes are converted)."""
    if not isinstance(t, dict) or not isinstance(t.get("tokens"), dict):
        raise ValueError("a theme needs its colour tokens")
    mode = "light" if t.get("mode") == "light" else "dark"
    raw = {k: str(v) for k, v in t["tokens"].items()}
    if not all(HEX.match(raw.get(k, "")) for k in TOKENS):
        if not HEX.match(raw.get("accent", "")):
            raise ValueError("these need a #rrggbb colour: accent")
        raw = tokens.migrate(raw, mode)
    toks = {k: raw[k] for k in TOKENS}
    orb = t.get("orb") or {}
    core = [c for c in (orb.get("core") or []) if isinstance(c, str) and HEX.match(c)][:3]
    if len(core) != 3:
        core = list(themes.derive(toks["accent"])["core"])
    return {"label": str(t.get("label") or "My theme")[:40], "mode": mode, "tokens": toks,
            "orb": {"core": core, "particles": str(orb.get("particles") or "dust")[:12]}}


def clean_themes(v: dict) -> dict:
    if not isinstance(v, dict) or len(v) > 30:
        raise ValueError("at most 30 saved themes")
    out = {}
    for key, t in v.items():
        k = re.sub(r"[^a-z0-9_-]", "", str(key).lower())[:30]
        if k and k not in FULL and k not in themes.LABELS:
            out[k] = clean_theme(t)
    return out


def palette_for(get) -> dict:
    """The palette the panel shows now (auto resolved, the user's saved themes included), plus its problems."""
    name = resolve_name(get)
    custom = get("design.themes", {}) or {}
    acc = [str(get(k, "") or "") for k in ("ui.accent", "ui.accent2", "ui.accent3")]
    p = themes.palette(name, acc[0], acc[1], acc[2], custom=custom)
    p["problems"] = problems(tokens_for(name, custom))
    return p


def orb_theme_name(get) -> str:
    """The orb follows the panel theme unless it has its own (`orb.theme`)."""
    own = str(get("orb.theme", "follow") or "follow")
    return resolve_name(get) if own == "follow" else own
