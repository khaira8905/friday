"""Task engine pieces (Phase 25): a priority queue with cancellation, and a journal of unfinished tasks.

Priorities: 1 = control/urgent, 3 = the user's own requests (desktop/terminal/phone), 6 = schedules/routines.
The journal (data/tasks.json) records queued and running tasks; after a crash or restart, tasks that were running are
marked failed (and the user is told why), and tasks still queued are resumed.
"""
from __future__ import annotations

import itertools
import json
import queue
import threading
import time
from pathlib import Path

PRIORITY = {"desktop": 3, "terminal": 3, "phone": 3, "schedule": 6, "routine": 6}


class TaskQueue:
    """PriorityQueue that hands back tasks (lowest priority number first, then first-in-first-out)."""

    def __init__(self):
        self._q: queue.PriorityQueue = queue.PriorityQueue()
        self._seq = itertools.count()
        self.cancelled: set[str] = set()

    def put(self, task) -> None:
        prio = getattr(task, "priority", None) or PRIORITY.get(getattr(task, "channel", ""), 5)
        self._q.put((prio, next(self._seq), task))

    def get(self, block: bool = True, timeout: float | None = None):
        while True:
            _, _, task = self._q.get(block, timeout)
            if task.id in self.cancelled:
                self.cancelled.discard(task.id)
                continue
            return task

    def get_nowait(self):
        return self.get(block=False)

    def empty(self) -> bool:
        return self._q.empty()

    def qsize(self) -> int:
        return self._q.qsize()

    def snapshot(self) -> list:
        with self._q.mutex:
            return [t for _, _, t in sorted(self._q.queue) if t.id not in self.cancelled]


class Journal:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def _save(self, data: dict) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def mark(self, task, status: str) -> None:
        with self._lock:
            data = self._load()
            if status == "done":
                data.pop(task.id, None)
            else:
                data[task.id] = {"text": task.text[:500], "channel": task.channel, "status": status, "t": time.time(),
                                 "flags": {k: v for k, v in task.flags.items() if isinstance(v, (str, int, bool))}}
            self._save(data)

    def recover(self) -> tuple[list[dict], list[dict]]:
        """(were running -> now failed, were queued -> resume). Clears the journal."""
        with self._lock:
            data = self._load()
            self._save({})
        failed = [dict(v, id=k) for k, v in data.items() if v.get("status") == "running"]
        resume = [dict(v, id=k) for k, v in data.items() if v.get("status") == "queued"]
        return failed, resume
