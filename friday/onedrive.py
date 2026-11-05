"""Which folders sync to OneDrive (2026-11-01, user request: Friday's own files must stay off the cloud).

OneDrive's root comes from the Windows known-folder API (FOLDERID_SkyDrive), never a hard-coded path. The OneDrive
client's own environment variables (OneDrive, OneDriveConsumer, OneDriveCommercial) are added as a fallback for
work/school accounts, whose root the known folder doesn't report. A folder is "in OneDrive" if it sits under one
of those roots (resolved, so junctions count).
"""
from __future__ import annotations

import os
from pathlib import Path

ONEDRIVE_ID = "A52BBA46-E9E1-435F-B3D9-28DAA648C0F6"     # FOLDERID_SkyDrive
ENV_VARS = ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")


def _known_root() -> Path | None:
    from friday.paths import known_folder_id
    try:
        return known_folder_id(ONEDRIVE_ID)
    except OSError:                                        # OneDrive not set up for this user
        return None


def roots(env: dict | None = None, known=_known_root) -> list[Path]:
    env = os.environ if env is None else env
    found = [known()] + [Path(env[v]) for v in ENV_VARS if env.get(v)]
    out: list[Path] = []
    for p in found:
        if p is None:
            continue
        r = _resolve(p)
        if r not in out:
            out.append(r)
    return out


def _resolve(p: Path) -> Path:
    try:
        return Path(os.path.realpath(p))
    except OSError:
        return Path(p)


def root_of(path: Path | str, onedrive_roots: list[Path]) -> Path | None:
    """The OneDrive root that `path` sits in, or None."""
    p = os.path.normcase(str(_resolve(Path(path))))
    for r in onedrive_roots:
        rs = os.path.normcase(str(r)).rstrip("\\/")
        if p == rs or p.startswith(rs + os.sep):
            return r
    return None


def check(write_zones: list[str], folders: dict[str, Path], onedrive_roots: list[Path]) -> tuple[str, str]:
    """Doctor line: WARN if any Friday write zone syncs to OneDrive; otherwise PASS, naming redirected folders."""
    names = {os.path.normcase(str(p)).rstrip("\\/"): n for n, p in folders.items()}
    bad = [f"{names[k]} ({z})" if (k := os.path.normcase(str(z)).rstrip("\\/")) in names else str(z)
           for z in write_zones if root_of(z, onedrive_roots)]
    if bad:
        return "WARN", ("these Friday write zones sync to OneDrive: " + "; ".join(bad)
                        + ". Move them out (policy.yaml zones, with your PIN).")
    redirected = sorted(n for n in ("Documents", "Desktop", "Downloads")
                        if n in folders and root_of(folders[n], onedrive_roots))
    if not onedrive_roots:
        return "PASS", "OneDrive isn't set up; no Friday write zone syncs to the cloud"
    note = f" ({', '.join(redirected)} redirected to OneDrive)" if redirected else ""
    return "PASS", "no Friday write zone is inside OneDrive" + note
