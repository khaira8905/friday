"""Backup and restore of Friday's data (Phase 25) — never secrets (those stay in Windows Credential Manager).

backup_create (auto) writes FridayData\\backups\\friday-YYYYMMDD-HHMMSS.zip with data/ (memory, contacts,
reminders, state, usage, undo journal; DPAPI files stay encrypted), routines/, schedules.yaml, trusted_domains.yaml
and a read-only copy of config/. backup_restore (confirm) puts data/, routines/, schedules and trusted domains back;
config/ is never restored automatically (the user owns it). The current data is backed up first.
"""
from __future__ import annotations

import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from friday.tools.base import S, Assessment, ToolError, tool

if TYPE_CHECKING:
    from friday.core import Friday

NAME_RX = re.compile(r"^friday-\d{8}-\d{6}\.zip$")
SKIP = {"memory.db-wal", "memory.db-shm", "state.tmp"}


def backups_dir(core: "Friday") -> Path:
    d = core.paths.backups
    d.mkdir(parents=True, exist_ok=True)
    return d


def create(core: "Friday") -> Path:
    root = core.paths.root
    target = backups_dir(core) / datetime.now().strftime("friday-%Y%m%d-%H%M%S.zip")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for sub in ("data", "routines"):
            for p in (root / sub).rglob("*"):
                if p.is_file() and p.name not in SKIP and not p.name.endswith(".tmp"):
                    z.write(p, p.relative_to(root).as_posix())
        for name in ("schedules.yaml", "trusted_domains.yaml"):
            if (root / name).exists():
                z.write(root / name, name)
        for p in (root / "config").glob("*.yaml"):
            z.write(p, "config-copy/" + p.name)       # for reference only; never restored automatically
        z.writestr("README.txt", "Friday backup. Secrets are not included (they live in Windows Credential Manager).\n")
    core.audit.log("backup_create", {"file": target.name}, "-", "auto", "backup written", origin="system")
    return target


def restore(core: "Friday", name: str) -> list[str]:
    if not NAME_RX.match(name or ""):
        raise ToolError("backup names look like friday-20261101-093000.zip")
    src = backups_dir(core) / name
    if not src.is_file():
        raise ToolError(f"no backup called {name}")
    root = core.paths.root.resolve()
    restored = []
    with zipfile.ZipFile(src) as z:
        for info in z.infolist():
            n = info.filename
            if not (n.startswith(("data/", "routines/")) or n in ("schedules.yaml", "trusted_domains.yaml")):
                continue
            dest = (root / n).resolve()
            if root not in dest.parents:                 # zip-slip guard
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(z.read(info))
            restored.append(n)
    return restored


def _assess_restore(args: dict, core: "Friday") -> Assessment:
    name = (args.get("name") or "").strip()
    if not NAME_RX.match(name) or not (backups_dir(core) / name).is_file():
        raise ToolError("no such backup (see backup_list)")
    return Assessment(tier="confirm", title="Restore Friday's data from a backup",
                      payload={"Backup": name, "Restores": "memory, contacts, reminders, routines, schedules, "
                                                            "trusted sites (current data is backed up first)",
                               "Not restored": "settings and permissions (config/), secrets"})


@tool("backup_create", "Back up Friday's data (not secrets) to FridayData\\backups (outside OneDrive).")
def backup_create(args: dict, core: "Friday"):
    return f"Backup saved: {create(core)}"


@tool("backup_list", "List Friday's backups.")
def backup_list(args: dict, core: "Friday"):
    files = sorted(backups_dir(core).glob("friday-*.zip"), reverse=True)
    return "\n".join(f"{p.name}  ({p.stat().st_size // 1024} KB)" for p in files[:20]) or "No backups yet."


@tool("backup_restore", "Restore Friday's data from a backup by name. Always asks first.", {"name": S}, ["name"],
      assess=_assess_restore)
def backup_restore(args: dict, core: "Friday"):
    safety = create(core)
    files = restore(core, args["name"].strip())
    return f"Restored {len(files)} files from {args['name']}. (Your previous data was saved as {safety.name}.) " \
           "Restart Friday to load everything."
