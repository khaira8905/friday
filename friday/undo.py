"""Undo journal for file moves, renames and Recycle Bin actions (data/undo.jsonl)."""
from __future__ import annotations

import json
import os
import secrets
import shutil
import threading
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from friday import winshell
from friday.policy import norm

if TYPE_CHECKING:
    from friday.core import Friday


def describe(e: dict) -> str:
    if e["op"] == "recycle":
        return f"restore {e['src']} from the Recycle Bin"
    return f"move {e['dst']} back to {e['src']}"


class UndoJournal:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def record(self, op: str, src: str, dst: str = "") -> dict:
        e = {"id": "u" + secrets.token_hex(3), "time": datetime.now().astimezone().isoformat(timespec="seconds"),
             "op": op, "src": src, "dst": dst}
        with self._lock, open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
        return e

    def _mark(self, eid: str) -> None:
        with self._lock, open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"undo_of": eid}) + "\n")

    def pending(self) -> list[dict]:
        if not self.path.exists():
            return []
        entries, undone = [], set()
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if "undo_of" in rec:
                undone.add(rec["undo_of"])
            else:
                entries.append(rec)
        return [e for e in entries if e["id"] not in undone]

    def peek(self, count: int) -> list[dict]:
        return list(reversed(self.pending()))[:max(1, count)]

    def undo(self, count: int, core: "Friday") -> list[str]:
        done = []
        for e in self.peek(count):
            if core.policy.denied_reason(norm(e["src"])):
                done.append(f"Skipped {e['src']}: that location is now a deny zone.")
                continue
            try:
                if e["op"] == "recycle":
                    if os.path.exists(e["src"]):
                        raise OSError(f"{e['src']} already exists")
                    winshell.restore_from_recycle_bin(e["src"])
                else:
                    if not os.path.exists(e["dst"]):
                        raise OSError(f"{e['dst']} no longer exists")
                    if os.path.exists(e["src"]):
                        raise OSError(f"{e['src']} already exists")
                    os.makedirs(os.path.dirname(e["src"]), exist_ok=True)
                    shutil.move(e["dst"], e["src"])
                self._mark(e["id"])
                done.append("Undid: " + describe(e))
            except OSError as err:
                done.append(f"Could not {describe(e)}: {err}")
        return done or ["Nothing to undo."]
