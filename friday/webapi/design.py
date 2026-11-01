"""Panel routes for the design editor (Phase 33): themes (built-in light/dark, orb themes, the user's saved ones),
contrast checks, installed fonts, and saving / renaming / deleting the user's themes (as validated prefs)."""
from __future__ import annotations

import re
import winreg
from typing import TYPE_CHECKING

from friday import design, prefs, themes
from friday.webapi import get, post

if TYPE_CHECKING:
    from friday.core import Friday

_fonts: list[str] = []


@get("/api/design")
def read_design(core: "Friday", q: dict) -> dict:
    g = core.settings.get
    custom = g("design.themes", {}) or {}
    current = str(g("ui.theme", themes.DEFAULT) or themes.DEFAULT)
    shown = design.resolve_name(g)
    return {"current": current, "shown": shown, "tokens": design.tokens_for(shown, custom),
            "problems": design.problems(design.tokens_for(shown, custom)), "settings": design.settings(g),
            "builtin": [{"key": k, "label": t["label"], "mode": t["mode"], "tokens": t["tokens"]}
                        for k, t in design.FULL.items()],
            "orb_themes": [{"key": k, "label": v, "accent": themes.palette(k)["accent"]}
                           for k, v in themes.LABELS.items() if k != "custom"],
            "custom": custom, "auto": {"light": g("ui.auto_light", "paper"), "dark": g("ui.auto_dark", "midnight")},
            "orb_theme": g("orb.theme", "follow"), "windows_light": design.windows_light_mode(),
            "tokens_list": list(design.TOKENS), "defaults": design.DEFAULT_SETTINGS}


@post("/api/design/check")
def check(core: "Friday", body: dict) -> dict:
    try:
        t = design.clean_theme({"tokens": body.get("tokens") or {}})
    except ValueError as e:
        return {"ok": False, "problems": [str(e)]}
    return {"ok": True, "problems": design.problems(t["tokens"])}


@post("/api/design/theme")
def save_theme(core: "Friday", body: dict) -> dict:
    """{key, theme} saves (new or edited), {delete: key}, {rename: {key, to, label}}. Returns the saved themes."""
    custom = dict(core.settings.get("design.themes", {}) or {})
    try:
        if body.get("delete"):
            custom.pop(str(body["delete"]), None)
            if core.settings.get("ui.theme") == body["delete"]:
                prefs.set_pref(core, "ui.theme", themes.DEFAULT)
        elif body.get("rename"):
            r = body["rename"]
            old, new = str(r.get("key")), re.sub(r"[^a-z0-9_-]", "", str(r.get("to") or "").lower())[:30]
            if old not in custom or not new:
                raise ValueError("pick a saved theme and a new name (letters, digits, - and _)")
            t = custom.pop(old)
            t["label"] = str(r.get("label") or new)[:40]
            custom[new] = t
            if core.settings.get("ui.theme") == old:
                prefs.set_pref(core, "ui.theme", new)
        else:
            key = re.sub(r"[^a-z0-9_-]", "", str(body.get("key") or "").lower())[:30]
            if not key or key in design.FULL or key in themes.LABELS:
                raise ValueError("choose a new name (built-in names are taken)")
            custom[key] = design.clean_theme(body.get("theme") or {})
        clean = prefs.set_pref(core, "design.themes", custom)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "custom": clean}


@get("/api/fonts")
def fonts(core: "Friday", q: dict) -> dict:
    """Font families installed on Windows (machine and per-user), for the typography picker."""
    if not _fonts:
        names = set()
        for root, path in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"),
                           (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows NT\CurrentVersion\Fonts")):
            try:
                with winreg.OpenKey(root, path) as k:
                    for i in range(winreg.QueryInfoKey(k)[1]):
                        name = winreg.EnumValue(k, i)[0]
                        name = re.sub(r"\s*\((TrueType|OpenType|All res|VGA res)\)$", "", name)
                        for part in name.split(" & "):
                            fam = re.sub(r"\s+(Bold|Italic|Light|Semibold|SemiBold|Black|Regular|Medium|Thin|"
                                         r"ExtraLight|Semilight|Condensed|Oblique)\b.*$", "", part).strip()
                            if design.FONT_RX.match(fam):
                                names.add(fam)
            except OSError:
                continue
        _fonts.extend(sorted(names, key=str.lower))
    return {"fonts": _fonts}
