"""Read-only access to config/friday.yaml (user-owned settings)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


class Settings:
    def __init__(self, path: Path):
        self.path = Path(path)
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                self._data = yaml.safe_load(f) or {}
        except FileNotFoundError:
            self._data = {}

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self._data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node
