"""Memory tools: remember, recall, forget, list. Notes come back wrapped as data, not instructions."""
from __future__ import annotations

from typing import TYPE_CHECKING

from friday.tools.base import I, S, Assessment, ToolError, tool, untrusted

if TYPE_CHECKING:
    from friday.core import Friday


def _fmt(rows: list[dict]) -> str:
    return "\n".join(f"#{r['id']} ({r['created']}{', ' + r['tags'] if r['tags'] else ''}): {r['text']}" for r in rows)


def _assess_remember(args: dict, core: "Friday") -> Assessment:
    """Phase 43: a correction Friday noticed ("don't do X", "I prefer Y") is only *proposed*: proposed=true raises this
    call to an approval card, so the user saves it with one click (or rejects it). Raising a tier, never lowering."""
    if args.get("proposed"):
        return Assessment(tier="confirm", title="Remember this preference?",
                          payload={"Memory": str(args.get("text") or ""), "Why": "You said this as a correction or "
                                   "a preference. Approve to keep it for every future conversation."})
    return Assessment()


@tool("remember", "Save a short note to Friday's memory (facts about the user, preferences, deadlines...). "
      "Never store passwords, OTPs or keys. private=true encrypts it and keeps it out of future answers "
      "(only the panel shows it).", {"text": S, "tags": S, "private": {"type": "boolean"}, "proposed": {"type": "boolean"}},
      ["text"], assess=_assess_remember)
def remember(args: dict, core: "Friday"):
    channel = core.current.channel if core.current else ""
    if core.current is not None and core.current.flags.get("tainted"):
        channel = "untrusted:" + channel        # saved while reading outside content: recalling it later taints (Phase 26)
    mem = core.services["memory"]
    try:
        add = mem.add_private if args.get("private") else mem.add
        mid = add(args["text"], args.get("tags") or "", channel)
    except ValueError as e:
        raise ToolError(str(e)) from e
    return f"Remembered as #{mid}."


@tool("recall", "Search Friday's memory by keywords.", {"query": S, "limit": I}, ["query"])
def recall(args: dict, core: "Friday"):
    rows = core.services["memory"].search(args["query"], min(int(args.get("limit") or 8), 30))
    return untrusted(_fmt(rows), "Friday memory notes") if rows else "No matching memories."


@tool("list_memories", "List the most recent memories.", {"limit": I}, [])
def list_memories(args: dict, core: "Friday"):
    rows = core.services["memory"].list(limit=min(int(args.get("limit") or 20), 100))
    return untrusted(_fmt(rows), "Friday memory notes") if rows else "Memory is empty."


def _assess_forget(args: dict, core: "Friday") -> Assessment:
    m = core.services["memory"].get(int(args["id"]))
    if not m:
        raise ToolError(f"no memory #{args['id']}")
    return Assessment(tier="confirm", title="Forget a memory", payload={"Memory": f"#{m['id']}: {m['text']}"})


@tool("forget", "Delete one memory by its #id.", {"id": I}, ["id"], assess=_assess_forget)
def forget(args: dict, core: "Friday"):
    core.services["memory"].delete(int(args["id"]))
    return f"Forgot #{args['id']}."
