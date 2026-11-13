"""Phase 43: skill tools. skill_read (auto) lists or reads approved skills; skill_save (confirm, always asks) shows the
whole SKILL.md and a diff against the current version before anything is written. Neither is offered to Gemini.
A skill that looks like an injection (friday.memscan) is refused, never saved."""
from __future__ import annotations

from typing import TYPE_CHECKING

from friday import skills
from friday.tools.base import S, Assessment, ToolError, tool

if TYPE_CHECKING:
    from friday.core import Friday


@tool("skill_read", "List the user's saved skills (no name), or read one skill's steps by name. Skills are how the "
      "user approved doing a task before; follow one when it fits the request.", {"name": S}, [], gemini=False)
def skill_read(args: dict, core: "Friday"):
    name = (args.get("name") or "").strip()
    if not name:
        rows = skills.all_skills(core)
        if not rows:
            return "No saved skills yet."
        return "\n".join(f"- {s['name']}: {s['when'][:120]}" + ("" if s["ok"] else " (held: failed the safety scan)")
                         for s in rows)
    text = skills.read(core, name)
    if not text:
        raise ToolError(f"There's no skill called '{name}'. Ask me to list your skills.")
    if skills.problems(text):
        raise ToolError(f"The skill '{name}' is held because it failed the safety scan; fix it in Settings > Skills.")
    return text


def _assess_save(args: dict, core: "Friday") -> Assessment:
    name, text = (args.get("name") or "").strip(), (args.get("text") or "").strip() + "\n"
    try:
        skills.path(core, name)
    except ValueError as e:
        raise ToolError(str(e)) from None
    found = skills.problems(text)
    if found:
        raise ToolError("That skill wasn't saved because it looks unsafe: " + "; ".join(found[:2]) + ".")
    old = skills.read(core, name)
    if old.strip() == text.strip():
        raise ToolError(f"The skill '{name}' already says exactly that.")
    return Assessment(tier="confirm", title=("Update the skill " if old else "Save a new skill ") + f"'{name}'",
                      payload={"Skill": name, "Changes": skills.diff(old, text, name), "Full text": text})


@tool("skill_save", "Save or update one of the user's skills (FridayData\\skills\\<name>\\SKILL.md). The user always "
      "sees the full text and a diff and must approve. Format: '# name', 'When to use: ...', 'Tools: a, b', "
      "'## Steps' then numbered steps.", {"name": S, "text": S}, ["name", "text"], assess=_assess_save, gemini=False)
def skill_save(args: dict, core: "Friday"):
    name, text = args["name"].strip(), args["text"].strip() + "\n"
    if skills.problems(text):                    # checked again: an edited card could have changed the text
        raise ToolError("That skill wasn't saved because it looks unsafe.")
    existed = bool(skills.read(core, name))
    skills.write(core, name, text)
    return f"Skill '{name}' {'updated' if existed else 'saved'}. I'll use it when a request fits."
