"""Loads config/policy.yaml read-only and answers permission questions.

Nothing in Friday writes the policy. The file is re-read when its mtime changes, so the user's
edits apply without a restart.
"""
from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from types import MappingProxyType
from typing import Any

import yaml

TIERS = ("auto", "confirm", "never")


GUARDED_FILES = {"soul.md", "heartbeat.md"}     # in FridayData: read by Friday, written only by the user
GUARDED_DIRS = {"skills"}

class PolicyDenied(Exception):
    """The policy forbids this action."""


def tier_max(a: str, b: str) -> str:
    return a if TIERS.index(a) >= TIERS.index(b) else b


def _freeze(x: Any) -> Any:
    if isinstance(x, dict):
        return MappingProxyType({k: _freeze(v) for k, v in x.items()})
    if isinstance(x, list):
        return tuple(_freeze(v) for v in x)
    return x


def norm(path: str | os.PathLike) -> str:
    """Absolute, junction/symlink-resolved, case-folded path, for permission checks."""
    return os.path.normcase(resolve(path))


def resolve(path: str | os.PathLike) -> str:
    """Like norm() but keeps the letter case, for the actual file operation after the checks passed.
    Refuses paths that could dodge checks."""
    s = os.path.expandvars(os.path.expanduser(str(path))).strip().strip('"')
    if not s:
        raise PolicyDenied("empty path")
    if s.startswith(("\\\\", "//")):
        raise PolicyDenied("network and device paths are not allowed")
    if ":" in s[2:]:
        raise PolicyDenied("alternate data streams are not allowed")
    if not os.path.isabs(s):
        raise PolicyDenied("use a full path, for example C:\\Users\\you\\Downloads\\file.txt")
    real = os.path.normpath(os.path.realpath(s))
    if real.startswith("\\\\?\\"):
        real = real[4:]
    drive, rest = os.path.splitdrive(real)
    # Win32 silently drops trailing dots and spaces ("C:\Windows." == "C:\Windows").
    parts = [p.rstrip(" .") or p for p in rest.split("\\")]
    return drive + "\\".join(parts)


def _under(p: str, base: str) -> bool:
    return p == base or p.startswith(base.rstrip("\\") + "\\")


class Policy:
    def __init__(self, path: Path, folders: dict[str, Path]):
        self.path = Path(path)
        self.folders = {k: str(v) for k, v in folders.items()}
        self._lock = threading.Lock()
        self._mtime = 0.0
        self.reload()

    def reload(self) -> None:
        with open(self.path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        zones = raw.get("zones") or {}
        tiers: dict[str, str] = {}
        for tier in TIERS:
            for name in (raw.get("tiers") or {}).get(tier) or []:
                tiers[name] = tier_max(tiers.get(name, "auto"), tier)
        with self._lock:
            self._mtime = os.path.getmtime(self.path)
            self.read_zones = [self._zone(z) for z in zones.get("read") or []]
            self.write_zones = [self._zone(z) for z in zones.get("write") or []]
            self.prompt_zones = [self._zone(z) for z in zones.get("prompt_ok") or []]
            self.deny_zones = [self._zone(z) for z in zones.get("deny") or []]
            self.deny_patterns = [re.compile(p, re.I) for p in zones.get("deny_name_patterns") or []]
            self._tiers = tiers
            self.raw = _freeze(raw)

    def maybe_reload(self) -> bool:
        try:
            if os.path.getmtime(self.path) != self._mtime:
                self.reload()
                return True
        except OSError:
            pass
        return False

    def _zone(self, template: str) -> str:
        return norm(template.format(**self.folders))

    # ---- lookups -------------------------------------------------------------------------
    def section(self, name: str, default: Any = None) -> Any:
        value = self.raw.get(name)
        return default if value is None else value

    def tool_tier(self, tool: str) -> str:
        return self._tiers.get(tool, "never")

    def denied_reason(self, p: str) -> str | None:
        for d in self.deny_zones:
            if _under(p, d):
                return "that location is protected (deny zone)"
        for part in Path(p).parts[1:]:
            for rx in self.deny_patterns:
                if rx.search(part):
                    return f"'{part}' looks like a sensitive file or folder (deny zone)"
        return None

    def in_zones(self, p: str, zones: list[str]) -> bool:
        return any(_under(p, z) for z in zones)

    def check_read(self, path: str | os.PathLike) -> str:
        p = norm(path)
        reason = self.denied_reason(p)
        if reason:
            raise PolicyDenied(reason)
        if not self.in_zones(p, self.read_zones + self.write_zones):
            raise PolicyDenied(f"{path} is outside Friday's read zones")
        return p

    def check_write(self, path: str | os.PathLike) -> str:
        p = norm(path)
        reason = self.denied_reason(p)
        if reason:
            raise PolicyDenied(reason)
        if not self.in_zones(p, self.write_zones):
            raise PolicyDenied(f"{path} is outside Friday's write zones ({', '.join(self.write_zones)})")
        data = self.folders.get("FridayData")
        if data and _under(p, norm(data)):                  # persona, heartbeat and skills: only the user edits them
            rel = Path(p).relative_to(norm(data)).parts
            if rel and (rel[0].lower() in GUARDED_FILES or rel[0].lower() in GUARDED_DIRS):
                raise PolicyDenied(f"{rel[0]} is edited only by you, in the panel")
        return p

    def prompt_ok(self, path: str | os.PathLike) -> bool:
        return self.in_zones(norm(path), self.prompt_zones)
