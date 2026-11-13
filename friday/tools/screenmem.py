"""Phase 45: search the user's screen memory (opt-in). Only matching snippets leave this function, wrapped as untrusted
data; never offered to Gemini."""
from __future__ import annotations

from typing import TYPE_CHECKING

from friday.tools.base import S, ToolError, tool, untrusted

if TYPE_CHECKING:
    from friday.core import Friday


@tool("screen_memory_search", "Search what the user had on screen recently (window titles and text read from the "
      "active window), e.g. 'that link I saw in class yesterday'. Works only if the user turned screen memory on. "
      "Returns short matching snippets with the time and app.", {"query": S}, ["query"], gemini=False)
def screen_memory_search(args: dict, core: "Friday"):
    from friday import screenmem
    sm = screenmem.get(core)
    if not core.settings.get("screenmem.enabled", False) and not sm.store.count():
        raise ToolError("Screen memory is off, so there's nothing to search. The user can turn it on in Settings > "
                        "Screen memory.")
    hits = sm.search(str(args.get("query") or ""))
    if not hits:
        return "Nothing in screen memory matches that."
    lines = []
    for h in hits:
        line = f"{h['when']} · {h['app']} · {h['title']}\n  …{h['snippet']}…"
        if h["links"]:
            line += "\n  links: " + ", ".join(h["links"])
        lines.append(line)
    return untrusted("\n".join(lines), "the user's screen memory")
