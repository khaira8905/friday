"""Phase 43: the panel's Persona (SOUL.md) editor and Skills list. These are the user's own clicks: the panel may save
SOUL.md and remove a skill (to the Recycle Bin, never a permanent delete); Friday's tools can do neither
(policy.GUARDED_FILES / GUARDED_DIRS). Adding or changing a skill from chat always goes through the skill_save card."""
from __future__ import annotations

from typing import TYPE_CHECKING

from friday import skills, soul
from friday.webapi import get, post

if TYPE_CHECKING:
    from friday.core import Friday


@get("/api/soul")
def read_soul(core: "Friday", q: dict) -> dict:
    soul.ensure(core)
    try:
        text = soul.path(core).read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    return {"text": text, "problems": soul.problems(text[:soul.MAX]), "max": soul.MAX, "used": bool(soul.text(core))}


@post("/api/soul")
def save_soul(core: "Friday", body: dict) -> dict:
    text = str(body.get("text") or "")
    if len(text) > soul.MAX:
        return {"ok": False, "error": f"Keep the persona under {soul.MAX} characters; Friday reads only that much."}
    found = soul.problems(text)
    if found:
        return {"ok": False, "error": "This looks like hidden instructions, so it wasn't saved: " + "; ".join(found[:2])}
    soul.path(core).write_text(text, encoding="utf-8")
    core.audit.log("soul_edit", {"chars": len(text)}, "-", "user", "saved from the panel", origin="user")
    return {"ok": True}


@get("/api/skills")
def list_skills(core: "Friday", q: dict) -> dict:
    return {"skills": [{"name": s["name"], "when": s["when"], "tools": s["tools"], "steps": s["steps"], "ok": s["ok"],
                        "text": s["text"]} for s in skills.all_skills(core)]}


@post("/api/skill/delete")
def delete_skill(core: "Friday", body: dict) -> dict:
    from friday import errors, winshell
    name = str(body.get("name") or "")
    try:
        p = skills.path(core, name)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    if not p.exists():
        return {"ok": False, "error": "That skill is already gone."}
    try:
        winshell.recycle(str(p.parent))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": errors.explain(e, "removing the skill")}
    core.audit.log("skill_delete", {"name": name}, "-", "user", "moved to the Recycle Bin from the panel", origin="user")
    return {"ok": True}
