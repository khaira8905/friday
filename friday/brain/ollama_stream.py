"""Streaming /api/chat for the local brain (split out of ollama.py in Phase 49; same behaviour)."""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request

from friday.brain.ollama import OllamaError


def stream(self, body: dict, task) -> dict:
    """POST /api/chat with stream=True; returns the final assistant message. Watches the kill switch."""
    out: dict = {"content": "", "tool_calls": []}
    err: list = []

    def go():
        req = urllib.request.Request(self.host + "/api/chat", data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                last = 0.0
                for raw in r:
                    if self.core.cancel_event.is_set():
                        return
                    chunk = json.loads(raw.decode("utf-8") or "{}")
                    if chunk.get("error"):
                        raise OllamaError(chunk["error"])
                    msg = chunk.get("message") or {}
                    out["content"] += msg.get("content") or ""
                    out["tool_calls"] += msg.get("tool_calls") or []
                    if out["content"] and time.time() - last > 0.15:
                        last = time.time()
                        self.core.emit("partial", task=task.id, text=out["content"])
                if out["content"]:
                    self.core.emit("partial", task=task.id, text=out["content"])   # final, unthrottled
        except urllib.error.HTTPError as e:
            err.append(OllamaError(f"Ollama error {e.code}: {e.read().decode('utf-8', 'replace')[:300]}"))
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, OllamaError) as e:
            err.append(e if isinstance(e, OllamaError) else OllamaError(f"Ollama not reachable: {e}"))

    t = threading.Thread(target=go, daemon=True, name="friday-ollama")
    t.start()
    while t.is_alive():
        t.join(0.2)
        if self.core.cancel_event.is_set():
            raise InterruptedError
    if err:
        raise err[0]
    return out
