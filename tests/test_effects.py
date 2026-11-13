"""Phase 34: the orb reacts to the cursor; panel spotlight, magnetic buttons, ripple, tab glider, reduce-motion."""
from __future__ import annotations

import numpy as np

from tests.conftest import open_panel
from friday import orb_art, orb_behave
from friday.orb_look import Look, from_prefs


class FakeOrb(orb_behave.OrbBehaviour):
    def __init__(self):
        self.look, self.hwnd, self.hidden, self.size, self._motion = Look(), 1, False, 68, True
        self._attn, self._lean = 0.0, (0.0, 0.0)

    def rect(self):
        return (1000, 800, 1068, 868)

    def _post(self):
        pass


def _cursor(monkeypatch, x, y):
    def fake(ptr):
        ptr._obj.x, ptr._obj.y = x, y
        return 1
    monkeypatch.setattr(orb_behave.user32, "GetCursorPos", fake)


def test_orb_leans_brightens_and_settles(monkeypatch):
    o = FakeOrb()
    _cursor(monkeypatch, 1150, 834)                     # to the right, close by
    for _ in range(20):
        o.cursor_tick()
    assert o._attn > 0.3 and o._lean[0] > 0.5 and abs(o._lean[1]) < 0.1
    assert o.effective_fps("idle") == 30                # smooth while the pointer is near
    orb_art.set_theme("solar")
    base = orb_art.frame("idle", 68, 0.3)
    out = np.asarray(o.cursor_overlay(base), np.int16)
    a = np.asarray(base, np.int16)
    right, left = out[:, 40:, :3].mean() - a[:, 40:, :3].mean(), out[:, :28, :3].mean() - a[:, :28, :3].mean()
    assert right > left and right > 0                   # brighter on the cursor's side
    _cursor(monkeypatch, 3000, 100)                     # far away: eases back to rest
    for _ in range(60):
        o.cursor_tick()
    assert o._attn == 0.0 and o.effective_fps("idle") == 12
    assert o.cursor_overlay(base) is base


def test_cursor_reaction_can_be_turned_off(monkeypatch):
    o = FakeOrb()
    o.look = Look(cursor_react=False)
    _cursor(monkeypatch, 1034, 834)
    o.cursor_tick()
    assert o._attn == 0.0
    assert from_prefs({"design.settings": {"effects": False}}.get).cursor_react is False
    assert from_prefs({}.get).cursor_react is True


def test_panel_effects_and_reduce_motion(core):
    from playwright.sync_api import sync_playwright
    from friday import prefs, server
    httpd = server.start(core)
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(channel="chrome", headless=True)
            pg = b.new_page(viewport={"width": 1100, "height": 800})
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            open_panel(pg, core)
            pg.wait_for_selector("#tabs button")
            pg.locator("#tabs button", has_text="Focus").click()
            pg.wait_for_selector("#focus-body .card")
            card = pg.locator("#focus-body .card").first
            box = card.bounding_box()
            pg.mouse.move(box["x"] + box["width"] * 0.8, box["y"] + 20)
            pg.wait_for_timeout(200)
            assert "lit" in card.get_attribute("class") and card.evaluate("e => e.style.getPropertyValue('--mx')")
            btn = pg.locator("#focus-body button.primary").first
            bb = btn.bounding_box()
            pg.mouse.move(bb["x"] + bb["width"] - 14, bb["y"] + bb["height"] / 2 - 3)   # inside the pill, off-centre
            pg.wait_for_timeout(150)
            assert "translate" in (btn.evaluate("e => e.style.transform") or "")    # magnetic lean
            btn.evaluate("e => e.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true, clientX: 5, clientY: 5}))")
            assert btn.locator(".ripple").count() == 1
            assert pg.locator(".tab-glider").count() == 1
            assert "translateY" in pg.locator(".tab-glider").evaluate("e => e.style.transform")
            # reduce-motion from the design editor: no spotlight
            prefs.set_pref(core, "design.settings", {"reduce_motion": True})
            pg.wait_for_timeout(1500)
            card.evaluate("e => e.classList.remove('lit')")
            pg.mouse.move(box["x"] + 10, box["y"] + 10)
            pg.wait_for_timeout(200)
            assert "lit" not in card.get_attribute("class")
            assert not errors, errors
            b.close()
    finally:
        httpd.shutdown()
