"""Small persistent runtime state (data/state.json): active brain, Telegram offset, etc.

Re-read when the file changes on disk, so a laptop-side command (e.g. `python -m friday.telegram unlock`)
takes effect in a running Friday instead of being overwritten by it.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any


class State:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._mtime = -1.0
        self._data: dict = {}
        self._refresh()

    def _refresh(self) -> None:
        try:
            m = os.path.getmtime(self.path)
        except OSError:
            return
        if m != self._mtime:
            try:
                self._data = json.loads(self.path.read_text(encoding="utf-8"))
                self._mtime = m
            except (OSError, json.JSONDecodeError):
                pass

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            self._refresh()
            return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self._refresh()
            self._data[key] = value
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, indent=1), encoding="utf-8")
            tmp.replace(self.path)
            self._mtime = os.path.getmtime(self.path)
