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
           "local strong": "local", "local light": "local", "strong": "local", "local tiny": "local",
           "local qwen": "local", "tiny": "local", "light": "local", "qwen": "local", "local eco": "local",
           "local npu": "local", "npu": "local"}
# Phase 37 (benchmarked on this laptop, PROGRESS.md): light is the default; tiny is the smallest that still calls
# tools; Qwen is heavy and only loads with 7.5 GB free. "strong" is the old name for Qwen.
# Phase 49: "eco" is the ~1B model with tool calling and Hindi (benchmarked, PROGRESS.md); context 2048; the default
# on battery and the model smart routing uses. "npu" runs on the Intel NPU through OpenVINO (friday/brain/npu.py).
LOCAL_MODELS = {"light": "granite4.1:3b", "tiny": "lfm3:1.7b", "qwen": "qwen3:8b", "eco": "llama3.2:1b",
                "npu": "npu:qwen2.5-1.5b"}
LOCAL_LABELS = {"light": "Local: light", "tiny": "Local: tiny", "qwen": "Local: Qwen", "eco": "Local: eco",
                "npu": "Local: NPU"}
HEAVY = {"qwen"}
KIND_WORDS = {"strong": "qwen", "qwen": "qwen", "tiny": "tiny", "light": "light", "eco": "eco", "npu": "npu"}
ECO_CTX = 2048


def local_models(core: "Friday") -> dict:
    return {**LOCAL_MODELS, **(core.settings.get("local.models") or {})}


def eco_model(core: "Friday") -> str:
    return local_models(core)["eco"]


def local_kind(core: "Friday") -> str:
    model = str(core.settings.get("local.model", LOCAL_MODELS["light"]))
    for k, m in local_models(core).items():
        if m == model:
            return "qwen" if k == "strong" else k               # "strong" is the old name for Qwen
    return "custom"


def mode_label(core: "Friday") -> str:
    m = current(core)
    if m == "local":
        return LOCAL_LABELS.get(local_kind(core), "Local")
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
        return f"I don't know a mode called '{name}'. Modes: Claude, Gemini, Local (eco, light, tiny or Qwen), Offline."
    note = ""
    kind = next((k for w, k in KIND_WORDS.items() if w in words.split()), "")
    if kind in HEAVY:
        import psutil
        free = psutil.virtual_memory().available / 1024 ** 3
        need = float(core.settings.get("local.qwen_min_free_gb", 7.5))
        if free < need:
            return (f"Local: Qwen is heavy and needs at least {need:g} GB free RAM; {free:.1f} GB is free now. "
                    "Use Local: light, or close some apps first.")
    if kind:   # "local light" / "local tiny" / "local qwen" also picks the local model
        from friday import prefs
        prefs.set_pref(core, "local.model", local_models(core)[kind])
    if key == "gemini" and not core.brains["gemini"].ready():
        return "The Gemini brain needs an API key in the vault first (ask me: 'get me a Gemini API key')."
    if key in ("local", "offline") and kind == "npu":        # Phase 49: the NPU needs no Ollama
        from friday.brain import npu
        ok, why = npu.status(core)
        if not ok:
            return f"Local: NPU isn't ready: {why}"
    elif key in ("local", "offline"):
        from friday.brain import ollama_server
        started = ollama_server.get(core).ensure()       # Phase 37: Ollama runs only while a local mode is used
        if started in ("running", "started", "external"):
            ok, why = core.brains["local"].status()
        else:                                            # known to be down: don't wait on a second refused connect
            ok, why = False, started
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
