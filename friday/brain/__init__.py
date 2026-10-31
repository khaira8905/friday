"""Pluggable brains. Each brain has .name, .run(task) -> BrainResult and .cancel()."""
from __future__ import annotations

from typing import TYPE_CHECKING

from friday.brain.base import BrainResult, pick_model  # noqa: F401

if TYPE_CHECKING:
    from friday.core import Friday


def make_brains(core: "Friday") -> dict:
    from friday.brain.claude_cli import ClaudeBrain
    from friday.brain.ollama import OllamaBrain
    brains = {"claude": ClaudeBrain(core), "local": OllamaBrain(core)}
    try:
        from friday.brain.gemini import GeminiBrain
        brains["gemini"] = GeminiBrain(core)
    except ImportError:
        pass
    return brains
