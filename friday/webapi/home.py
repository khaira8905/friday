"""Home dashboard and Ctrl+K data (Phase 24): readouts, weather, notes, clipboard, apps, reminders."""
from __future__ import annotations

import os
import time
from datetime import datetime
from typing import TYPE_CHECKING

import psutil

from friday.webapi import get, post

if TYPE_CHECKING:
    from friday.core import Friday

_net = {"t": 0.0, "sent": 0, "recv": 0}


def _network() -> dict:
    io = psutil.net_io_counters()
    now = time.time()
    dt = max(0.5, now - _net["t"]) if _net["t"] else 0
    rate = {"up_kbps": round((io.bytes_sent - _net["sent"]) / dt / 1024, 1) if dt else 0.0,
            "down_kbps": round((io.bytes_recv - _net["recv"]) / dt / 1024, 1) if dt else 0.0}
    _net.update(t=now, sent=io.bytes_sent, recv=io.bytes_recv)
    up = any(s.isup for n, s in psutil.net_if_stats().items() if not n.lower().startswith(("loopback", "lo")))
    return {"online": up, **rate}


@get("/api/home")
def home(core: "Friday", q: dict) -> dict:
    from friday.features import desk, store
    vm, bat = psutil.virtual_memory(), psutil.sensors_battery()
    today = datetime.now().weekday()
    sched = []
    for s in core.schedules.load():
        if s.get("enabled", True):
            sched.append({"name": s["name"], "when": s["when"]})
    mail = []
    try:
        from friday.gmail import accounts
        for a in accounts.registry(core):
            mail.append({"label": a["label"], "email": a.get("email", ""), "backend": a.get("backend", "oauth")})
    except Exception:  # noqa: BLE001
        pass
    acts = [{"time": r["time"][11:16], "tool": r["tool"], "decision": r["decision"]} for r in core.audit.tail(5)][::-1]
    return {"now": datetime.now().strftime("%H:%M"), "date": datetime.now().strftime("%A %d %B %Y"),
            "weather": desk.weather(core), "battery": {"percent": round(bat.percent) if bat else None,
                                                      "charging": bool(bat and bat.power_plugged)},
            "ram": {"used_pct": vm.percent, "free_gb": round(vm.available / 2 ** 30, 1)},
            "cpu": psutil.cpu_percent(None), "network": _network(), "mail": mail, "weekday": today,
            "pending": len(core.broker.list()), "schedules": sched[:6], "actions": acts,
            "reminders": store.store(core).reminders()[:5], "briefing": core.state.get("briefing_text") or "",
            "heavy": desk.heavy_processes(3)}


@get("/api/quick")
def quick(core: "Friday", q: dict) -> dict:
    """Ctrl+K search: notes, clipboard history and apps matching the query."""
    from friday.features import store
    query = (q.get("q") or "").strip()
    clip = core.services.get("clipboard")
    return {"notes": store.store(core).notes(query, 8), "clipboard": (clip.search(query) if clip else [])[:8],
            "apps": _apps(query)[:8]}


def _apps(query: str) -> list[str]:
    from friday.tools.system import _start_menu_dirs
    names = set()
    for d in _start_menu_dirs():
        if d.is_dir():
            for _root, _dirs, files in os.walk(d):
                names.update(f[:-4] for f in files if f.lower().endswith(".lnk") and "uninstall" not in f.lower())
    q = query.lower()
    return sorted(n for n in names if q in n.lower()) if q else sorted(names)[:8]


@post("/api/clipboard/clear")
def clipboard_clear(core: "Friday", body: dict) -> dict:
    return {"ok": core.gate.call("clipboard_clear", {}, origin="user")["ok"]}


@get("/api/services")
def services(core: "Friday", q: dict) -> dict:
    """Phase 31: circuit-breaker status per external service, the offline queue and recent bus errors."""
    from friday import breaker, offline_queue
    return {"services": breaker.statuses(core), "queue": offline_queue.items(core),
            "bus_errors": [{"t": t, "topic": tp, "error": e} for t, tp, e, _ in list(core.bus.errors)[-10:]]}


@get("/api/search")
def global_search(core: "Friday", q: dict) -> dict:
    """Phase 35: Ctrl+K search across chat, notes, memories, read-zone files, routines and settings."""
    from friday.search import search
    return search(core, q.get("q", ""))
