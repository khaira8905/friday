"""Event bus (Phase 31): decouples the parts that produce events (Amizone sync, reminders, mail checks, schedules,
the tick) from the parts that deliver them (Windows notifications, Telegram, the orb, the panel).

core.on(topic, fn) / core.emit(topic, **data) use one Bus. A failing subscriber is isolated (the others still run)
and counted in `errors`; `recent` keeps the last events so tests and the doctor can see what happened.
"""
from __future__ import annotations

import threading
import time
import traceback
from collections import deque
from typing import Any, Callable

QUIET_TOPICS = {"tick", "state", "voice_level", "speech_word", "step", "message"}   # too chatty for `recent`


class Bus:
    def __init__(self, keep: int = 200):
        self._subs: dict[str, list[Callable[..., Any]]] = {}
        self._lock = threading.Lock()
        self.recent: deque = deque(maxlen=keep)
        self.errors: deque = deque(maxlen=50)

    def subscribe(self, topic: str, fn: Callable[..., Any]) -> Callable[[], None]:
        with self._lock:
            self._subs.setdefault(topic, []).append(fn)

        def unsubscribe() -> None:
            with self._lock:
                if fn in self._subs.get(topic, []):
                    self._subs[topic].remove(fn)
        return unsubscribe

    def publish(self, topic: str, **data: Any) -> int:
        """Calls every subscriber in order; returns how many succeeded."""
        if topic not in QUIET_TOPICS:
            self.recent.append((time.time(), topic, {k: v for k, v in data.items() if isinstance(v, (str, int, float))}))
        with self._lock:
            subs = list(self._subs.get(topic, []))
        ok = 0
        for fn in subs:
            try:
                fn(**data)
                ok += 1
            except Exception as e:  # noqa: BLE001 — a broken subscriber must not break Friday or the others
                self.errors.append((time.time(), topic, f"{type(e).__name__}: {e}",
                                    traceback.format_exc(limit=3)[-600:]))
        return ok

    def topics(self, topic: str) -> list[dict]:
        return [d for _, t, d in self.recent if t == topic]
