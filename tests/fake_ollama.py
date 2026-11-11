"""A fake Ollama server on 127.0.0.1: /api/tags, /api/ps, streaming /api/chat with scripted replies."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GB = 1024 ** 3


class FakeOllama:
    def __init__(self, models=None, loaded=()):
        from friday.brain.ollama import DEFAULT_MODEL
        self.models = models if models is not None else [{"name": DEFAULT_MODEL, "model": DEFAULT_MODEL,
                                                          "size": int(1.2 * GB)}]
        self.deleted: list[str] = []
        self.loaded = list(loaded)
        self.replies: list[dict] = []      # each: {"content": str} and/or {"tool_calls": [...]}
        self.chats: list[dict] = []
        fake = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _json(self, obj):
                data = json.dumps(obj).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path == "/api/tags":
                    return self._json({"models": fake.models})
                if self.path == "/api/version":
                    return self._json({"version": "fake"})
                if self.path == "/api/ps":
                    return self._json({"models": [{"name": n} for n in fake.loaded]})
                self.send_error(404)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if self.path == "/api/delete":            # Phase 37: Remove model
                    fake.deleted.append(body.get("model") or body.get("name"))
                    fake.models[:] = [m for m in fake.models if m["name"] != fake.deleted[-1]]
                    return self._json({})
                if self.path != "/api/chat":
                    return self.send_error(404)
                fake.chats.append(body)
                reply = fake.replies.pop(0) if fake.replies else {"content": "ok"}
                if reply.get("error"):
                    return self._json({"error": reply["error"]})
                if body["model"] not in fake.loaded:
                    fake.loaded.append(body["model"])
                text = reply.get("content", "")
                chunks = [text[i:i + 4] for i in range(0, len(text), 4)] or [""]
                lines = [{"message": {"role": "assistant", "content": c}, "done": False} for c in chunks]
                if reply.get("tool_calls"):
                    lines.append({"message": {"role": "assistant", "content": "", "tool_calls": reply["tool_calls"]},
                                  "done": False})
                lines.append({"message": {"role": "assistant", "content": ""}, "done": True})
                data = "".join(json.dumps(l) + "\n" for l in lines).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_DELETE = do_POST                               # Ollama's model removal is DELETE /api/delete

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
