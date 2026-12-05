"""System tray icon: Open, Pause/Resume, Kill, Brain, Logs, Quit."""
from __future__ import annotations

import os
from typing import TYPE_CHECKING, Callable

import pystray
from PIL import Image, ImageDraw

if TYPE_CHECKING:
    from friday.core import Friday


def icon_image(color: str = "#6c8cff") -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((4, 4, 60, 60), fill=color)
    d.ellipse((20, 20, 44, 44), fill="#ffffff")
    return img


def tooltip(core: "Friday") -> str:
    """Tray tooltip (max 127 chars): profile, mode, Claude calls today."""
    from friday import modes, profiles
    try:
        calls = sum(v for k, v in (core.usage.today() or {}).items() if k in ("haiku", "sonnet", "opus", "claude"))
    except Exception:  # noqa: BLE001
        calls = 0
    return f"Friday · {profiles.label(core)} · {modes.mode_label(core)} · Claude calls today: {calls}"[:127]


class Tray:
    def __init__(self, core: "Friday", on_open: Callable[[], None], on_quit: Callable[[], None]):
        self.core = core
        self.on_open = on_open
        self.on_quit = on_quit
        menu = pystray.Menu(
            pystray.MenuItem("Open", lambda: self.on_open(), default=True),
            pystray.MenuItem(lambda _: "Resume" if core.paused else "Pause", self._toggle_pause),
            pystray.MenuItem("Kill (stop everything)", lambda: core.say(core.kill())),
            pystray.MenuItem("Mode", pystray.Menu(*[
                pystray.MenuItem(label, (lambda key: lambda: self._brain(key))(key),
                                 checked=(lambda key: lambda _: core.mode == key)(key), radio=True)
                for key, label in (("claude", "Online: Claude"), ("gemini", "Online: Gemini"),
                                   ("local", "Local"), ("offline", "Offline"))])),
            pystray.MenuItem("Power profile", pystray.Menu(*[                       # Phase 48
                pystray.MenuItem(label, (lambda key: lambda: self._profile(key))(key),
                                 checked=(lambda key: lambda _: self._chosen() == key)(key), radio=True)
                for key, label in (("auto", "Auto (Eco on battery)"), ("eco", "Eco"), ("balanced", "Balanced"),
                                   ("performance", "Performance"))])),
            pystray.MenuItem("Logs", lambda: os.startfile(core.paths.logs)),
            pystray.MenuItem(lambda _: "Show orb" if getattr(core.services.get("orb"), "hidden", False)
                             else "Hide orb", self._toggle_orb),
            pystray.MenuItem("Unlock phone remote", self._unlock_phone,
                             visible=lambda _: bool(core.state.get("telegram_locked"))),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit Friday", lambda: self.on_quit()),
        )
        self.icon = pystray.Icon("Friday", icon_image(), "Friday", menu)
        core.on("notify", self._notify)
        core.on("state", self._refresh)

    def _toggle_pause(self) -> None:
        self.core.say(self.core.control("resume" if self.core.paused else "pause"))

    def _brain(self, name: str) -> None:
        msg = self.core.switch_brain(name)
        self.core.say(msg)
        self._notify("Friday", msg)

    def _chosen(self) -> str:
        from friday import profiles
        return profiles.chosen(self.core)

    def _profile(self, name: str) -> None:
        from friday import profiles
        msg = profiles.switch(self.core, name)
        self._notify("Friday", msg)

    def _toggle_orb(self) -> None:
        orb = self.core.services.get("orb")
        if orb is not None:
            orb.set_hidden(not orb.hidden)

    def _unlock_phone(self) -> None:
        from friday.telegram.pin import PinGuard
        PinGuard(self.core).unlock()
        self.core.say("Phone remote unlocked.")
        self._notify("Friday", "Phone remote unlocked.")

    def _notify(self, title: str, text: str) -> None:
        try:
            self.icon.notify(text[:250], title[:60])
        except Exception:  # noqa: BLE001 — notifications are best-effort
            pass

    def _refresh(self, **_) -> None:
        color = "#9aa0a6" if self.core.paused else "#f5a623" if self.core.current else "#6c8cff"
        try:
            self.icon.title = tooltip(self.core)
            self.icon.icon = icon_image(color)
            self.icon.update_menu()
        except Exception:  # noqa: BLE001
            pass

    def run_detached(self) -> None:
        self.icon.run_detached()

    def stop(self) -> None:
        self.icon.stop()
