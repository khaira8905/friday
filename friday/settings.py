"""Read-only access to config/friday.yaml (user-owned settings), with panel preferences layered on top.

`overlay` returns the prefs saved from the panel (data/state.json); only keys in prefs.ALLOWED are honoured,
so a pref can never stand in for anything else in friday.yaml.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import yaml


class Settings:
    def __init__(self, path: Path, overlay: Callable[[], dict] | None = None):
        self.path = Path(path)
        self._overlay = overlay
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                self._data = yaml.safe_load(f) or {}
        except (FileNotFoundError, yaml.YAMLError):   # broken friday.yaml: defaults (config_check explains)
            self._data = {}

    def get(self, dotted: str, default: Any = None) -> Any:
        if self._overlay is not None:
            from friday.prefs import ALLOWED
            prefs = self._overlay() or {}
            if dotted in ALLOWED and dotted in prefs:
                return prefs[dotted]
        node: Any = self._data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node
