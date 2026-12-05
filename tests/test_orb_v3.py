"""Phase 28: themes with their own particles and glow, orb editor settings, presets, one-shots, seamless loops."""
from __future__ import annotations

import numpy as np
import pytest

from friday import orb_art, orb_behave, prefs, themes
from friday.orb_look import Look, from_prefs, load_preset, save_preset

NEW = ("solar", "magma", "toxic", "nebula", "arctic", "bloodmoon", "holo", "monochrome")


def test_new_themes_meet_aa_and_differ_in_more_than_hue():
    assert themes.DEFAULT == "solar"
    styles = set()
    for name in NEW:
        p = themes.palette(name)
        assert min(themes.checks(p).values()) >= 4.5, name
        styles.add((p["style"]["particles"], p["style"]["glow"]))
    assert len({s[0] for s in styles}) >= 5 and themes.palette("holo")["style"]["holo"]
    c = themes.palette("custom", "#203040", "#ff00aa", "#00ffcc")
    assert min(themes.checks(c).values()) >= 4.5 and len(c["style"]["extra"]) == 2


def test_every_theme_and_state_renders_distinctly():
    frames = {}
    for name in ("solar", "nebula", "magma", "holo"):
        orb_art.set_theme(name)
        frames[name] = np.asarray(orb_art.frame("idle", 64, 0.3), np.int16)
    orb_art.set_theme("solar")
    assert np.abs(frames["solar"] - frames["nebula"]).mean() > 4
    assert np.abs(frames["magma"] - frames["holo"]).mean() > 4


def test_loops_are_seamless():
    orb_art.set_theme("solar")
    a = np.asarray(orb_art._render("idle", 64, 0.0), np.int16)
    b = np.asarray(orb_art._render("idle", 64, 0.999), np.int16)
    c = np.asarray(orb_art._render("idle", 64, 0.5), np.int16)
    assert np.abs(a - b).mean() < np.abs(a - c).mean() / 3


def test_oneshots_boot_grows_and_shutdown_ends_invisible():
    orb_art.set_cache_dir(None)
    boot = orb_art.loop("boot", 48)
    off = orb_art.loop("shutdown", 48)
    assert len(boot) == 30 and len(off) == 16
    alpha = lambda im: np.asarray(im)[..., 3].sum()
    assert alpha(boot[0]) < alpha(boot[-1])
    assert alpha(off[-1]) == 0
    assert len(orb_art.loop("wake", 48)) == 14


def test_editor_settings_change_the_cache_key_but_window_settings_dont():
    k1 = Look().render_key()
    assert Look(opacity=0.5, speed=2, fps=10, on_top=False).render_key() == k1
    assert Look(density=0.5).render_key() != k1
    assert Look(state_colors={"idle": "#ff0000"}).render_key() != k1
    lk = from_prefs({"orb.opacity": 5, "orb.fps": 1, "orb.rings": 2, "orb.state_colors": {"idle": "#00ff00",
                                                                                           "bogus": "#000000"}}.get)
    assert lk.opacity == 1.0 and lk.fps == 5 and lk.rings == 2 and lk.state_colors == {"idle": "#00ff00"}


def test_prefs_validate_editor_values(core):
    prefs.set_pref(core, "orb.glow", 1.5)
    prefs.set_pref(core, "ui.theme", "bloodmoon")
    for key, bad in (("orb.glow", 9), ("orb.fps", 120), ("ui.theme", "not a name!"), ("ui.accent2", "red")):
        with pytest.raises(ValueError):
            prefs.set_pref(core, key, bad)
    prefs.set_pref(core, "orb.state_colors", {"idle": "#123456", "evil": "x"})
    assert core.settings.get("orb.state_colors") == {"idle": "#123456"}


def test_presets_save_and_load(core):
    prefs.set_pref(core, "ui.theme", "toxic")
    prefs.set_pref(core, "orb.density", 1.8)
    save_preset(core, "Night")
    prefs.set_pref(core, "ui.theme", "arctic")
    prefs.set_pref(core, "orb.density", 0.2)
    load_preset(core, "Night")
    assert core.settings.get("ui.theme") == "toxic" and core.settings.get("orb.density") == 1.8
    with pytest.raises(ValueError):
        load_preset(core, "nope")


class FakeOrb(orb_behave.OrbBehaviour):
    def __init__(self):
        self.look, self.hwnd, self.hidden, self.size, self._motion = Look(), 1, False, 48, True
        self.posted = 0

    def _post(self):
        self.posted += 1


def test_speed_fps_cap_and_fullscreen_hide(monkeypatch):
    o = FakeOrb()
    assert o.effective_fps("thinking") == 30 and o.effective_fps("paused") == 0
    o.look = Look(speed=0.5, fps=10)
    assert o.effective_fps("thinking") == 10 and o.effective_fps("idle") == 0     # Phase 48: idle is still
    assert o.effective_fps("approval") == 10                                       # (unless hovered)
    shown = []
    monkeypatch.setattr(orb_behave.user32, "ShowWindow", lambda h, cmd: shown.append(cmd))
    monkeypatch.setattr(orb_behave, "fullscreen_app_running", lambda: True)
    o.check_fullscreen()
    assert o._fs_hidden and shown == [0]
    o.look = Look(hide_fullscreen=False)
    o.check_fullscreen()
    assert not o._fs_hidden and shown == [0, 4]
    o.play_once("boot")
    assert o.oneshot_frame() is not None
    for _ in range(40):
        if o.advance_oneshot():
            break
    assert o.oneshot_frame() is None
