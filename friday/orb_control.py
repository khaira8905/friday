"""Connects the orb to Friday: which state it shows, its right-click menu, dropped files, double-click talk,
remembered position. Kept out of daemon.py so it can be tested without a window.
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING, Callable

from friday.modes import BADGE

if TYPE_CHECKING:
    from friday.core import Friday

MODE_ITEMS = (("claude", "Online: Claude"), ("gemini", "Online: Gemini"), ("local", "Local"), ("offline", "Offline"))


def orb_state(core: "Friday") -> tuple[str, int, str]:
    """(state, pending count, mode badge), in priority order."""
    pending = len(core.broker.list())
    voice = core.services.get("voice")
    browser = core.services.get("browser")
    if core.paused:
        state = "paused"
    elif pending or core.handoff_info:
        state = "approval"
    elif voice is not None and getattr(voice, "recording", False):
        state = "listening"
    elif voice is not None and getattr(voice, "speaking", False):
        state = "speaking"
    elif core.current is not None:
        busy_browser = browser is not None and getattr(browser, "active", False) and \
            time.time() - getattr(browser, "last_used", 0) < 15
        state = "browser" if busy_browser else "thinking"
    else:
        state = "idle"
    return state, pending, BADGE.get(core.mode, "")


def look(core: "Friday") -> tuple:
    """(theme, custom accent, logical size, orb-editor Look, accent 2, accent 3) from the user's Settings."""
    from friday import themes
    from friday.orb import SIZES
    from friday.orb_look import look as editor
    from friday import design, orb_art
    custom = core.settings.get("design.themes", {}) or {}
    orb_art.CUSTOM.clear()
    orb_art.CUSTOM.update(custom)                          # the user's saved themes (design editor)
    theme = design.orb_theme_name(core.settings.get)       # follows the panel unless the orb has its own theme
    theme = theme if (theme in themes.LABELS or theme in design.FULL or theme in custom) else themes.DEFAULT
    size = SIZES.get(str(core.settings.get("orb.size", "medium")), SIZES["medium"])
    acc = [str(core.settings.get(k, "") or "") for k in ("ui.accent", "ui.accent2", "ui.accent3")]
    return theme, acc[0], size, editor(core), acc[1], acc[2]


def menu(core: "Friday") -> list:
    return [("Open Friday", "open"), ("Push to talk", "talk"), ("Ask about the screen", "screen"), "-",
            ("Resume" if core.paused else "Pause", "pause"),
            ("Mode", [(label, f"mode:{key}", core.mode == key) for key, label in MODE_ITEMS]),
            ("Mini mode", "mini"),
            ("Quiet", [("Do not disturb (1 h)", "quiet:dnd 60", False), ("Focus (50 min)", "quiet:focus 50", False),
                       ("Study, Pomodoro (100 min)", "quiet:study 100", False), ("Sleep", "quiet:sleep", False),
                       ("Turn off", "quiet:stop quiet", False)]),
            "-", ("Hide the orb", "hide"), ("Kill (stop everything)", "kill"),
            ("Quit Friday", "quit")]


def run_menu(core: "Friday", action: str, *, open_panel: Callable[..., None], hide_orb: Callable[[], None],
             quit_all: Callable[[], None]) -> None:
    if action == "open":
        open_panel()
    elif action == "mini":
        open_panel(mini=True)
    elif action == "talk" and core.services.get("voice"):
        core.services["voice"].toggle()
    elif action == "screen" and core.services.get("screen"):
        core.services["screen"].pick()
    elif action == "pause":
        core.say(core.control("resume" if core.paused else "pause"))
    elif action.startswith("tab:"):                       # Phase 30 ring: open the panel on a tab
        from friday import prefs
        prefs.set_pref(core, "ui.tab", action[4:])
        open_panel()
    elif action.startswith("quiet:"):
        core.say(core.control("quiet", action[6:]))
    elif action.startswith("mode:"):
        core.say(core.switch_mode(action[5:]))
    elif action == "hide":
        hide_orb()
        core.notify("Friday", "The orb is hidden. Tray icon → Show orb brings it back.")
    elif action == "kill":
        core.say(core.kill())
    elif action == "quit":
        quit_all()


def hover_text(core: "Friday") -> list[str]:
    """The orb's hover readout (Phase 30): local data only, no network."""
    from friday import modes, quiet
    lines = [f"Friday · {modes.mode_label(core)}" + (" · paused" if core.paused else "")]
    if core.current is not None:
        lines.append("Working: " + core.current.text[:40])
    q = quiet.current(core)
    if q:
        import time
        lines.append(f"{quiet.MODES[q['mode']]}: {max(0, int((q['until'] - time.time()) / 60))} min left")
    n = len(core.broker.list())
    if n:
        lines.append(f"{n} approval{'s' if n > 1 else ''} waiting")
    unread = core.state.get("mail_unread")
    if isinstance(unread, dict) and sum(unread.values()):
        lines.append("Unread mail: " + ", ".join(f"{k} {v}" for k, v in unread.items() if v))
    if "amizone" in core.services or core.services["vault"].has("amizone_username"):
        from friday.amizone.alerts import parse_due
        from friday.amizone.bunk import level, pct
        from friday.amizone.sync import get
        st = get(core).store
        now = __import__("time").time()
        due = sorted((t, a) for t, a in ((parse_due(a["due"]), a) for a in st.assignments()) if t and t > now)
        if due:
            hrs = (due[0][0] - now) / 3600
            lines.append(f"Next due: {due[0][1]['code']} in {hrs:.0f} h" if hrs < 48 else
                         f"Next due: {due[0][1]['code']} in {hrs / 24:.0f} days")
        low = [c["code"] for c in st.courses() if level(pct(c["attended"], c["total"])) != "ok"]
        if low:
            lines.append("Attendance low: " + ", ".join(low[:4]))
    return lines


def drop_files(core: "Friday", paths: list[str]) -> list[str]:
    """Files dropped on the orb: those in the read zones are attached to the next message; others refused."""
    from friday.policy import PolicyDenied
    ok, refused = [], []
    for p in paths[:5]:
        try:
            core.policy.check_read(p)
            ok.append(p)
        except PolicyDenied as e:
            refused.append(f"{p} ({e})")
    if ok:
        core.pending_files = list(dict.fromkeys(core.pending_files + ok))
        names = ", ".join(p.rsplit("\\", 1)[-1] for p in ok)
        core.say(f"Got {names}. Ask me about it (reading it may need your approval).")
    if refused:
        core.say("I can't use these (outside my read zones or protected): " + "; ".join(refused))
    core.audit.log("orb_drop", {"files": ok, "refused": len(refused)}, "-", "user", "", origin="user")
    return ok
