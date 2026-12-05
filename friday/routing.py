"""Phase 49: smart routing. In "Online: Claude" mode, short or private requests (memory, notes, the user's own files,
quick facts) go to the local model, and everything else goes to Claude. Every reply says which brain answered.

Rules:
  - Only in Claude mode, only with `local.routing` on (default on), only where the power profile allows a local model
    and the laptop is not on battery (profiles.local_allowed), only if the model is downloaded.
  - Anything that needs the web, a browser, mail, messages, Amizone, a routine, an attachment, a screenshot or several
    steps goes to Claude, and so does anything long.
  - If the local model fails, Friday answers with Claude instead (routing is Friday's choice, so it may fall back).
    The user's mode never changes: Local, Offline and Gemini modes behave exactly as before.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday, Task

MAX_WORDS = 24
PRIVATE = re.compile(
    r"\b(remember|recall|forget|memor(y|ies)|my notes?|notes? (about|on)|note (that|down)|what did i (say|save|note)|"
    r"my files?|my documents?|my downloads|in (my )?(downloads|documents|desktop)|find (the |my )?file|which file|"
    r"clipboard|yaad (rakh|hai)|yaad karo|mere notes|meri file)\b", re.I)
QUICK = re.compile(r"^(what|who|when|where|which|how (many|much|long|do|does|is)|define|meaning of|is|are|does|kya|"
                   r"kaun|kab|kahan|kitna|kitne|matlab)\b", re.I)
NEEDS_CLAUDE = re.compile(
    r"\b(search|google|web|online|internet|latest|today'?s|news|weather|price|website|site|browser|open|email|mail|"
    r"gmail|send|message|whatsapp|telegram|amizone|attendance|deadline|routine|schedule|every|remind|research|paper|"
    r"screenshot|screen|click|type|then|after that|and then|phir|uske baad|summari[sz]e|translate|write|draft|plan|"
    r"code|explain|compare|step)\b", re.I)
SHARE = re.compile(r"\b(send|email|whatsapp|telegram|message|share|upload)\b", re.I)


def kind(text: str) -> str:
    """'private', 'quick' or '' (not for the local model)."""
    t = (text or "").strip()
    if not t or len(t.split()) > MAX_WORDS:
        return ""
    if PRIVATE.search(t) and not SHARE.search(t):
        return "private"
    if NEEDS_CLAUDE.search(t):
        return ""
    if QUICK.search(t) or t.endswith("?"):
        return "quick"
    return ""


def choose(core: "Friday", task: "Task") -> str:
    """The brain for this task: 'local' when the rules above send it there, else the mode's own brain."""
    from friday import modes, profiles
    default = modes.brain_for(core)
    if default != "claude" or modes.current(core) != "claude" or "local" not in core.brains:
        return default
    f = task.flags
    if not core.settings.get("local.routing", True) or task.attachments or task.model or task.channel in (
            "schedule", "routine") or any(f.get(k) for k in ("files", "complex", "routine", "no_tools", "no_route")):
        return default
    if not kind(task.text) or not profiles.local_allowed(core):
        return default
    return "local" if installed(core.brains["local"].model) else default


def installed(model: str) -> bool:
    """Is the model downloaded? Read from Ollama's manifest folder, so Ollama isn't started just to ask."""
    name, _, tag = str(model).partition(":")
    base = Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama" / "models")
    return (base / "manifests" / "registry.ollama.ai" / "library" / name / (tag or "latest")).exists()


def label(brain: str, model: str = "") -> str:
    """What a reply's footer says: 'Claude (haiku)', 'Local: llama3.2:1b', 'Gemini', 'Fast path'."""
    if brain == "claude":
        return f"Claude ({model})" if model else "Claude"
    if brain == "local":
        return f"Local: {model}" if model else "Local"
    if brain == "gemini":
        return "Gemini"
    return "Fast path" if brain == "fast" else brain.title()
