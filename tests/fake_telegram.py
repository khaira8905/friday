"""A fake Telegram Bot API on 127.0.0.1 for tests: queue updates in, inspect what the bot sent out."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = "123456789:" + "A" * 35


class FakeTelegram:
    def __init__(self):
        self.updates: list[dict] = []
        self.calls: list[tuple[str, dict]] = []
        self.uploads: list[tuple[str, dict, bytes]] = []
        self._next = 1
        self._msg = 100
        self._lock = threading.Lock()
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                parts = self.path.strip("/").split("/")
                if len(parts) != 2 or parts[0] != f"bot{TOKEN}":
                    return self._send(401, {"ok": False, "error_code": 401, "description": "Unauthorized"})
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                ctype = self.headers.get("Content-Type", "")
                if ctype.startswith("multipart/form-data"):
                    fields, blob = fake._multipart(body, ctype.split("boundary=", 1)[1])
                    fake.uploads.append((parts[1], fields, blob))
                    params = fields
                else:
                    params = json.loads(body or b"{}")
                self._send(200, {"ok": True, "result": fake.handle(parts[1], params)})

            def _send(self, code, obj):
                data = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @staticmethod
    def _multipart(body: bytes, boundary: str) -> tuple[dict, bytes]:
        fields, blob = {}, b""
        for part in body.split(b"--" + boundary.encode()):
            if b"\r\n\r\n" not in part:
                continue
            head, data = part.split(b"\r\n\r\n", 1)
            data = data[:-2] if data.endswith(b"\r\n") else data
            name = head.split(b'name="', 1)[1].split(b'"', 1)[0].decode()
            if b"filename=" in head:
                blob = data
                fields["_filename"] = head.split(b'filename="', 1)[1].split(b'"', 1)[0].decode()
            else:
                fields[name] = data.decode()
        return fields, blob

    def handle(self, method: str, p: dict):
        with self._lock:
            self.calls.append((method, p))
            if method == "getMe":
                return {"id": 123456789, "is_bot": True, "username": "friday_test_bot"}
            if method == "getUpdates":
                off = p.get("offset") or 0
                return [u for u in self.updates if u["update_id"] >= off]
            if method in ("sendMessage", "sendPhoto", "sendDocument"):
                self._msg += 1
                return {"message_id": self._msg, "chat": {"id": p.get("chat_id")}}
            return True

    # ---- helpers for tests --------------------------------------------------------------------
    def push_text(self, text: str, user_id: int = 42, chat_type: str = "private", chat_id: int | None = None):
        with self._lock:
            uid = self._next
            self._next += 1
            self.updates.append({"update_id": uid, "message": {
                "message_id": 1000 + uid, "from": {"id": user_id, "first_name": "Test"},
                "chat": {"id": chat_id if chat_id is not None else user_id, "type": chat_type}, "text": text}})

    def push_button(self, data: str, user_id: int = 42):
        with self._lock:
            uid = self._next
            self._next += 1
            self.updates.append({"update_id": uid, "callback_query": {
                "id": f"cb{uid}", "from": {"id": user_id}, "data": data}})

    def sent(self, method: str = "sendMessage") -> list[dict]:
        return [p for m, p in self.calls if m == method]

    def texts(self) -> list[str]:
        return [p.get("text", "") for p in self.sent()]

    def close(self):
        self.httpd.shutdown()
