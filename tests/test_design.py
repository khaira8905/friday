"""Phase 33: full light/dark themes, Auto, the orb following the panel, design settings, saved themes, editor UI."""
from __future__ import annotations

import pytest

from tests.conftest import open_panel
from friday import design, orb_control, prefs, themes
from friday.webapi.design import check, fonts, read_design, save_theme

LIGHT = ("cream", "paper", "sakura", "sage", "sand", "linen")
DARK = ("neon", "midnight", "graphite", "obsidian", "forest", "plum", "mocha", "nord")


def test_every_full_theme_sets_every_token_and_passes_aa():
    assert set(LIGHT + DARK) == set(design.FULL)
    for name, t in design.FULL.items():
        assert set(t["tokens"]) == set(design.TOKENS) and t["mode"] == ("light" if name in LIGHT else "dark")
        assert design.problems(t["tokens"]) == [], name
        p = themes.palette(name)
        assert p["mode"] == t["mode"] and p["surface"] == t["tokens"]["surface"] and len(p["core"]) == 3
        assert themes.contrast(p["on_accent"], p["accent"]) >= 4.5


def test_contrast_warnings_and_validation():
    bad = dict(design.FULL["paper"]["tokens"], text="#eeeeee", text2="#f0f0f0")     # Phase 47 token names
    msgs = design.problems(bad)
    assert any("text on bg" in m for m in msgs) and any("text2" in m for m in msgs)
    with pytest.raises(ValueError):
        design.clean_theme({"tokens": {"bg": "red"}})
    t = design.clean_theme({"label": "x" * 99, "mode": "light", "tokens": design.FULL["sage"]["tokens"]})
    assert len(t["label"]) == 40 and len(t["orb"]["core"]) == 3


def test_auto_follows_windows_light_or_dark(core, monkeypatch):
    prefs.set_pref(core, "ui.theme", "auto")
    prefs.set_pref(core, "ui.auto_light", "sakura")
    prefs.set_pref(core, "ui.auto_dark", "plum")
    monkeypatch.setattr(design, "windows_light_mode", lambda: True)
    assert design.palette_for(core.settings.get)["name"] == "sakura"
    monkeypatch.setattr(design, "windows_light_mode", lambda: False)
    assert design.palette_for(core.settings.get)["name"] == "plum"


def test_orb_follows_the_panel_unless_it_has_its_own_theme(core):
    prefs.set_pref(core, "ui.theme", "cream")
    assert orb_control.look(core)[0] == "cream"
    from friday import orb_art
    orb_art.set_theme("cream")
    assert orb_art._pal()["core"] == design.FULL["cream"]["orb"]["core"]
    prefs.set_pref(core, "orb.theme", "magma")
    assert orb_control.look(core)[0] == "magma"


def test_saved_themes_save_duplicate_rename_delete(core):
    theme = {"label": "Night owl", "mode": "dark", "tokens": design.FULL["midnight"]["tokens"]}
    assert not save_theme(core, {"key": "paper", "theme": theme})["ok"]        # built-in names are taken
    assert save_theme(core, {"key": "Night Owl!", "theme": theme})["custom"]["nightowl"]["label"] == "Night owl"
    prefs.set_pref(core, "ui.theme", "nightowl")
    assert design.palette_for(core.settings.get)["accent"] == design.FULL["midnight"]["tokens"]["accent"]
    assert save_theme(core, {"key": "owl2", "theme": core.settings.get("design.themes")["nightowl"]})["ok"]
    r = save_theme(core, {"rename": {"key": "nightowl", "to": "owl", "label": "Owl"}})
    assert "owl" in r["custom"] and "nightowl" not in r["custom"] and core.settings.get("ui.theme") == "owl"
    assert "owl" not in save_theme(core, {"delete": "owl"})["custom"] and core.settings.get("ui.theme") == themes.DEFAULT
    assert check(core, {"tokens": dict(design.FULL["paper"]["tokens"], text="#ffffff")})["problems"]
    d = read_design(core, {})
    assert len(d["builtin"]) == 14 and "owl2" in d["custom"] and d["tokens_list"] == list(design.TOKENS)


def test_design_settings_clamp_and_choices(core):
    # Phase 47: DESIGN.md allows only font, size step (13-16), density (compact/comfortable) and motion; the older
    # keys (radius, glass, background) are dropped, not errors, so saved settings from before still load.
    prefs.set_pref(core, "design.settings", {"radius": 99, "base_size": 5, "density": "compact", "glass": 0,
                                             "font_text": "Georgia", "reduce_motion": 1})
    s = design.settings(core.settings.get)
    assert s["base_size"] == 13.0 and s["density"] == "compact" and s["font_text"] == "Georgia"
    assert s["reduce_motion"] is True and "radius" not in s and "glass" not in s
    for bad in ({"density": "roomy"}, {"font_text": "<script>"}):
        with pytest.raises(ValueError):
            prefs.set_pref(core, "design.settings", bad)
    assert "Segoe UI" in fonts(core, {})["fonts"]


def test_light_theme_and_design_tab_render(core):
    from playwright.sync_api import sync_playwright
    from friday import server
    prefs.set_pref(core, "ui.theme", "cream")
    prefs.set_pref(core, "design.settings", {"density": "compact"})
    httpd = server.start(core)
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(channel="chrome", headless=True)
            pg = b.new_page(viewport={"width": 1100, "height": 900})
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            open_panel(pg, core)
            pg.wait_for_selector("#tabs button")
            pg.wait_for_timeout(1500)
            css = pg.evaluate("[getComputedStyle(document.documentElement).getPropertyValue('--bg').trim(),"
                              " document.documentElement.dataset.mode, document.documentElement.dataset.density]")
            assert css == [design.FULL["cream"]["tokens"]["bg"], "light", "compact"]
            pg.evaluate("show('design')")                                 # Phase 47: a section inside Settings
            pg.wait_for_selector(".token-grid")
            assert pg.locator(".token").count() == len(design.TOKENS)
            pg.wait_for_timeout(600)
            assert "WCAG AA" in pg.locator("#design-warn").inner_text()
            assert not errors, errors
            b.close()
    finally:
        httpd.shutdown()
