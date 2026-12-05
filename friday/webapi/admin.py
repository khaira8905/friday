"""Panel admin: routines (list/record/edit), schedules editor, settings status, trusted domains, logon start.

These are the user's own edits from the panel (the user is root): validated, written directly, audited.
Nothing here can change permissions: config/policy.yaml is only written by the PIN-protected policy helper.
"""
from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

import yaml

from friday.webapi import get, post

if TYPE_CHECKING:
    from friday.core import Friday

CREATE_NO_WINDOW = 0x08000000


def _audit(core: "Friday", what: str, args: dict) -> None:
    core.audit.log(what, args, "-", "user", "edited in the panel", origin="user")


# ---- routines --------------------------------------------------------------------------------------------
@get("/api/routines")
def routines(core: "Friday", q: dict) -> dict:
    from friday.routines import NAME_RX
    out = []
    for p in sorted(core.paths.routines.glob("*.yaml")):
        if NAME_RX.match(p.stem):
            out.append({"name": p.stem, "yaml": p.read_text(encoding="utf-8", errors="replace")})
    rec = core.services.get("recorder")
    return {"routines": out, "recording": bool(rec and getattr(rec, "active", False))}


@post("/api/routines/save")
def save_routine(core: "Friday", body: dict) -> dict:
    from friday.routines import NAME_RX, Routine
    name, text = str(body.get("name") or ""), str(body.get("yaml") or "")
    if not NAME_RX.match(name):
        return {"ok": False, "error": "routine names are lower_case_with_underscores"}
    try:
        d = yaml.safe_load(text) or {}
        r = Routine(**{k: v for k, v in d.items() if k in Routine.__dataclass_fields__})
    except (yaml.YAMLError, TypeError) as e:
        return {"ok": False, "error": f"not a valid routine: {e}"}
    if r.name != name or r.kind not in ("smart", "recorded"):
        return {"ok": False, "error": "the YAML's name must match, and kind must be smart or recorded"}
    (core.paths.routines / f"{name}.yaml").write_text(text, encoding="utf-8")
    _audit(core, "routine_saved", {"name": name})
    return {"ok": True}


@post("/api/routines/record")
def record(core: "Friday", body: dict) -> dict:
    if body.get("stop"):
        return {"ok": True, "reply": core.control("stop_recording")}
    name, url = str(body.get("name") or ""), str(body.get("url") or "")
    return {"ok": True, "reply": core.control("record", name, f"record routine {name} at {url}" if url else "")}


# ---- schedules -------------------------------------------------------------------------------------------
@get("/api/schedules")
def schedules(core: "Friday", q: dict) -> dict:
    return {"schedules": core.schedules.load()}


@post("/api/schedules/save")
def save_schedules(core: "Friday", body: dict) -> dict:
    from datetime import datetime

    from friday.schedules import NAME_RX, parse_when
    items, seen = [], set()
    try:
        for s in body.get("schedules") or []:
            name = str(s.get("name") or "").strip().lower()
            if not NAME_RX.match(name) or name in seen:
                raise ValueError(f"bad or duplicate name '{name}'")
            parse_when(str(s.get("when") or ""))
            if not str(s.get("task") or "").strip():
                raise ValueError(f"{name}: what should it do?")
            seen.add(name)
            items.append({"name": name, "when": str(s["when"]).strip(), "task": str(s["task"]).strip(),
                          "enabled": bool(s.get("enabled", True)),
                          "created": s.get("created") or datetime.now().isoformat(timespec="seconds")})
    except (ValueError, AttributeError, TypeError) as e:
        return {"ok": False, "error": str(e)}
    core.schedules.save(items)
    _audit(core, "schedules_saved", {"count": len(items)})
    return {"ok": True, "schedules": items}


# ---- settings -----------------------------------------------------------------------------------------------
def startup_registered() -> bool:
    try:
        out = subprocess.run(["schtasks", "/Query", "/TN", "Friday"], capture_output=True, text=True, timeout=10,
                             creationflags=CREATE_NO_WINDOW)
        return out.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@get("/api/settings/status")
def status(core: "Friday", q: dict) -> dict:
    from friday import prefs
    from friday.browser import BrowserMissing, find_brave
    from friday.gmail import accounts as gmail_accounts
    from friday.telegram.pin import PinGuard
    from friday.trust import trust
    vault = core.services["vault"]
    try:
        brave = find_brave(core)
    except BrowserMissing:
        brave = ""
    pin = PinGuard(core)
    return {"prefs": prefs.get_all(core), "brave": brave, "startup": startup_registered(),
            "telegram": {"token": vault.has("telegram_token"), "pin": pin.is_set(), "locked": pin.locked,
                         "user": core.policy.section("telegram", {}).get("allowed_user_id"),
                         "running": "phone" in core.services},
            "gmail": {"configured": bool(gmail_accounts.labels(core)), "accounts": gmail_accounts.registry(core)},
            "trusted": trust(core).load(),
            "hotkeys": {**{k: core.settings.get(f"hotkeys.{k}") for k in ("kill", "push_to_talk", "screen_question", "panel")},
                        "quick_ask": core.state.get("quick_ask_key") or core.settings.get("hotkeys.quick_ask", "alt+space")}}


@post("/api/trusted")
def save_trusted(core: "Friday", body: dict) -> dict:
    import re

    from friday.trust import trust
    doms = {}
    for d in body.get("domains") or []:
        d = str(d).strip().lower()
        if d and not re.match(r"^[a-z0-9.-]+\.[a-z]{2,}$|^localhost$|^127\.0\.0\.1$", d):
            return {"ok": False, "error": f"'{d}' isn't a domain"}
        if d:
            doms[d] = "edited in the panel"
    t = trust(core)
    keep = t.load()
    t._write({d: keep.get(d, why) for d, why in doms.items()})
    _audit(core, "trusted_domains_saved", {"count": len(doms)})
    return {"ok": True, "trusted": t.load()}


@post("/api/startup")
def set_startup(core: "Friday", body: dict) -> dict:
    """The user's own toggle: runs scripts\\install_startup.ps1 or uninstall_startup.ps1 (normal rights)."""
    script = core.paths.root / "scripts" / ("install_startup.ps1" if body.get("on") else "uninstall_startup.ps1")
    out = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                         capture_output=True, text=True, timeout=60, creationflags=CREATE_NO_WINDOW)
    _audit(core, "startup_toggle", {"on": bool(body.get("on")), "exit": out.returncode})
    return {"ok": out.returncode == 0, "text": (out.stdout or out.stderr).strip()[-300:],
            "startup": startup_registered()}
