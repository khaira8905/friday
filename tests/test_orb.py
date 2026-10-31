"""Phase 19 orb: distinct states, mode badge, snapping, state priority, menu actions, file drop, motion rules."""
from __future__ import annotations

import numpy as np
import pytest

from friday import orb, orb_art, orb_control
from friday.core import Task

STATES = ["idle", "listening", "thinking", "speaking", "approval", "browser", "error", "paused"]


def test_every_state_looks_different():
    frames = {s: np.asarray(orb_art.frame(s, 96, 0.3, level=0.8, kick=0.6), dtype=np.int16) for s in STATES}
    for i, a in enumerate(STATES):
        for b in STATES[i + 1:]:
            assert np.abs(frames[a] - frames[b]).mean() > 2.0, (a, b)


def test_loops_animate_and_paused_is_still():
    idle = orb_art.loop("idle", 64)
    assert len(idle) > 10 and np.abs(np.asarray(idle[0], np.int16) - np.asarray(idle[len(idle) // 4], np.int16)).mean() > 0.5
    assert len(orb_art.loop("paused", 64)) == 1 and orb_art.FPS["paused"] == 0
    assert all(f <= 30 for f in orb_art.FPS.values())


def test_round_transparent_with_badges():
    img = orb_art.frame("approval", 96, 0.0, badge="L", pending=3)
    assert img.getpixel((0, 0))[3] == 0                                    # transparent corner
    plain = orb_art.frame("approval", 96, 0.0)
    assert np.abs(np.asarray(img, np.int16) - np.asarray(plain, np.int16)).sum() > 0   # badges drawn
    assert orb.draw_orb(80, "attention", 2, "G").size == (80, 80)


@pytest.mark.parametrize("rect,expect", [
    ((20, 500, 84, 564), (12, 500)),              # near the left edge -> snapped
    ((1850, 1000, 1914, 1064), (1844, 1004)),     # near bottom-right -> both snapped
    ((900, 500, 964, 564), (900, 500)),           # mid-screen -> stays
    ((-300, -50, -236, 14), (12, 12)),            # off screen -> pulled back on
])
def test_snap(rect, expect):
    assert orb.snap(rect, (0, 0, 1920, 1080)) == expect


def test_state_priority(core):
    assert orb_control.orb_state(core) == ("idle", 0, "")
    core.current = Task(text="x")
    assert orb_control.orb_state(core)[0] == "thinking"

    class B:
        active, last_used = True, __import__("time").time()
    core.services["browser"] = B()
    assert orb_control.orb_state(core)[0] == "browser"

    class V:
        recording, speaking = True, False
    core.services["voice"] = V()
    assert orb_control.orb_state(core)[0] == "listening"
    core.paused = True
    assert orb_control.orb_state(core)[0] == "paused"
    core.paused = False
    core.state.set("mode", "offline")
    assert orb_control.orb_state(core)[2] == "O"


def test_menu_has_quick_actions_and_modes(core):
    m = orb_control.menu(core)
    actions = [i[1] for i in m if i != "-" and not isinstance(i[1], list)]
    assert {"open", "talk", "screen", "pause", "mini", "hide", "kill", "quit"} <= set(actions)
    modes = next(i for i in m if i != "-" and isinstance(i[1], list))[1]
    assert [a for _, a, _ in modes] == ["mode:claude", "mode:gemini", "mode:local", "mode:offline"]
    assert next(c for _, a, c in modes if a == "mode:claude") is True


def test_menu_actions_run(core):
    calls = []
    kw = dict(open_panel=lambda mini=False: calls.append(("open", mini)), hide_orb=lambda: calls.append("hide"),
              quit_all=lambda: calls.append("quit"))
    orb_control.run_menu(core, "pause", **kw)
    assert core.paused
    orb_control.run_menu(core, "mode:offline", **kw)
    assert core.mode == "offline"
    for a in ("open", "mini", "hide", "quit"):
        orb_control.run_menu(core, a, **kw)
    assert calls == [("open", False), ("open", True), "hide", "quit"]


def test_dropped_files_attach_to_next_message_and_deny_zones_refused(core, sandbox):
    good = sandbox.folders["Documents"] / "notes.pdf"
    good.write_bytes(b"%PDF")
    ok = orb_control.drop_files(core, [str(good), str(sandbox.root / "config" / "policy.yaml"), "C:\\Windows\\win.ini"])
    assert ok == [str(good)] and any("can't use these" in m["text"] for m in core.messages)
    task = core.submit("what's in this?", "desktop")
    assert task.flags["files"] == [str(good)] and core.pending_files == []
    from friday.brain.base import build_prompt
    assert "notes.pdf" in build_prompt(core, task, "claude")


def test_motion_rules(monkeypatch):
    import ctypes
    assert isinstance(orb.motion_allowed(), bool)
    o = orb.Orb(on_click=lambda: None)
    o._motion, o._motion_checked = False, 1e18           # reduce motion / battery saver
    o.hwnd = 0
    monkeypatch.setattr(orb.user32, "KillTimer", lambda *a: 1)
    monkeypatch.setattr(orb.user32, "SetTimer", lambda *a: pytest.fail("no animation timer allowed"))
    monkeypatch.setattr(o, "_render", lambda: None)
    o.state = "thinking"
    o._apply()
    assert o._fps == 0
    o._motion = True
    o.hidden = True
    o._apply()
    assert o._fps == 0 and ctypes                     # hidden: no timer either


# ---- Phase 22: cached loops, themes, sizes, cheap voice modulation ------------------------------------
def test_loops_cached_to_disk_and_reused(tmp_path, monkeypatch):
    orb_art.set_cache_dir(tmp_path)
    orb_art._base_loop.cache_clear()
    frames = orb_art.loop("error", 40)
    files = list(tmp_path.glob("*.png"))
    assert len(files) == 1 and files[0].stat().st_size > 0 and len(frames) == orb_art.LOOP["error"]
    orb_art._base_loop.cache_clear()
    monkeypatch.setattr(orb_art, "_render", lambda *a, **k: pytest.fail("should load from the disk cache"))
    assert len(orb_art.loop("error", 40)) == orb_art.LOOP["error"]
    orb_art.set_cache_dir(None)


def test_themes_recolour_the_core():
    orb_art.set_theme("arc")
    a = np.asarray(orb_art.frame("idle", 64, 0.2), np.int16)
    orb_art.set_theme("crimson")
    b = np.asarray(orb_art.frame("idle", 64, 0.2), np.int16)
    orb_art.set_theme("arc")
    assert np.abs(a - b).mean() > 3


def test_orb_size_and_theme_prefs(core):
    from friday import prefs
    prefs.set_pref(core, "orb.size", "large")
    prefs.set_pref(core, "ui.theme", "emerald")
    theme, accent, size, look, a2, a3 = orb_control.look(core)
    assert (theme, accent, size, a2, a3) == ("emerald", "", orb.SIZES["large"], "", "")
    assert look.opacity == 1.0 and look.rings == 3
    with pytest.raises(ValueError):
        prefs.set_pref(core, "orb.size", "huge")


def test_voice_modulation_is_cheap_and_visible():
    import time as _t
    base = orb_art.loop("listening", 80)[0]
    t0 = _t.perf_counter()
    out = orb._modulate(base, 0.9)
    assert (_t.perf_counter() - t0) < 0.05 and out.size == base.size
    assert np.asarray(out, np.int16).sum() > np.asarray(base, np.int16).sum()
