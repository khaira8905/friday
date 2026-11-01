"""Offline queue (Phase 31): messages and alerts created while Friday is offline go out when it's back.

- Alert copies for the phone ("phone" items) are simply sent later.
- Messages ("tool" items: send_whatsapp / telegram_send / gmail_send) are replayed through the gate with the original
  task's channel and flags, so every Phase 26 rule applies again at send time: a tainted task still asks, a new
  number still asks, Ask/Off settings and the hourly cap apply, and Auto messages get their Undo window.
- Items older than 24 hours are dropped (and the user is told), at most 50 items are kept.
Flushed on the core tick when Offline mode is off and the internet answers.
"""
from __future__ import annotations

import secrets
import socket
import threading
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday

MAX_ITEMS, MAX_AGE = 50, 24 * 3600
_flush_lock = threading.Lock()


def items(core: "Friday") -> list[dict]:
    return list(core.state.get("offline_queue") or [])


def add(core: "Friday", kind: str, payload: dict, task=None) -> str:
    q = items(core)
    item = {"id": secrets.token_hex(4), "kind": kind, "payload": payload, "t": time.time()}
    if task is not None:
        item["task"] = {"text": task.text[:300], "channel": task.channel,
                        "flags": {k: v for k, v in task.flags.items() if isinstance(v, (str, int, bool))}}
    core.state.set("offline_queue", (q + [item])[-MAX_ITEMS:])
    core.emit("state")
    return item["id"]


def online(timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection(("1.1.1.1", 443), timeout=timeout):
            return True
    except OSError:
        return False


def _replay_tool(core: "Friday", item: dict) -> bool:
    from friday.core import Task
    p, t = item["payload"], item.get("task") or {}
    task = Task(text=t.get("text", "queued message"), channel=t.get("channel", "desktop"),
                flags={**(t.get("flags") or {}), "queued": True})
    previous, core.current = core.current, task
    try:
        r = core.gate.call(p["name"], p.get("args") or {}, origin=p.get("origin") or "brain:claude",
                           channel=task.channel)
    finally:
        core.current = previous
    text = " ".join(c.get("text", "") for c in r["content"] if c.get("type") == "text")
    core.system_note("Queued message", text, kind="queue")
    return r["ok"] or "rejected" in text


def flush(core: "Friday", check=online) -> int:
    """Sends what can be sent; returns how many items left the queue."""
    from friday.modes import offline
    q = items(core)
    if not q or offline(core) or not _flush_lock.acquire(blocking=False):
        return 0
    try:
        if not check():
            return 0
        done = 0
        for item in q:
            keep = True
            if time.time() - item["t"] > MAX_AGE:
                core.notify("Friday", f"Dropped a queued {item['kind']} item older than 24 hours.")
                keep = False
            elif item["kind"] == "phone":
                from friday.notifier import send_phone
                remove(core, item["id"])                      # send_phone re-queues it if Telegram fails again
                send_phone(core, item["payload"]["text"])
                done += 1
                continue
            elif item["kind"] == "tool":
                remove(core, item["id"])
                _replay_tool(core, item)
                done += 1
                continue
            if not keep:
                remove(core, item["id"])
                done += 1
        return done
    finally:
        _flush_lock.release()


def remove(core: "Friday", item_id: str) -> None:
    core.state.set("offline_queue", [i for i in items(core) if i["id"] != item_id])


def tick(core: "Friday") -> None:
    if items(core):
        threading.Thread(target=flush, args=(core,), daemon=True, name="friday-offline-flush").start()
