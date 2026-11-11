"""Mode switch, preferences and live resources for the panel/orb."""
from __future__ import annotations

import os
from typing import TYPE_CHECKING

import psutil

from friday import modes, prefs, themes
from friday.webapi import get, post

if TYPE_CHECKING:
    from friday.core import Friday

_cpu_primed: set[int] = set()


def friday_usage() -> dict:
    """RAM and CPU of Friday's own processes (daemon + panel + helpers; not the local model)."""
    me = psutil.Process(os.getpid())
    procs = [me]
    try:
        procs += me.children(recursive=True)
    except psutil.Error:
        pass
    rss = cpu = 0.0
    for p in procs:
        try:
            if p.name().lower().startswith(("ollama", "llama", "chrome", "brave", "msedgewebview2")):
                continue
            rss += p.memory_info().rss
            cpu += p.cpu_percent(None) if p.pid in _cpu_primed else (_cpu_primed.add(p.pid) or 0.0)
        except psutil.Error:
            continue
    return {"ram_mb": round(rss / 1024 / 1024, 1), "cpu": round(cpu / max(1, psutil.cpu_count()), 1)}


@get("/api/resources")
def resources(core: "Friday", q: dict) -> dict:
    from friday.brain.ollama import local_ram_mb
    vm = psutil.virtual_memory()
    local = core.brains.get("local")
    srv = core.services.get("ollama_server")
    models = modes.local_models(core)
    return {"friday": friday_usage(), "local_model_mb": local_ram_mb(),
            "free_gb": round(vm.available / 1024 ** 3, 1), "total_gb": round(vm.total / 1024 ** 3, 1),
            "budget_gb": local.budget_gb if local else None, "model": local.model if local else None,
            "usage": core.usage.today(), "mode": core.mode,
            # Phase 37: Local light / tiny / Qwen, the context size and whether Ollama is running
            "local_models": [{"kind": k, "label": modes.LOCAL_LABELS[k], "model": models[k], "heavy": k in modes.HEAVY}
                             for k in modes.LOCAL_LABELS if k in models],
            "ctx": int(core.settings.get("local.ctx", 4096) or 4096),
            "ollama": "running" if local_ram_mb() > 0 or (srv and srv.ours()) else "stopped"}


@get("/api/local/models")
def local_models(core: "Friday", q: dict) -> dict:
    """Phase 37: models on disk with their size. ?start=1 (the user's click) starts Ollama to list them."""
    from friday.brain import ollama_server
    from friday.tools.base import ToolError
    from friday.tools.local_models import listing
    if q.get("start"):
        ollama_server.get(core).ensure()
    try:
        return {"running": True, **listing(core)}
    except ToolError as e:
        return {"running": False, "models": [], "total_gb": 0, "error": str(e)}


@post("/api/mode")
def set_mode(core: "Friday", body: dict) -> dict:
    reply = core.switch_mode(str(body.get("mode") or ""))
    core.say(reply)
    return {"ok": core.mode == modes.ALIASES.get(str(body.get("mode") or "").lower()), "reply": reply,
            "mode": core.mode}


@post("/api/prefs")
def set_pref(core: "Friday", body: dict) -> dict:
    try:
        value = prefs.set_pref(core, str(body.get("key") or ""), body.get("value"))
    except (ValueError, TypeError, IndexError) as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "value": value}


@get("/api/prefs")
def get_prefs(core: "Friday", q: dict) -> dict:
    return {"prefs": prefs.get_all(core), "allowed": sorted(prefs.ALLOWED)}


@get("/api/theme")
def theme_preview(core: "Friday", q: dict) -> dict:
    """A theme's palette for live preview in Settings (nothing is saved until the user picks it)."""
    from friday import themes
    accent = q.get("accent", "")
    palette = themes.palette(q.get("name", themes.DEFAULT), accent if themes.HEX.match(accent or "") else "")
    return {"theme": palette, "contrast": {k: round(v, 2) for k, v in themes.checks(palette).items()}}


@get("/api/themes")
def theme_list(core: "Friday", q: dict) -> dict:
    """Every theme for the swatches (Phase 28), with its accent and particle style."""
    out = []
    for name, label in themes.LABELS.items():
        if name == "custom":
            continue
        pal = themes.palette(name)
        out.append({"name": name, "label": label, "accent": pal["accent"], "particles": pal["style"]["particles"]})
    return {"themes": out, "default": themes.DEFAULT}


@post("/api/orb/preset")
def orb_preset(core: "Friday", body: dict) -> dict:
    from friday import orb_look
    try:
        if body.get("save"):
            orb_look.save_preset(core, str(body["save"]))
        elif body.get("load"):
            orb_look.load_preset(core, str(body["load"]))
        elif body.get("delete"):
            from friday import prefs
            presets = dict(core.settings.get("orb.presets", {}) or {})
            presets.pop(str(body["delete"]), None)
            prefs.set_pref(core, "orb.presets", presets)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "presets": sorted((core.settings.get("orb.presets", {}) or {}).keys())}


@post("/api/prefs/undo")
def undo_pref(core: "Friday", body: dict) -> dict:
    """Phase 35: undo the last settings / theme change."""
    last = prefs.undo(core)
    return {"ok": bool(last), "key": last["key"] if last else "", "left": len(core.state.get("prefs_history") or [])}
