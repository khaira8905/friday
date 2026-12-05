"""Panel routes for Phase 51: wake word and clap status, the workspace test, the study planner, the brief, demo mode."""
from __future__ import annotations

import threading
from datetime import date
from typing import TYPE_CHECKING

from friday.webapi import get, post

if TYPE_CHECKING:
    from friday.core import Friday


@get("/api/listen")
def listen_status(core: "Friday", q: dict) -> dict:
    from friday import listen, workspace
    lst = core.services.get("listener")
    wake, clap = lst.wants() if lst else (False, False)
    return {"wake_on": bool(core.settings.get("wake.enabled", False)), "clap_on": bool(core.settings.get("clap.enabled", False)),
            "active": {"wake": wake, "clap": clap}, "listening": bool(getattr(lst, "listening", False)),
            "phrase": "Hey Jarvis", "model": (listen.model_dir(core) / f"{listen.WAKE_MODEL}.onnx").exists(),
            "mic_busy": listen.mic_in_use_by_others(), "workspace": workspace.workspace(core)}


@post("/api/workspace/test")
def workspace_test(core: "Friday", body: dict) -> dict:
    from friday import workspace
    panel = core.services.get("panel")
    threading.Thread(target=workspace.open_workspace, args=(core,),
                     kwargs={"open_panel": (lambda: panel.open(user=True)) if panel else None}, daemon=True).start()
    return {"ok": True}


def _day(v) -> date:
    return date.fromisoformat(str(v)) if v else date.today()


@get("/api/planner")
def planner_get(core: "Friday", q: dict) -> dict:
    from friday import planner
    d, day = planner.load(core), _day((q.get("day") or [""])[0] if isinstance(q.get("day"), list) else q.get("day"))
    return {"day": day.isoformat(), "blocks": d["plans"].get(day.isoformat()) or [], "exams": d["exams"],
            "window": core.settings.get("planner.day", "16:00-22:00"),
            "reminders": core.settings.get("planner.reminders", True) is not False}


@post("/api/planner/plan")
def planner_plan(core: "Friday", body: dict) -> dict:
    from friday import planner
    return {"ok": True, "blocks": planner.plan(core, _day(body.get("day")))}


@post("/api/planner/move")
def planner_move(core: "Friday", body: dict) -> dict:
    from friday import planner
    try:
        return {"ok": True, "blocks": planner.move(core, _day(body.get("day")).isoformat(), str(body.get("id")),
                                                   str(body.get("start")))}
    except ValueError as e:
        return {"ok": False, "error": str(e)}


@post("/api/planner/exam")
def planner_exam(core: "Friday", body: dict) -> dict:
    from friday import planner
    try:
        if body.get("remove"):
            planner.remove_exam(core, str(body["remove"]))
            return {"ok": True}
        return {"ok": True, "exam": planner.add_exam(core, str(body.get("course") or ""), str(body.get("date") or ""))}
    except ValueError as e:
        return {"ok": False, "error": f"use a course name and a date like 2026-12-20 ({e})"}


@post("/api/brief/now")
def brief_now(core: "Friday", body: dict) -> dict:
    from friday import briefs
    text = briefs.build(core, evening=bool(body.get("evening")))
    core.state.set("briefing_text", text)
    return {"ok": True, "text": text}


@post("/api/demo")
def demo_start(core: "Friday", body: dict) -> dict:
    from friday import demo
    panel = core.services.get("panel")
    return {"ok": True, "reply": demo.start(core, send=bool(body.get("send")),
                                            open_panel=(lambda tab: panel.open(user=True, tab=tab)) if panel else None)}
