"""Brain modes (Phase 15). Only the user switches mode: orb/panel, tray, voice/text, Telegram /mode.

    claude   "Online: Claude"  claude -p on the Pro login (default)
    gemini   "Online: Gemini"  Gemini free tier; privacy rules in policy `gemini:`
    local    "Local"           Ollama on this laptop; full data access like Claude; web tools allowed
    offline  "Offline"         Ollama on this laptop; every network tool and the Telegram remote are blocked

In local and offline modes nothing leaves the laptop through the brain: the Ollama host must be 127.0.0.1.
Same tools, tiers and audit log in every mode.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday

MODES = {"claude": ("Online: Claude", "claude"), "gemini": ("Online: Gemini", "gemini"),
         "local": ("Local", "local"), "offline": ("Offline", "local")}
BADGE = {"claude": "", "gemini": "G", "local": "L", "offline": "O"}
ALIASES = {"claude": "claude", "online": "claude", "online claude": "claude", "gemini": "gemini",
           "online gemini": "gemini", "local": "local", "ollama": "local", "offline": "offline",
           "local strong": "local", "local light": "local", "strong": "local"}
# Local models: light is the default; strong is bigger and smarter but needs a bigger RAM budget.
LOCAL_MODELS = {"light": "lfm3:1.7b", "strong": "qwen3:8b"}


def local_models(core: "Friday") -> dict:
    return {**LOCAL_MODELS, **(core.settings.get("local.models") or {})}


def local_kind(core: "Friday") -> str:
    model = str(core.settings.get("local.model", LOCAL_MODELS["light"]))
    return next((k for k, m in local_models(core).items() if m == model), "custom")


def mode_label(core: "Friday") -> str:
    m = current(core)
    if m == "local" and local_kind(core) == "strong":
        return "Local: strong"
    return label(m)


def current(core: "Friday") -> str:
    m = core.state.get("mode") or core.state.get("brain") or core.settings.get("brain.default", "claude")
    return m if m in MODES else "claude"


def label(mode: str) -> str:
    return MODES.get(mode, MODES["claude"])[0]


def brain_for(core: "Friday", mode: str | None = None) -> str:
    b = MODES[mode or current(core)][1]
    return b if b in core.brains else "claude"


def offline(core: "Friday") -> bool:
    return current(core) == "offline"


def switch(core: "Friday", name: str) -> str:
    """Only ever called from a user command (tray, panel, phone, or the user's own words)."""
    words = " ".join(name.lower().replace(":", " ").split())
    key = ALIASES.get(words)
    if not key:
        return f"I don't know a mode called '{name}'. Modes: Claude, Gemini, Local (light or strong), Offline."
    note = ""
    kind = "strong" if "strong" in words else "light" if "light" in words else ""
    if kind:   # "local strong" / "local light" also picks the local model
        from friday import prefs
        prefs.set_pref(core, "local.model", local_models(core)[kind])
    if key == "gemini" and not core.brains["gemini"].ready():
        return "The Gemini brain needs an API key in the vault first (ask me: 'get me a Gemini API key')."
    if key in ("local", "offline"):
        ok, why = core.brains["local"].status()
        if not ok and key == "local":
            return f"Local mode isn't ready: {why}"
        if not ok:
            note = f" Only quick local commands will work until the local model is ready ({why})."
    core.state.set("mode", key)
    core.state.set("brain", MODES[key][1])
    core.audit.log("switch_mode", {"to": key}, "-", "user", f"mode is now {label(key)}", origin="user")
    core.emit("state")
    if key == "offline":
        note = " Nothing in Friday will use the internet until you switch back." + note
    return f"Switched to {mode_label(core) if key == "local" else label(key)}.{note}"
