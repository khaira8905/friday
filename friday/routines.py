"""Saved routines (routines/*.yaml).

recorded: steps captured from the user's own clicks/typing (friday/recorder.py) and replayed with no brain call.
          Every step still goes through the gate (browser_* tools), so submits stop or ask as usual.
smart:    a saved prompt with parameters; the brain does the steps that need reading or judgement.

    name: amizone_feedback          kind: smart | recorded
    params: [{name: rating, prompt: "Rating 1-5 for every question?", default: "5"}]
    stop_before_submit: true        # never press the final submit; the user does
    start_url: https://...          prompt: "... {rating} ..."      (smart)
    steps: [{action: goto|click|fill|select|press|handoff, selector, value, url, instruction}]   (recorded)
    daily_at: "09:00"               # optional: run once a day at this time (unattended steps still wait for you)
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

from friday.browser import PAGE_JS
from friday.tools.base import S, Assessment, ToolError, tool

if TYPE_CHECKING:
    from friday.core import Friday

NAME_RX = re.compile(r"^[a-z][a-z0-9_]{1,40}$")


@dataclass
class Routine:
    name: str
    kind: str
    description: str = ""
    params: list[dict] = field(default_factory=list)
    stop_before_submit: bool = True
    start_url: str = ""
    prompt: str = ""
    steps: list[dict] = field(default_factory=list)
    model: str = "sonnet"
    daily_at: str = ""

    def values(self, given: dict) -> tuple[dict, list[dict]]:
        out, missing = {}, []
        for p in self.params:
            v = given.get(p["name"], p.get("default"))
            if v in (None, ""):
                missing.append(p)
            else:
                out[p["name"]] = str(v)
        return out, missing

    def fill(self, text: str, values: dict) -> str:
        return re.sub(r"\{(\w+)\}", lambda m: values.get(m.group(1), m.group(0)), text)


def load_all(folder: Path) -> dict[str, Routine]:
    out = {}
    for p in sorted(Path(folder).glob("*.yaml")):
        try:
            d = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            r = Routine(**{k: v for k, v in d.items() if k in Routine.__dataclass_fields__})
        except (yaml.YAMLError, TypeError):
            continue
        if NAME_RX.match(r.name or "") and r.kind in ("smart", "recorded"):
            out[r.name] = r
    return out


def get(core: "Friday", name: str) -> Routine:
    routines = load_all(core.paths.routines)
    if name not in routines:
        raise ToolError(f"no routine called '{name}'. Saved routines: " + (", ".join(routines) or "none"))
    return routines[name]


def _text(res: dict) -> str:
    return " ".join(c.get("text", "") for c in res["content"] if c.get("type") == "text")


def replay(core: "Friday", r: Routine, values: dict) -> str:
    """Run a recorded routine step by step through the gate. No brain call."""
    from friday.tools.browser import browser
    b = browser(core)
    for i, step in enumerate(r.steps, start=1):
        if core.cancel_event.is_set():
            return f"Routine {r.name} stopped by the kill switch."
        action = step.get("action")
        if action == "handoff":
            core.handoff("routine step", step.get("instruction", "do this step yourself"))
            continue
        if action == "goto":
            res = core.gate.call("browser_open", {"url": step["url"]}, origin="routine")
        else:
            sel = step["selector"]

            def find():
                try:
                    b.page().wait_for_selector(sel, state="visible", timeout=20000)
                except Exception:  # noqa: BLE001
                    return None
                return b.page().evaluate(PAGE_JS, {"op": "tag", "ref": None, "sel": sel})
            ref = b.run(find, timeout=60)
            if ref is None:
                return f"Routine {r.name} stopped at step {i}: the page no longer has '{step.get('text') or sel}'."
            value = r.fill(str(step.get("value", "")), values)
            if action == "click":
                res = core.gate.call("browser_click", {"ref": ref}, origin="routine")
            elif action == "fill":
                res = core.gate.call("browser_type", {"ref": ref, "text": value}, origin="routine")
            elif action == "select":
                res = core.gate.call("browser_fill_form", {"fields": {str(ref): value}}, origin="routine")
            elif action == "press":
                res = core.gate.call("browser_submit", {"ref": ref}, origin="routine")
            else:
                return f"Routine {r.name}: unknown step '{action}'."
        out = _text(res)
        if "Stopped before submitting" in out:
            return (f"Routine {r.name}: everything is filled in and I stopped before the final submit "
                    f"(step {i} of {len(r.steps)}). Please check it in the Friday Chrome window and submit yourself.")
        if not res["ok"]:
            return f"Routine {r.name} stopped at step {i} ({action}): {out}"
        time.sleep(0.3)
    return f"Routine {r.name} finished ({len(r.steps)} steps)."


def smart_instructions(r: Routine, values: dict) -> str:
    text = r.fill(r.prompt, values).strip()
    if r.start_url:
        text = f"Start at {r.start_url}.\n{text}"
    if r.stop_before_submit:
        text += ("\n\nRule for this routine: do NOT press the final submit button. Fill everything, stop on the "
                 "final/review page, and tell the user what is filled in so they can check it and submit.")
    return f"[Saved routine '{r.name}']\n{text}"


# ---- tools ------------------------------------------------------------------------------------
@tool("list_routines", "List saved routines and the parameters each one needs.")
def list_routines(args: dict, core: "Friday"):
    rs = load_all(core.paths.routines)
    if not rs:
        return "No saved routines."
    lines = []
    for r in rs.values():
        params = ", ".join(p["name"] + (f"={p['default']}" if p.get("default") else "") for p in r.params) or "none"
        lines.append(f"- {r.name} ({r.kind}): {r.description} params: {params}")
    return "\n".join(lines)


def _assess_run(args: dict, core: "Friday") -> Assessment:
    r = get(core, args["name"])
    values, missing = r.values(args.get("params") or {})
    if missing:
        raise ToolError("this routine needs: " + "; ".join(f"{p['name']} ({p.get('prompt', p['name'])})" for p in missing)
                        + f". Ask the user, then call again. Example: run routine {r.name} "
                        + " ".join(f"{p['name']}=..." for p in missing))
    payload = {"Routine": f"{r.name} ({r.kind})", "What": r.description or "-",
               **{f"Param: {k}": v for k, v in values.items()}}
    if r.stop_before_submit:
        payload["Final submit"] = "left to you"
    return Assessment(tier="confirm", title=f"Run routine {r.name}", payload=payload)


@tool("run_routine", "Run a saved routine by name with its parameters ({name: value}). Recorded routines replay "
      "the user's own steps; smart routines return instructions for you to follow.",
      {"name": S, "params": {"type": "object", "additionalProperties": {"type": "string"}}}, ["name"],
      assess=_assess_run)
def run_routine(args: dict, core: "Friday"):
    r = get(core, args["name"])
    values, _ = r.values(args.get("params") or {})
    if core.current is not None and r.stop_before_submit:
        core.current.flags["no_submit"] = True        # enforced by the gate for the rest of this task
    if r.kind == "recorded":
        return replay(core, r, values)
    return smart_instructions(r, values)


def due_daily(core: "Friday") -> list[Routine]:
    """Routines with daily_at that haven't run today and whose time has passed."""
    ran = core.state.get("routines_ran") or {}
    now = datetime.now().strftime("%H:%M")
    today = date.today().isoformat()
    return [r for r in load_all(core.paths.routines).values()
            if r.daily_at and now >= str(r.daily_at) and ran.get(r.name) != today]


def mark_ran(core: "Friday", name: str) -> None:
    ran = dict(core.state.get("routines_ran") or {})
    ran[name] = date.today().isoformat()
    core.state.set("routines_ran", ran)
