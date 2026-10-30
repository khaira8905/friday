"""Terminal chat with Friday, for testing:  .venv\\Scripts\\python -m friday.chat

Type a request. Confirmation requests appear inline; answer with /approve c1, /reject c1,
or /edit c1 {"text": "new text"}. Other commands: /kill /pause /resume /continue /usage /quit.
With --once "text", sends one message, waits for the reply, prints it and exits.
"""
from __future__ import annotations

import json
import sys
import threading
import time

from friday import server
from friday.core import Friday


def _print(line: str) -> None:
    sys.stdout.write("\r" + line + "\n")
    sys.stdout.flush()


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    core = Friday()
    server.start(core)
    replies: list[dict] = []
    got_reply = threading.Event()

    def on_message(msg: dict, voice: bool = False) -> None:
        if msg["role"] == "friday":
            _print(f"friday> {msg['text']}")
            replies.append(msg)
            got_reply.set()

    def on_pending(kind: str, data: dict) -> None:
        if kind != "new":
            return
        _print(f"\n*** Friday wants to: {data['title']}  [{data['id']}]")
        for k, v in data["payload"].items():
            _print(f"    {k}: {v}")
        _print(f"    -> /approve {data['id']}   /reject {data['id']}   /edit {data['id']} {{json args}}")

    core.on("message", on_message)
    core.on("pending", on_pending)

    if len(argv) >= 2 and argv[0] == "--once":
        core.submit(argv[1], "terminal")
        deadline = time.time() + 600
        while time.time() < deadline:
            if got_reply.wait(0.5) and core.current is None and core._queue.empty():
                break
        return 0 if replies else 1

    _print(f"Friday terminal chat. Brain: {core.brain_name}. {core.usage.summary()}  (/quit to exit)")
    while True:
        try:
            line = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            continue
        if line in ("/quit", "/exit"):
            break
        parts = line.split(maxsplit=2)
        if parts[0] in ("/approve", "/reject", "/edit") and len(parts) >= 2:
            decision = {"/approve": "approve", "/reject": "reject", "/edit": "edit"}[parts[0]]
            args = None
            if decision == "edit":
                pending = {p["id"]: p for p in core.broker.list()}.get(parts[1])
                try:
                    args = {**(pending["args"] if pending else {}), **json.loads(parts[2] if len(parts) > 2 else "{}")}
                except json.JSONDecodeError:
                    _print("edit needs JSON, e.g. /edit c1 {\"text\": \"new message\"}")
                    continue
            if not core.broker.resolve(parts[1], decision, args):
                _print(f"no pending request {parts[1]}")
            continue
        if parts[0] in ("/kill", "/pause", "/resume", "/continue", "/usage"):
            _print("friday> " + core.control(parts[0][1:]))
            continue
        core.submit(line, "terminal")
    core.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
