"""Phase 43: self-learned skills, stored as FridayData\\skills\\<name>\\SKILL.md (one per folder).

A skill is a short, plain description of how a multi-step task was done: when to use it, the tools it used, and the
steps. Friday drafts one from a task that worked; the user sees the whole text (and a diff when it changes an existing
skill) on an approval card, and only approved skills exist. Every skill passes the Phase 38 scan (friday.memscan) when
saved and again whenever it is loaded; a skill that fails the scan is never put into a prompt.

No marketplace and no importing: Friday's tools cannot write here (policy.GUARDED_DIRS); the only writer is the
confirm-tier skill_save tool after the user approves the card. Only the guardian adds skills from outside.
"""
from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import TYPE_CHECKING

from friday import memscan

if TYPE_CHECKING:
    from friday.core import Friday

MAX_CHARS = 3000
NAME_RX = re.compile(r"^[a-z0-9][a-z0-9-]{1,39}$")
WORD = re.compile(r"[a-z0-9]{3,}")
STOP = {"the", "and", "for", "with", "this", "that", "from", "into", "please", "friday", "karo", "mujhe", "mera"}


def folder(core: "Friday") -> Path:
    return core.paths.fridaydata / "skills"


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:40].strip("-")
    return s if NAME_RX.match(s or "") else ""


def path(core: "Friday", name: str) -> Path:
    if not NAME_RX.match(name or ""):
        raise ValueError("a skill name is 2-40 lowercase letters, digits or dashes, like 'email-the-placement-cell'")
    return folder(core) / name / "SKILL.md"


def render(name: str, when: str, tools: list[str], steps: list[str]) -> str:
    out = [f"# {name}", "", f"When to use: {when.strip()}", "", "Tools: " + (", ".join(tools) or "none"), "", "## Steps"]
    out += [f"{i}. {s.strip()}" for i, s in enumerate([s for s in steps if s.strip()], 1)]
    return "\n".join(out) + "\n"


def parse(text: str) -> dict:
    when = re.search(r"^When to use:\s*(.+)$", text, re.M)
    tools = re.search(r"^Tools:\s*(.+)$", text, re.M)
    return {"when": when.group(1).strip() if when else "",
            "tools": [t.strip() for t in tools.group(1).split(",") if t.strip() and t.strip() != "none"] if tools else [],
            "steps": re.findall(r"^\d+\.\s*(.+)$", text, re.M)}


def problems(text: str) -> list[str]:
    out = list(memscan.scan(text))
    if len(text) > MAX_CHARS:
        out.append(f"longer than {MAX_CHARS} characters")
    return out


def read(core: "Friday", name: str) -> str:
    try:
        return path(core, name).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return ""


def names(core: "Friday") -> list[str]:
    d = folder(core)
    return sorted(p.parent.name for p in d.glob("*/SKILL.md")) if d.is_dir() else []


def all_skills(core: "Friday") -> list[dict]:
    out = []
    for n in names(core):
        text = read(core, n)
        out.append({"name": n, "text": text, "ok": not problems(text), **parse(text)})
    return out


def diff(old: str, new: str, name: str) -> str:
    if not old:
        return "(a new skill)"
    lines = difflib.unified_diff(old.splitlines(), new.splitlines(), f"{name} (now)", f"{name} (proposed)",
                                 lineterm="", n=1)
    return "\n".join(lines) or "(no change)"


def write(core: "Friday", name: str, text: str) -> None:
    """Only called by the skill_save tool after the user approved the card."""
    p = path(core, name)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _words(text: str) -> set[str]:
    return {w for w in WORD.findall((text or "").lower()) if w not in STOP}


def relevant(core: "Friday", request: str, limit: int = 2) -> list[dict]:
    """Approved, scan-clean skills whose "when to use" shares enough words with the request."""
    want = _words(request)
    if not want:
        return []
    scored = []
    for s in all_skills(core):
        if not s["ok"]:
            continue
        have = _words(s["when"] + " " + s["name"].replace("-", " "))
        overlap = len(want & have)
        if overlap >= 2 and overlap / max(1, len(have)) >= 0.3:
            scored.append((overlap, s))
    return [s for _, s in sorted(scored, key=lambda x: -x[0])[:limit]]


def draft(request: str, steps: list[dict], name: str = "") -> tuple[str, str]:
    """(name, SKILL.md text) from a task that worked: its request and the tool steps it took (no brain call)."""
    tools: list[str] = []
    lines: list[str] = []
    for st in steps:
        if st.get("decision") in ("denied", "error", "cancelled", "rejected"):
            continue
        if st["tool"] not in tools:
            tools.append(st["tool"])
        result = re.sub(r"<untrusted_data.*", "", str(st.get("result") or ""), flags=re.S).strip().splitlines()
        lines.append(st["tool"] + (f": {result[0][:100]}" if result and result[0] else ""))
    name = slug(name) or slug(" ".join(request.split()[:6])) or "my-skill"
    return name, render(name, request[:200], tools, lines)
