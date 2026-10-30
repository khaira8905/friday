"""Record a routine from the user's own clicks and typing in Friday's Chrome (Playwright codegen style).

    "record routine amizone_attendance"  -> Friday's Chrome opens; do the task once
    "stop recording"                     -> saved as routines/amizone_attendance.yaml (kind: recorded)

Typed values become parameters: personal-looking fields get no saved value (asked at run time), other
values become editable defaults. Password/OTP fields are never recorded: they become handoff steps.
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse

import yaml

from friday.routines import NAME_RX
from friday.tools.browser import PERSONAL_LABEL, browser

if TYPE_CHECKING:
    from friday.core import Friday

RECORDER_JS = (Path(__file__).parent / "recorder_page.js").read_text(encoding="utf-8")


def _slug(label: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:30] or "value"
    if not base[0].isalpha():
        base = "f_" + base
    name, n = base, 2
    while name in taken:
        name, n = f"{base}_{n}", n + 1
    taken.add(name)
    return name


def build_routine(name: str, steps: list[dict], description: str = "") -> dict:
    """Turn raw recorded steps into a routine definition (pure function, easy to test)."""
    clean: list[dict] = []
    for s in steps:
        if clean and s["action"] in ("fill", "select") and clean[-1]["action"] == s["action"] \
                and clean[-1].get("selector") == s.get("selector"):
            clean[-1] = s                       # keep only the final value typed into a field
            continue
        if clean and s == clean[-1]:
            continue
        clean.append(s)
    params, taken, out = [], set(), []
    for s in clean:
        step = {k: v for k, v in s.items() if k in ("action", "selector", "url", "text", "key", "instruction")}
        if s["action"] in ("fill", "select"):
            label = s.get("label") or "value"
            pname = _slug(label, taken)
            personal = bool(PERSONAL_LABEL.search(label)) or len(s.get("value", "")) > 200
            params.append({"name": pname, "prompt": label} | ({} if personal else {"default": s.get("value", "")}))
            step["value"] = "{" + pname + "}"
            step["text"] = label
        out.append(step)
    return {"name": name, "kind": "recorded", "description": description or f"Recorded on {time.strftime('%Y-%m-%d')}",
            "stop_before_submit": True, "params": params, "steps": out}


class Recorder:
    def __init__(self, core: "Friday"):
        self.core = core
        self.name = ""
        self.steps: list[dict] = []
        self.active = False
        self._bound = False
        self._last_action = 0.0

    def _on_step(self, source, step: dict) -> None:
        if self.active and isinstance(step, dict) and step.get("action"):
            self.steps.append(step)
            self._last_action = time.time()

    def _on_nav(self, frame) -> None:
        # Navigations the user typed in the address bar (not caused by a click just before).
        if self.active and frame.parent_frame is None and urlparse(frame.url).scheme in ("http", "https") \
                and time.time() - self._last_action > 3:
            self.steps.append({"action": "goto", "url": frame.url})

    def start(self, name: str, url: str = "") -> str:
        if not NAME_RX.match(name):
            return "Routine names are lower_case like amizone_feedback."
        if self.active:
            return f"Already recording '{self.name}'. Say 'stop recording' first."
        b = browser(self.core)

        def go():
            page = b.page()
            if not self._bound:
                b.ctx.expose_binding("__fridayRecord", self._on_step)
                b.ctx.add_init_script(RECORDER_JS)
                self._bound = True
            page.on("framenavigated", self._on_nav)
            if url:
                page.goto(url, wait_until="domcontentloaded", timeout=45000)
            page.evaluate(RECORDER_JS)
            page.bring_to_front()
            return page.url
        self.name, self.steps, self.active = name, [], True
        current = b.run(go)
        if urlparse(current).scheme in ("http", "https"):
            self.steps.append({"action": "goto", "url": current})
        self.core.audit.log("record_routine", {"name": name}, "-", "user", "recording started", origin="user")
        return (f"Recording '{name}'. Do the task once in the Friday Chrome window "
                "(I never record passwords or OTPs), then say 'stop recording'.")

    def stop(self) -> str:
        if not self.active:
            return "I'm not recording anything."
        self.active = False
        if len(self.steps) < 2:
            return "Nothing was recorded, so I didn't save a routine."
        data = build_routine(self.name, self.steps)
        path = self.core.paths.routines / f"{self.name}.yaml"
        path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
        self.core.audit.log("record_routine", {"name": self.name}, "-", "user",
                            f"saved {len(data['steps'])} steps to {path.name}", origin="user")
        asks = [p["name"] for p in data["params"] if "default" not in p]
        return (f"Saved routine '{self.name}' with {len(data['steps'])} steps. Run it with: run routine {self.name}"
                + (" " + " ".join(f"{a}=..." for a in asks) if asks else "")
                + ". It stops before the final submit; edit routines/" + path.name + " to change that.")
