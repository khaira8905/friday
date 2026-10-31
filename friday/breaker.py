"""Circuit breakers (Phase 31), one per external service: amizone, gmail, telegram, ollama, claude, gemini.

After `threshold` failures in a row the service is paused ("open") for a cool-down (5 min, doubling up to 1 h) and
calls fail fast with a clear status instead of slowing everything down. After the cool-down one trial call is let
through ("half-open"): success closes the circuit, failure opens it again for longer. Only transient failures
(network, timeouts, 5xx, rate limits) should be recorded as failures; a refused permission is not a service problem.
"""
from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday

SERVICES = ("amizone", "gmail", "telegram", "ollama", "claude", "gemini")
TOOL_SERVICE = {"amizone_sync": "amizone", "telegram_send": "telegram"}
BASE_COOLDOWN, MAX_COOLDOWN = 300.0, 3600.0


class Breaker:
    def __init__(self, name: str, threshold: int = 3):
        self.name, self.threshold = name, threshold
        self.failures = 0
        self.opened_at = 0.0
        self.cooldown = BASE_COOLDOWN
        self.last_error = ""
        self._lock = threading.Lock()

    @property
    def state(self) -> str:
        if not self.opened_at:
            return "closed"
        return "half-open" if time.time() >= self.opened_at + self.cooldown else "open"

    def allow(self) -> bool:
        return self.state != "open"

    def record(self, ok: bool, error: str = "") -> None:
        with self._lock:
            if ok:
                self.failures, self.opened_at, self.cooldown, self.last_error = 0, 0.0, BASE_COOLDOWN, ""
                return
            self.failures += 1
            self.last_error = error[:200]
            if self.state == "half-open":                     # the trial failed: open again, for longer
                self.cooldown = min(self.cooldown * 2, MAX_COOLDOWN)
                self.opened_at = time.time()
            elif self.failures >= self.threshold and not self.opened_at:
                self.opened_at = time.time()

    def retry_in(self) -> int:
        return max(0, int(self.opened_at + self.cooldown - time.time())) if self.opened_at else 0

    def status(self) -> dict:
        return {"service": self.name, "state": self.state, "failures": self.failures, "retry_in": self.retry_in(),
                "last_error": self.last_error}

    def message(self) -> str:
        return (f"{self.name.title()} is paused for {max(1, self.retry_in() // 60)} min after repeated failures "
                f"({self.last_error or 'not reachable'}). Friday will try again then.")


def get(core: "Friday", name: str) -> Breaker:
    reg = core.services.setdefault("breakers", {})
    if name not in reg:
        reg[name] = Breaker(name)
    return reg[name]


def service_for(tool: str) -> str:
    if tool.startswith("gmail_"):
        return "gmail"
    return TOOL_SERVICE.get(tool, "")


def statuses(core: "Friday") -> list[dict]:
    return [get(core, s).status() for s in SERVICES]
