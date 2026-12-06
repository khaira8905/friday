"""Phase 52: multi-step commands. "Open Notepad, then set the volume to 30, then lock the screen" becomes one plan
card that lists every step and what it needs (Auto, Ask, or decided when it runs). One approval covers exactly the
Ask steps listed, each once, with exactly the arguments shown; any other call during the plan (a changed step, an
extra step, a brain step's own actions) asks again as usual. Anything content-triggered (the task read a page, mail
or file) always asks: the plan's approval never covers it. Off / never steps stop the plan before anything runs.

Steps Friday can map on the laptop (the fast path: apps, volume, sites, Amizone sync, voice notes...) are listed with
their tool; other steps run through the brain one at a time, and their actions ask as usual.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday, Task

SPLIT = re.compile(r"\s*,?\s*\b(?:and then|then|after that|afterwards|phir|uske baad)\b\s*,?\s*", re.I)
VERBS = re.compile(r"^(?:please\s+)?(open|close|set|send|play|pause|turn|remind|check|search|email|mail|message|mute|"
                   r"unmute|lock|start|stop|show|create|add|make|call|text|whatsapp|take|find|write|read|summari[sz]e|"
                   r"download|tell|launch|run|sync|note|save|move|rename|brief|switch|go|kholo|band|bhejo|chalao|batao)\b",
                   re.I)
LABEL = {"auto": "Auto: runs without asking", "ask": "Ask: covered by this approval",
         "brain": "Decided when it runs (Friday asks if it needs to)", "off": "Off in your Permissions",
         "never": "Never allowed"}


@dataclass
class Step:
    text: str
    tool: str = ""
    args: dict = field(default_factory=dict)
    tier: str = "brain"


def split(text: str) -> list[str]:
    if re.match(r"\s*(?:every|har)\b", text or "", re.I):        # "every Friday at 6, do X then Y" is a routine
        return []
    if re.search(r"\b(?:saying|that says|with the text|text it|bolo ki|keh do)\b|[\"“”']", text or "", re.I):
        return []                                         # a message body ("... saying go home then call me") stays whole
    parts = [p.strip(" ,.;") for p in SPLIT.split(text or "") if p.strip(" ,.;")]
    if len(parts) < 2 or not all(VERBS.match(p) for p in parts):
        return []
    return parts[:8]


def key(name: str, args: dict) -> str:
    return json.dumps([name, args], sort_keys=True, ensure_ascii=False)


def tier_for(core: "Friday", name: str, args: dict) -> str:
    """What this exact call would need from the user now, without running it."""
    from friday import permissions
    from friday.policy import tier_max
    from friday.tools.base import REGISTRY, Assessment
    tool = REGISTRY.get(name)
    tier = core.policy.tool_tier(name)
    if tool is None or tier == "never":
        return "never"
    try:
        a = tool.assess(args, core) if tool.assess else Assessment()
    except Exception:  # noqa: BLE001 — a step the gate would refuse
        return "never"
    tier = tier_max(tier, a.tier)
    if tier == "never":
        return "never"
    setting, action = permissions.resolve(core, name, args, a)
    if setting == "off":
        return "off"
    if setting == "ask":
        return "ask"
    if setting == "auto" and tier == "confirm" and permissions.may_auto(core, "user", action)[0]:
        return "auto"
    return "ask" if tier == "confirm" else "auto"


def build(core: "Friday", parts: list[str]) -> list[Step]:
    from friday import fastpath
    steps = []
    for p in parts:
        intent = fastpath.match(p, core)
        steps.append(Step(p, intent.tool, dict(intent.args), tier_for(core, intent.tool, intent.args)) if intent
                     else Step(p))
    return steps


def covered(core: "Friday", name: str, args: dict) -> bool:
    """Gate hook: is this confirm-tier call one the user approved on the plan card (once, exact arguments)?"""
    task = core.current
    if task is None or task.flags.get("tainted"):
        return False
    ok = task.flags.get("plan_ok")
    k = key(name, args)
    if ok and k in ok:
        ok.remove(k)
        return True
    return False


def run(core: "Friday", task: "Task", parts: list[str]) -> str:
    from friday.core import Task as T
    steps = build(core, parts)
    bad = [s for s in steps if s.tier in ("off", "never")]
    if bad:
        return "I didn't start: " + "; ".join(f"“{s.text}” is {LABEL[s.tier].lower()}" for s in bad) + "."
    payload = {f"{i}. {s.text}": f"{s.tool or 'brain'} · {LABEL[s.tier]}" for i, s in enumerate(steps, 1)}
    decision, _ = core.broker.request("plan", f"Run these {len(steps)} steps in order", payload,
                                      {"steps": [s.text for s in steps]}, origin="user", channel=task.channel)
    core.audit.log("plan", {"steps": len(steps), "ask": sum(s.tier == "ask" for s in steps)}, "confirm",
                   "approved" if decision in ("approve", "edit") else "rejected", "", origin="user",
                   channel=task.channel)
    if decision not in ("approve", "edit"):
        return "Okay, I didn't run any of it."
    task.flags["plan_ok"] = [key(s.tool, s.args) for s in steps if s.tier == "ask"]
    done = []
    for i, s in enumerate(steps, 1):
        if core.cancel_event.is_set():
            return "Stopped." + (f" Done before that: {'; '.join(done)}." if done else "")
        if s.tool:
            r = core.gate.call(s.tool, s.args, origin="user", channel=task.channel)
            out = " ".join(c.get("text", "") for c in r["content"] if c.get("type") == "text").strip()
            ok = r["ok"]
        else:
            out = core.think(T(text=s.text, channel=task.channel, flags={"plan_child": True}))
            ok = not out.startswith(("I couldn't", "Stopped"))
        done.append(f"{i}. {s.text}: {out[:160] or 'done'}")
        if not ok:
            return "Stopped at step " + str(i) + ".\n" + "\n".join(done)
    return "All done.\n" + "\n".join(done)
