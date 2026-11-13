"""Phase 43: learning from use, always with the user's approval.

- After a task that worked and used 3+ different tools, the reply ends with an offer; "save that as a skill" drafts a
  SKILL.md from the steps (no brain call) and puts it on the skill_save approval card (full text + diff).
- When a reply that followed a saved skill is corrected ("no, do it like this", "galat", "instead ..."), and the
  corrected task works, Friday proposes the updated skill on the same kind of card.
- Corrections and preferences in the user's own words ("don't ...", "I prefer ...", "from now on ...", "hamesha ...")
  are proposed as memories: `remember` with proposed=true, which raises itself to a one-click approval card.
Everything proposed runs on its own thread, so a waiting card never blocks the next request.
"""
from __future__ import annotations

import re
import threading
from typing import TYPE_CHECKING

from friday import skills

if TYPE_CHECKING:
    from friday.core import Friday, Task

MIN_TOOLS = 3
CHANNELS = {"desktop", "terminal", "phone"}
PREF_RX = re.compile(
    r"^(?:please\s+|friday,?\s+)?(?:(?:don'?t|do not|stop|always)\s+\w+|never\s+(?!mind\b)\w+|i\s+(?:prefer|like|want|"
    r"don'?t like|hate)\b|from now on\b|in future\b|next time\b|mujhe\b.*\b(?:pasand|chahiye)\b|kabhi (?:mat|nahi)\b|"
    r"hamesha\b)", re.I)
CORRECTION_RX = re.compile(r"^(?:no\b|nope\b|not like that|that'?s (?:wrong|not right)|wrong\b|galat\b|nahi\b|"
                           r"actually\b)|\binstead\b", re.I)
FAILED = ("I couldn't", "Something went wrong", "The voice note was not sent", "Stopped.")


def _tools(steps: list[dict]) -> list[str]:
    out: list[str] = []
    for st in steps:
        if st.get("decision") not in ("denied", "error", "cancelled", "rejected") and st["tool"] not in out:
            out.append(st["tool"])
    return out


def _bg(core: "Friday", tool: str, args: dict) -> None:
    threading.Thread(target=lambda: core.gate.call(tool, args, origin="user"), daemon=True,
                     name=f"friday-propose-{tool}").start()


def after_task(core: "Friday", task: "Task", reply: str, steps: list[dict]) -> str:
    """Called by the worker when a task finishes. Returns the reply, maybe with the skill offer added."""
    if task.channel not in CHANNELS or not reply:
        return reply
    ok = not reply.startswith(FAILED)
    text = task.text.strip()
    prev = getattr(core, "_learn_last", None)
    tools = _tools(steps)
    if ok and len(text) <= 240 and "?" not in text and PREF_RX.search(text):
        _bg(core, "remember", {"text": text, "proposed": True})
    if ok and prev and prev.get("skills") and CORRECTION_RX.search(text) and tools:
        name = prev["skills"][0]
        old = skills.read(core, name)
        if old:
            when = skills.parse(old)["when"] or prev["text"]
            _, draft = skills.draft(when, steps, name)
            _bg(core, "skill_save", {"name": name, "text": draft})
    if ok and len(tools) >= MIN_TOOLS:
        core._learn_last = {"text": text, "steps": list(steps), "skills": task.flags.get("skills") or []}
        if not task.flags.get("skills") and "skill_save" not in tools:
            reply += f"\n\n(That took {len(tools)} steps. Say \"save that as a skill\" and I'll reuse them next time.)"
    elif task.flags.get("skills"):
        core._learn_last = {"text": text, "steps": list(steps), "skills": task.flags["skills"]}
    return reply


def save_from_last(core: "Friday", name: str = "") -> str:
    """'save that as a skill [called X]': draft from the last multi-step task and ask the user (skill_save card)."""
    last = getattr(core, "_learn_last", None)
    if not last or len(_tools(last["steps"])) < MIN_TOOLS:
        return "There's no finished multi-step task to save yet. Ask me to do something first, then say it again."
    skill_name, text = skills.draft(last["text"], last["steps"], name)
    r = core.gate.call("skill_save", {"name": skill_name, "text": text}, origin="user")
    return " ".join(c.get("text", "") for c in r["content"] if c.get("type") == "text")


def prompt_lines(core: "Friday", task: "Task") -> list[str]:
    """Saved skills that fit this request, for the Claude and local prompts (never Gemini). They are the user's own
    approved, scan-clean procedures, so they are shown as guidance (drafting already strips page text from steps)."""
    if task.channel.startswith(("heartbeat", "dictation")):
        return []
    found = skills.relevant(core, task.text)
    if not found:
        return []
    task.flags["skills"] = [s["name"] for s in found]
    return ["Saved skills the user approved that may fit this request (follow one if it fits; adapt it if needed; "
            "every action still goes through the normal permissions):"] + [s["text"].strip() for s in found]
