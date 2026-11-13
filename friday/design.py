"""Full themes and design settings (Phase 33).

A full theme sets every colour token (background, surface, borders, text, muted text, accent, success, warning,
danger, glow) plus the orb palette, and passes WCAG AA (4.5:1 for text and for text on the accent). Built in: six
light (Cream, Paper, Sakura, Sage, Sand, Linen) and seven dark (Midnight, Graphite, Obsidian, Forest, Plum, Mocha,
Nord) themes, hand-tuned; the Phase 28 orb themes (Solar, Magma, ...) stay as dark themes; "auto" follows Windows'
light/dark app setting with a chosen pair. User themes (design editor) are stored as validated prefs.
"""
from __future__ import annotations

import re
import winreg

from friday import themes

HEX = themes.HEX
TOKENS = ("bg", "surface", "line", "text", "muted", "accent", "ok", "warn", "bad", "glow")


def _t(label, mode, bg, surface, line, text, muted, accent, ok, warn, bad, glow, orb, particles="dust"):
    return {"label": label, "mode": mode, "tokens": dict(zip(TOKENS, (bg, surface, line, text, muted, accent, ok, warn,
                                                                         bad, glow))),
            "orb": {"core": list(orb), "particles": particles}}


FULL = {
    # ---- light ----
    "cream":    _t("Cream", "light", "#f7f1e6", "#fffaf1", "#e3d6c2", "#2b1d14", "#6b5545", "#a84a24", "#2f7a46",
                   "#8a5a00", "#b3261e", "#e8a27c", ("#fff3e6", "#c96a3f", "#5a2a14"), "embers"),
    "paper":    _t("Paper", "light", "#ffffff", "#f6f7f9", "#dde1e6", "#111418", "#5b6470", "#1f5fd6", "#1e7a3c",
                   "#8a5300", "#c0262d", "#9bbcff", ("#eef4ff", "#2f6fe0", "#0b2a66"), "dust"),
    "sakura":   _t("Sakura", "light", "#fdf7f8", "#ffffff", "#f0d9de", "#2a2326", "#6d5c62", "#b4466b", "#2e7a4f",
                   "#8a5600", "#b3261e", "#f4b6c8", ("#fff0f4", "#e07a9b", "#5c1f33"), "shards"),
    "sage":     _t("Sage", "light", "#eef2ee", "#f8faf7", "#d3ddd3", "#1d2e22", "#536456", "#2f6b47", "#256d3c",
                   "#7d5600", "#ae2b25", "#a9cfb4", ("#f0fbf3", "#4f9a6b", "#173823"), "bubbles"),
    "sand":     _t("Sand", "light", "#f3ead9", "#fbf5e9", "#dfd0b4", "#3a2a17", "#6e5a40", "#7a570c", "#3c7034",
                   "#8a4f00", "#a8321f", "#e3c27a", ("#fff7e2", "#c79a2e", "#4a3307"), "sparks"),
    "linen":    _t("Linen", "light", "#eff1f4", "#f9fafb", "#d6dae1", "#14213d", "#4f5b70", "#1f3c88", "#2b6d3f",
                   "#835200", "#ab2b2b", "#9db3e8", ("#eef3ff", "#3d5fb5", "#0f1d45"), "snow"),
    # ---- dark ----
    "neon":     _t("Neon", "dark", "#0a0818", "#15122b", "#2c2750", "#f3f0ff", "#a9a3c9", "#ff2e93", "#3fe0a8",
                   "#ffb02e", "#ff6b81", "#8b4dff", ("#ffe3f3", "#ff2e93", "#2a0f4d"), "shards"),
    "midnight": _t("Midnight", "dark", "#0a1020", "#111a2e", "#22304d", "#e6eefc", "#93a3bf", "#3ad3ff", "#45d88f",
                   "#ffb84d", "#ff6b6b", "#3ad3ff", ("#dff8ff", "#3ad3ff", "#06304a"), "dust"),
    "graphite": _t("Graphite", "dark", "#161718", "#1f2022", "#323438", "#f2f2f2", "#a2a5aa", "#ff8a3d", "#4fd08a",
                   "#ffc14d", "#ff6464", "#ff8a3d", ("#ffe6d4", "#ff8a3d", "#4a1f05"), "sparks"),
    "obsidian": _t("Obsidian", "dark", "#000000", "#0b0b0c", "#26241f", "#f5efe1", "#a39c8c", "#e6b84a", "#58d18f",
                   "#ffc85a", "#ff6a5f", "#e6b84a", ("#fff6dc", "#e6b84a", "#3d2b03"), "sparks"),
    "forest":   _t("Forest", "dark", "#0c1a14", "#13241c", "#24402f", "#e3f5ea", "#8fb39f", "#5fe3a8", "#5fe3a8",
                   "#f2c14e", "#ff7a6b", "#5fe3a8", ("#e6fff3", "#5fe3a8", "#0a3a25"), "bubbles"),
    "plum":     _t("Plum", "dark", "#1a1022", "#24172f", "#3d2a4d", "#f3e9f7", "#b39cc2", "#ffb38a", "#62d69a",
                   "#ffc66b", "#ff7a8a", "#c58cff", ("#fff0e6", "#ffb38a", "#4a1d3d"), "shards"),
    "mocha":    _t("Mocha", "dark", "#1c1410", "#261c16", "#3f3026", "#f4ebe1", "#b6a291", "#e8c39e", "#7fd19b",
                   "#f2c16b", "#ff7f6e", "#e8c39e", ("#fff4e6", "#d9a675", "#3d2414"), "embers"),
    "nord":     _t("Nord-style", "dark", "#232831", "#2b313c", "#3d4554", "#eceff4", "#a3adbf", "#88c0d0", "#a3d4a0",
                   "#ebcb8b", "#e5848e", "#88c0d0", ("#eaf6fb", "#88c0d0", "#1f3b47"), "snow"),
}
FULL["neon"]["accent3"] = "#2ee6d6"      # the third stop of the Neon Glass gradient (pink, violet, aqua)

# Round 9b, "Neon Glass": round glass panels over an aurora background, Onest for text (bundled with the panel).
DEFAULT_SETTINGS = {
    "font_text": "Onest", "font_mono": "Cascadia Code", "base_size": 14.0, "line_height": 1.5,
    "letter_spacing": 0.0, "heading_weight": 600, "mono_readouts": True, "radius": 20, "border": 1,
    "density": "comfortable", "shadow": 0.3, "glass": True, "motion_speed": 1.0, "motion_intensity": 1.0,
    "reduce_motion": False, "background": "aurora", "effects": True,
}
RANGES = {"base_size": (11.0, 18.0), "line_height": (1.1, 1.9), "letter_spacing": (-0.5, 2.0),
          "heading_weight": (300, 900), "radius": (0, 24), "border": (0, 3), "shadow": (0.0, 1.0),
          "motion_speed": (0.25, 2.0), "motion_intensity": (0.0, 2.0)}
CHOICES = {"density": ("compact", "comfortable", "roomy"), "background": ("aurora", "plain", "grid", "dots", "noise", "gradient")}
FONT_RX = re.compile(r"^[A-Za-z0-9 .\-]{1,60}$")


def tokens_for(name: str, custom: dict | None = None) -> dict:
    """Every token for a built-in full theme, a user theme, or an accent-only orb theme (dark base)."""
    if custom and name in custom:
        return dict(custom[name]["tokens"])
    if name in FULL:
        return dict(FULL[name]["tokens"])
    p = themes.palette(name)
    return {"bg": p["bg"], "surface": p["panel"], "line": p["line"], "text": p["text"], "muted": p["muted"],
            "accent": p["accent"], "ok": p["ok"], "warn": p["warn"], "bad": p["bad"], "glow": p["accent"]}


def on_accent(accent: str) -> str:
    return max(("#06080b", "#ffffff"), key=lambda c: themes.contrast(c, accent))


def problems(t: dict) -> list[str]:
    """Plain warnings for text that would be hard to read (WCAG AA 4.5:1)."""
    pairs = [("text", "bg"), ("text", "surface"), ("muted", "bg"), ("muted", "surface"), ("accent", "bg"),
             ("accent", "surface")]
    out = []
    for fg, bg in pairs:
        r = themes.contrast(t[fg], t[bg])
        if r < 4.5:
            out.append(f"{fg} on {bg} is {r:.1f}:1 (needs 4.5:1)")
    r = themes.contrast(on_accent(t["accent"]), t["accent"])
    if r < 4.5:
        out.append(f"button text on the accent is {r:.1f}:1 (needs 4.5:1)")
    for k in ("ok", "warn", "bad"):
        if themes.contrast(t[k], t["bg"]) < 3.0:
            out.append(f"{k} colour is hard to see on the background")
    return out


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
        return str(get("ui.auto_light", "paper") if windows_light_mode() else get("ui.auto_dark", "midnight"))
    return name


def settings(get) -> dict:
    s = dict(DEFAULT_SETTINGS)
    s.update({k: v for k, v in (get("design.settings", {}) or {}).items() if k in DEFAULT_SETTINGS})
    return s


def clean_settings(v: dict) -> dict:
    if not isinstance(v, dict):
        raise ValueError("design settings must be a mapping")
    out = {}
    for k, x in v.items():
        if k in RANGES:
            lo, hi = RANGES[k]
            out[k] = max(lo, min(hi, type(lo)(x)))
        elif k in CHOICES:
            if x not in CHOICES[k]:
                raise ValueError(f"{k} must be one of {', '.join(CHOICES[k])}")
            out[k] = x
        elif k in ("font_text", "font_mono"):
            if not FONT_RX.match(str(x)):
                raise ValueError("font names are letters, digits, spaces, dots and dashes")
            out[k] = str(x)
        elif k in ("mono_readouts", "glass", "reduce_motion", "effects"):
            out[k] = bool(x)
    return out


def clean_theme(t: dict) -> dict:
    """A user theme: label, light/dark, every token a #rrggbb colour, optional orb core colours."""
    if not isinstance(t, dict) or not isinstance(t.get("tokens"), dict):
        raise ValueError("a theme needs its colour tokens")
    toks = {k: str(t["tokens"].get(k, "")) for k in TOKENS}
    bad = [k for k, v in toks.items() if not HEX.match(v)]
    if bad:
        raise ValueError("these need a #rrggbb colour: " + ", ".join(bad))
    orb = t.get("orb") or {}
    core = [c for c in (orb.get("core") or []) if isinstance(c, str) and HEX.match(c)][:3]
    if len(core) != 3:
        core = list(themes.derive(toks["accent"])["core"])
    return {"label": str(t.get("label") or "My theme")[:40], "mode": "light" if t.get("mode") == "light" else "dark",
            "tokens": toks, "orb": {"core": core, "particles": str(orb.get("particles") or "dust")[:12]}}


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
    """The palette the panel shows now (auto resolved, the user's saved themes included), plus its design settings."""
    name = resolve_name(get)
    custom = get("design.themes", {}) or {}
    acc = [str(get(k, "") or "") for k in ("ui.accent", "ui.accent2", "ui.accent3")]
    p = themes.palette(name, acc[0], acc[1], acc[2], custom=custom)
    p["problems"] = problems(tokens_for(name, custom)) if (name in FULL or name in custom) else []
    return p


def orb_theme_name(get) -> str:
    """The orb follows the panel theme unless it has its own (`orb.theme`)."""
    own = str(get("orb.theme", "follow") or "follow")
    return resolve_name(get) if own == "follow" else own
