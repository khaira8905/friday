"""Global search for Ctrl+K (Phase 35): chat history, notes, memories, files in the read zones (by name), routines and
settings. Local only. Files are found by name from a small index (refreshed every 5 minutes, depth- and size-limited),
and anything the policy denies (deny zones, secret-looking names) is never listed.
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday

SETTINGS = {  # what the user would type -> (label, tab)
    "theme": ("Theme and colours", "design"), "font": ("Fonts and typography", "design"),
    "radius": ("Corner radius and shape", "design"), "background": ("Panel background", "design"),
    "animation": ("Animation and effects", "design"), "orb": ("Orb editor", "settings"),
    "hotkey": ("Hotkeys", "settings"), "voice": ("Voice and speech", "settings"),
    "permission": ("Permissions (Auto / Ask / Off)", "permissions"), "focus": ("Focus, DND, Study, Sleep", "focus"),
    "amizone": ("Amizone attendance and alerts", "amizone"), "trusted": ("Trusted sites", "settings"),
    "routine": ("Routines and schedules", "routines"), "notification": ("Notification centre", "notifications"),
    "mail": ("Mail accounts", "mail"), "contact": ("Contacts", "messages"), "memory": ("Memories", "memory"),
    "backup": ("Backups", "settings"), "mode": ("Brain mode (Claude, Gemini, Local, Offline)", "mode"),
}
MAX_FILES, MAX_DEPTH, REFRESH = 4000, 4, 300
_index: dict = {"t": 0.0, "files": []}
_lock = threading.Lock()


def _file_index(core: "Friday") -> list[str]:
    with _lock:
        if time.time() - _index["t"] < REFRESH and _index["files"]:
            return _index["files"]
        out: list[str] = []
        for zone in core.policy.read_zones:
            base = Path(zone)
            if not base.is_dir():
                continue
            for root, dirs, files in os.walk(base):
                depth = Path(root).relative_to(base).parts
                if len(depth) >= MAX_DEPTH:
                    dirs[:] = []
                dirs[:] = [d for d in dirs if not d.startswith(".") and core.policy.denied_reason(os.path.join(root, d)) is None]
                for f in files:
                    p = os.path.join(root, f)
                    if core.policy.denied_reason(p) is None:
                        out.append(p)
                if len(out) >= MAX_FILES:
                    break
        _index.update(t=time.time(), files=out)
        return out


def search(core: "Friday", q: str, limit: int = 8) -> dict:
    q = (q or "").strip()
    if len(q) < 2:
        return {"chat": [], "notes": [], "memories": [], "files": [], "routines": [], "settings": []}
    low = q.lower()
    chat = [m for m in reversed(core.messages) if low in m["text"].lower()][:limit]
    from friday.features.store import store
    notes = store(core).notes(q, limit)
    mems = core.services["memory"].search(q, limit)
    files = [p for p in _file_index(core) if low in os.path.basename(p).lower()][:limit]
    from friday.routines import load_all
    routines = [{"name": r.name, "description": r.description} for r in load_all(core.paths.routines).values()
                if low in (r.name + " " + (r.description or "")).lower()][:limit]
    settings = [{"label": label, "tab": tab} for key, (label, tab) in SETTINGS.items()
                if low in key or low in label.lower()][:limit]
    return {"chat": [{"text": m["text"][:160], "role": m["role"]} for m in chat],
            "notes": [{"text": n["text"][:160]} for n in notes],
            "memories": [{"id": m["id"], "text": m["text"][:160]} for m in mems],
            "files": files, "routines": routines, "settings": settings}
