"""SOUL.md: Friday's persona, a small file the user owns in FridayData (name, tone, chattiness, language, words to
avoid). It is added to every brain prompt as style only. The language rule itself is fixed in the system prompt and
enforced by friday.language.roman(), so editing this file cannot switch replies to Devanagari.

Safety: Friday's tools cannot write this file (friday/policy.py guards it), it is capped, and it passes the memory
scanner on every load; text that looks like an injection is ignored until the user fixes it.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from friday import language, memscan

if TYPE_CHECKING:
    from friday.core import Friday

NAME, MAX = "SOUL.md", 1500
DEFAULT = f"""# Friday's persona (edit freely; keep it short)

- Name: Friday
- Tone: friendly, calm, to the point
- Chattiness: low (one or two sentences unless I ask for detail)
- {language.RULE}
- Never say: "As an AI", "I hope this helps"
"""
_cache: dict[str, tuple[float, str]] = {}


def path(core: "Friday"):
    return core.paths.fridaydata / NAME


def ensure(core: "Friday") -> None:
    p = path(core)
    try:
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(DEFAULT, encoding="utf-8")
    except OSError:
        pass


def problems(text: str) -> list[str]:
    return memscan.scan(text)


def text(core: "Friday") -> str:
    """The persona for prompts: '' when the file is missing, empty or fails the scan."""
    p = path(core)
    try:
        m = p.stat().st_mtime
    except OSError:
        return ""
    hit = _cache.get(str(p))
    if hit and hit[0] == m:
        return hit[1]
    try:
        raw = p.read_text(encoding="utf-8", errors="replace")[:MAX].strip()
    except OSError:
        return ""
    out = "" if problems(raw) else raw
    _cache[str(p)] = (m, out)
    return out
