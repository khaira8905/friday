"""Confirmation broker: confirm-tier actions block here until the user decides.

Any channel (chat panel, terminal, Telegram) can resolve a pending request. The kill switch rejects all.
"""
from __future__ import annotations

import itertools
import threading
import time
from dataclasses import dataclass, field
from typing import Callable


@dataclass
class Pending:
    id: str
    tool: str
    title: str
    payload: dict
    args: dict
    origin: str
    channel: str
    created: float = field(default_factory=time.time)
    event: threading.Event = field(default_factory=threading.Event)
    decision: str = ""
    new_args: dict | None = None

    def public(self) -> dict:
        return {"id": self.id, "tool": self.tool, "title": self.title, "payload": self.payload,
                "args": self.args, "origin": self.origin, "channel": self.channel, "created": self.created}


class Broker:
    def __init__(self):
        self._pending: dict[str, Pending] = {}
        self._lock = threading.Lock()
        self._ids = itertools.count(1)
        self.listeners: list[Callable[[str, dict], None]] = []

    def request(self, tool: str, title: str, payload: dict, args: dict, origin: str = "",
                channel: str = "", timeout: float | None = None) -> tuple[str, dict]:
        """Block until approved / edited / rejected. Returns (decision, args_to_use)."""
        p = Pending(id=f"c{next(self._ids)}", tool=tool, title=title, payload=payload,
                    args=dict(args), origin=origin, channel=channel)
        with self._lock:
            self._pending[p.id] = p
        self._emit("new", p.public())
        try:
            if not p.event.wait(timeout):
                p.decision = "timeout"
        finally:
            with self._lock:
                self._pending.pop(p.id, None)
            self._emit("done", {"id": p.id, "decision": p.decision})
        if p.decision == "edit" and p.new_args is not None:
            return "edit", p.new_args
        return p.decision, p.args

    def resolve(self, pid: str, decision: str, new_args: dict | None = None) -> bool:
        if decision not in ("approve", "reject", "edit"):
            raise ValueError(decision)
        with self._lock:
            p = self._pending.get(pid)
        if not p or p.event.is_set():
            return False
        p.decision = decision
        p.new_args = new_args
        p.event.set()
        return True

    def list(self) -> list[dict]:
        with self._lock:
            return [p.public() for p in self._pending.values()]

    def reject_all(self) -> int:
        with self._lock:
            items = list(self._pending.values())
        for p in items:
            if not p.event.is_set():
                p.decision = "reject"
                p.event.set()
        return len(items)

    def _emit(self, kind: str, data: dict) -> None:
        for fn in list(self.listeners):
            try:
                fn(kind, data)
            except Exception:
                pass
