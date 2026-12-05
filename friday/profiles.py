"""Phase 48: power profiles. Eco, Balanced and Performance, switched only by the user (tray, panel, voice: "eco mode").

"auto" (the default) means Eco on battery and Balanced when plugged in. The heat guard (friday/heat.py) can force Eco
for a while; that override ends by itself once the laptop has cooled down, or when the user picks a profile.

Each profile sets:
  local       may a local model load for routing/background work (an explicit Local/Offline mode always may)
  threads     Ollama's options.num_thread on every request (2 / 4 / 8)
  orb_fps     the orb's frame-rate cap (15 on battery whatever the profile)
  voice       "sapi" (Windows voice, no model in RAM) or the user's own choice (Kokoro by default)
  whisper     speech-to-text size: tiny in Eco, the user's choice otherwise
  jobs        background jobs allowed to run: heartbeat, screen memory, wake word, clap launcher
  efficiency  Windows Efficiency mode (EcoQoS) + below-normal priority for Friday's background processes and Ollama
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday

JOBS = ("heartbeat", "screenmem", "wake", "clap")
PROFILES = {
    "eco": {"label": "Eco", "local": False, "threads": 2, "orb_fps": 15, "voice": "sapi", "whisper": "tiny",
            "jobs": (), "efficiency": True, "local_idle_s": 60},
    "balanced": {"label": "Balanced", "local": True, "threads": 4, "orb_fps": 30, "voice": "", "whisper": "",
                 "jobs": JOBS, "efficiency": True, "local_idle_s": 60},
    "performance": {"label": "Performance", "local": True, "threads": 8, "orb_fps": 30, "voice": "", "whisper": "",
                    "jobs": JOBS, "efficiency": False, "local_idle_s": 120},
}
ALIASES = {"eco": "eco", "battery saver": "eco", "saver": "eco", "balanced": "balanced", "normal": "balanced",
           "performance": "performance", "perf": "performance", "fast": "performance", "auto": "auto",
           "automatic": "auto"}
BATTERY_FPS = 15


def on_battery() -> bool:
    try:
        import psutil
        b = psutil.sensors_battery()
        return bool(b) and not b.power_plugged
    except Exception:  # noqa: BLE001 — no battery info: treat as plugged in
        return False


def chosen(core: "Friday") -> str:
    v = str(core.settings.get("power.profile", "auto") or "auto")
    return v if v in PROFILES or v == "auto" else "auto"


def current(core: "Friday") -> str:
    """The profile in force now: the heat guard's Eco, else the user's choice, else auto by power source."""
    if (core.state.get("heat_until") or 0) > time.time():
        return "eco"
    c = chosen(core)
    if c != "auto":
        return c
    return "eco" if on_battery() else "balanced"


def get(core: "Friday", key: str):
    return PROFILES[current(core)][key]


def label(core: "Friday") -> str:
    name = PROFILES[current(core)]["label"]
    if (core.state.get("heat_until") or 0) > time.time():
        return f"{name} (cooling down)"
    return f"{name} (auto)" if chosen(core) == "auto" else name


def allows(core: "Friday", job: str) -> bool:
    return job in get(core, "jobs")


def threads(core: "Friday") -> int:
    return int(get(core, "threads"))


def orb_fps(core: "Friday") -> int:
    fps = int(get(core, "orb_fps"))
    return min(fps, BATTERY_FPS) if on_battery() else fps


def voice_engine(core: "Friday") -> str:
    """'sapi' in Eco (no voice model in RAM), else the user's own choice."""
    return get(core, "voice") or str(core.settings.get("voice.engine", "kokoro") or "kokoro")


def whisper_size(core: "Friday") -> str:
    return get(core, "whisper") or str(core.settings.get("voice.whisper_model", "base") or "base")


def local_allowed(core: "Friday") -> bool:
    """May a local model load? Always when the user picked Local or Offline themselves; otherwise only if the profile
    allows it and the laptop isn't on battery (Phase 49: never load one on battery unless explicitly chosen)."""
    from friday import modes
    if modes.current(core) in ("local", "offline"):
        return True
    return bool(get(core, "local")) and not on_battery()


def parse(name: str) -> str:
    words = " ".join(str(name).lower().replace("mode", " ").replace("profile", " ").split())
    return ALIASES.get(words, "")


def switch(core: "Friday", name: str) -> str:
    """Only from the user (tray, panel, their own words). Clears a heat override: the user's choice wins."""
    key = parse(name)
    if not key:
        return "I don't know that profile. Profiles: Eco, Balanced, Performance, or Auto (Eco on battery)."
    from friday import prefs
    prefs.set_pref(core, "power.profile", key)
    core.state.set("heat_until", 0)
    core.audit.log("power_profile", {"to": key}, "-", "user", label(core), origin="user")
    core.emit("profile", name=current(core))
    now = current(core)
    if key == "auto":
        return f"Power profile: auto (now {PROFILES[now]['label']}: Eco on battery, Balanced when plugged in)."
    extra = {"eco": " Local models stay off unless you pick a local mode, the Windows voice is used, background "
                    "jobs pause and the orb runs at 15 fps.",
             "balanced": "", "performance": " Ollama may use 8 threads and Friday runs at normal priority."}[now]
    return f"Power profile: {label(core)}.{extra}"


class Watcher:
    """On the 30 s tick: notice a power-source change or the end of a heat override and tell the parts that care."""

    def __init__(self, core: "Friday"):
        self.core, self.last = core, current(core)

    def tick(self) -> None:
        now = current(self.core)
        if now != self.last:
            self.last = now
            self.core.emit("profile", name=now)
            self.core.emit("state")


def install(core: "Friday") -> Watcher:
    if "profiles" not in core.services:
        w = Watcher(core)
        core.services["profiles"] = w
        core.on("tick", lambda **_: w.tick())
    return core.services["profiles"]
