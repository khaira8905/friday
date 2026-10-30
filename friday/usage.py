"""Brain usage counter: calls per day per model (data/usage.json)."""
from __future__ import annotations

import json
import threading
from datetime import date, timedelta
from pathlib import Path


class Usage:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        try:
            self._data: dict[str, dict[str, int]] = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            self._data = {}

    def add(self, model: str) -> int:
        today = date.today().isoformat()
        with self._lock:
            day = self._data.setdefault(today, {})
            day[model] = day.get(model, 0) + 1
            cutoff = (date.today() - timedelta(days=30)).isoformat()
            self._data = {k: v for k, v in self._data.items() if k >= cutoff}
            self.path.write_text(json.dumps(self._data, indent=1), encoding="utf-8")
            return day[model]

    def today(self) -> dict[str, int]:
        with self._lock:
            return dict(self._data.get(date.today().isoformat(), {}))

    def day(self, d) -> dict[str, int]:
        with self._lock:
            return dict(self._data.get(d.isoformat(), {}))

    def summary(self) -> str:
        t = self.today()
        if not t:
            return "No brain calls today."
        return "Today: " + ", ".join(f"{m} {n}" for m, n in sorted(t.items()))
