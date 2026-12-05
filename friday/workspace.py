"""Phase 51: what a double clap opens (Settings > Wake word & clap). Off by default; the example workspace is
VS Code, Amizone in Chrome and the Friday panel. A short greeting first (Kokoro, or the Windows voice in Eco), then
each app and site through the gate as the user's own request (open_app / open_url are auto tier), the music link
last. Paused in Focus, Do Not Disturb and Sleep; a 10-second cooldown lives in the clap detector.
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday

EXAMPLE = {"apps": ["Visual Studio Code"], "sites": ["https://s.amizone.net/Home"], "music": "", "panel": True}
QUIET = ("dnd", "focus", "sleep")
GREETING = "Hey! Setting up your workspace."


def workspace(core: "Friday") -> dict:
    return dict(core.settings.get("clap.workspace") or EXAMPLE)


def paused(core: "Friday") -> str:
    from friday import quiet
    q = quiet.current(core)
    if q and q.get("mode") in QUIET:
        return f"{q['mode']} mode is on"
    return "Friday is paused" if core.paused else ""


def open_workspace(core: "Friday", speak: bool = True, open_panel=None) -> list[str]:
    """Opens everything in the workspace; returns what was done (for the audit log and the test)."""
    why = paused(core)
    if why:
        core.audit.log("clap_workspace", {}, "-", "skipped", why, origin="user")
        return []
    ws, done = workspace(core), []
    voice = core.services.get("voice")
    if speak and voice is not None and hasattr(voice, "say"):
        voice.say(GREETING)
    for app in ws.get("apps") or []:
        r = core.gate.call("open_app", {"name": app}, origin="user")
        done.append(f"app {app}: {'ok' if r['ok'] else 'failed'}")
    for url in (ws.get("sites") or []) + ([ws["music"]] if ws.get("music") else []):
        r = core.gate.call("open_url", {"url": url}, origin="user")
        done.append(f"url {url}: {'ok' if r['ok'] else 'failed'}")
        time.sleep(0.2)
    if ws.get("panel", True) and open_panel is not None:
        open_panel()
        done.append("panel")
    core.audit.log("clap_workspace", {"opened": len(done)}, "-", "auto", "; ".join(done)[:300], origin="user")
    return done
