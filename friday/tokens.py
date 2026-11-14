"""Phase 47: the colour tokens of DESIGN.md, and the themes built on them.

A theme is a neutral greyscale (optionally tinted a few percent toward one hue) plus ONE accent. build() makes every
token from (mode, tint hue, accent) and nudges the accent until links and the primary button meet WCAG AA:
  bg, surface, raised, hover, border, text, text2, text3, accent, ok, warn, bad   (+ on_accent, derived)
legacy() maps the result onto the names older code still reads (panel, line, muted, glow, accent2...).
"""
from __future__ import annotations

import colorsys

from friday.themes import HEX, contrast, hexc, rgb

TOKENS = ("bg", "surface", "raised", "hover", "border", "text", "text2", "text3", "accent", "ok", "warn", "bad")
# lightness of each neutral step (HLS)
DARK = {"bg": .085, "surface": .115, "raised": .15, "hover": .19, "border": .22, "text": .93, "text2": .70, "text3": .52}
LIGHT = {"bg": .965, "surface": 1.0, "raised": 1.0, "hover": .925, "border": .86, "text": .11, "text2": .37, "text3": .56}
STATUS = {"dark": {"ok": "#4ccf8a", "warn": "#f2b43c", "bad": "#ff6b6b"},
          "light": {"ok": "#1d7a43", "warn": "#8a5a00", "bad": "#c0262d"}}


def _hls(h: str) -> tuple[float, float, float]:
    r, g, b = (v / 255 for v in rgb(h))
    return colorsys.rgb_to_hls(r, g, b)


def _from_hls(h: float, l: float, s: float) -> str:  # noqa: E741
    return hexc(tuple(v * 255 for v in colorsys.hls_to_rgb(h % 1, max(0.0, min(1.0, l)), max(0.0, min(1.0, s)))))


def on_accent(accent: str) -> str:
    return max(("#0b0b0c", "#ffffff"), key=lambda c: contrast(c, accent))


def _fit_accent(accent: str, mode: str, bgs: list[str]) -> str:
    """Lighten (dark themes) or darken (light themes) the accent until it reads on every background and its own
    button text reads on it (4.5:1 both ways)."""
    h, l, s = _hls(accent)  # noqa: E741
    best = accent
    for _ in range(45):
        c = _from_hls(h, l, s)
        if min(contrast(c, b) for b in bgs) >= 4.5 and contrast(on_accent(c), c) >= 4.5:
            return c
        best = c
        l += 0.02 if mode == "dark" else -0.02  # noqa: E741
    return best


def build(mode: str, accent: str, tint: str = "", tint_sat: float = 0.06) -> dict:
    steps = DARK if mode == "dark" else LIGHT
    hue = _hls(tint)[0] if HEX.match(tint or "") else 0.0
    sat = tint_sat if HEX.match(tint or "") else 0.0
    t = {k: _from_hls(hue, l, sat / 2 if k.startswith("text") else sat) for k, l in steps.items()}
    t["accent"] = _fit_accent(accent if HEX.match(accent or "") else "#3b82f6", mode,
                              [t["bg"], t["surface"], t["raised"]])
    t.update(STATUS["dark" if mode == "dark" else "light"])
    return t


def problems(t: dict) -> list[str]:
    """Plain warnings where text would be hard to read (WCAG AA 4.5:1; status colours 3:1)."""
    out = []
    for fg in ("text", "text2", "accent"):
        for bg in ("bg", "surface", "raised"):
            r = contrast(t[fg], t[bg])
            if r < 4.5:
                out.append(f"{fg} on {bg} is {r:.1f}:1 (needs 4.5:1)")
    r = contrast(on_accent(t["accent"]), t["accent"])
    if r < 4.5:
        out.append(f"button text on the accent is {r:.1f}:1 (needs 4.5:1)")
    for k in ("ok", "warn", "bad"):
        if contrast(t[k], t["bg"]) < 3.0:
            out.append(f"{k} colour is hard to see on the background")
    return out


def migrate(old: dict, mode: str) -> dict:
    """A theme saved before Phase 47 (bg, surface, line, text, muted, accent, glow ...) on the new tokens."""
    if all(HEX.match(str(old.get(k, ""))) for k in TOKENS):
        return {k: old[k] for k in TOKENS}
    new = build(mode, str(old.get("accent", "")), str(old.get("bg", "")))
    for k in ("bg", "surface", "text", "accent", "ok", "warn", "bad"):
        if HEX.match(str(old.get(k, ""))):
            new[k] = old[k]
    if HEX.match(str(old.get("line", ""))):
        new["border"] = old["line"]
    if HEX.match(str(old.get("muted", ""))):
        new["text2"] = old["muted"]
    return new


def legacy(t: dict, mode: str) -> dict:
    """The names older panel/orb code reads, all derived from the tokens (glow and accent2 = the one accent)."""
    return {"bg": t["bg"], "panel": t["surface"], "surface": t["surface"], "raised": t["raised"], "hover": t["hover"],
            "line": t["border"], "border": t["border"], "text": t["text"], "muted": t["text2"], "text2": t["text2"],
            "text3": t["text3"], "accent": t["accent"], "accent2": t["accent"], "accent3": t["accent"],
            "glow": t["accent"], "accent_dim": t["hover"], "on_accent": on_accent(t["accent"]), "ok": t["ok"],
            "warn": t["warn"], "bad": t["bad"], "mode": mode}
