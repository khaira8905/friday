"""A fake Google token endpoint + Gmail API (users/me) on 127.0.0.1, with an in-memory mailbox."""
from __future__ import annotations

import base64
import json
import threading
from email import message_from_bytes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


def b64(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


class FakeGmail:
    def __init__(self, refresh: str = "refresh-abc", address: str = "me@example.com"):
        self.refresh, self.address = refresh, address
        self.messages: dict[str, dict] = {}
        self.sent: list[dict] = []
        self.drafts: list[dict] = []
        self.trashed: list[str] = []
        self.labels = [{"id": "INBOX", "name": "INBOX"}, {"id": "UNREAD", "name": "UNREAD"},
                       {"id": "Label_1", "name": "Uni"}]
        self.token_calls = 0
        self.auth_seen: list[str] = []
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _json(self, obj, code=200):
                data = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _route(self, method):
                u = urlparse(self.path)
                q = parse_qs(u.query)
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if u.path == "/token":
                    fake.token_calls += 1
                    form = parse_qs(raw.decode())
                    if form.get("refresh_token") != [fake.refresh]:
                        return self._json({"error": "invalid_grant"}, 400)
                    return self._json({"access_token": f"access-{fake.token_calls}", "expires_in": 3600})
                fake.auth_seen.append(self.headers.get("Authorization", ""))
                if not self.headers.get("Authorization", "").startswith("Bearer access-"):
                    return self._json({"error": {"message": "unauthenticated"}}, 401)
                p = u.path.removeprefix("/gmail/v1/users/me/")
                body = json.loads(raw or b"{}")
                return self._json(fake.handle(method, p, q, body))

            def do_GET(self):
                self._route("GET")

            def do_POST(self):
                self._route("POST")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def add(self, mid, frm, subject, body, labels=("INBOX", "UNREAD"), thread=None, html=False):
        mime = "text/html" if html else "text/plain"
        self.messages[mid] = {
            "id": mid, "threadId": thread or f"t{mid}", "labelIds": list(labels), "snippet": body[:60],
            "payload": {"mimeType": "multipart/alternative", "headers": [
                {"name": "From", "value": frm}, {"name": "To", "value": "me@example.com"},
                {"name": "Subject", "value": subject}, {"name": "Date", "value": "Sun, 1 Nov 2026 09:00:00 +0530"},
                {"name": "Message-ID", "value": f"<{mid}@mail.example>"}],
                "parts": [{"mimeType": mime, "body": {"data": b64(body)}}]}}

    def handle(self, method, p, q, body):
        if p == "profile":
            return {"emailAddress": self.address}
        if p == "messages" and method == "GET":
            label = (q.get("labelIds") or [None])[0]
            query = (q.get("q") or [""])[0].lower()
            hits = [m for m in self.messages.values() if (not label or label in m["labelIds"]) and
                    (not query or query in json.dumps(m).lower() or (query == "is:unread" and "UNREAD" in m["labelIds"]))]
            return {"messages": [{"id": m["id"], "threadId": m["threadId"]} for m in hits]}
        if p.startswith("messages/") and p.count("/") == 1 and method == "GET":
            return self.messages[p.split("/")[1]]
        if p.startswith("threads/"):
            tid = p.split("/")[1]
            return {"id": tid, "messages": [m for m in self.messages.values() if m["threadId"] == tid]}
        if p.startswith("labels/"):
            lid = p.split("/")[1]
            ms = [m for m in self.messages.values() if lid in m["labelIds"]]
            return {"id": lid, "name": lid, "messagesTotal": len(ms),
                    "messagesUnread": sum("UNREAD" in m["labelIds"] for m in ms)}
        if p == "labels" and method == "GET":
            return {"labels": self.labels}
        if p == "labels":
            lab = {"id": f"Label_{len(self.labels)}", "name": body["name"]}
            self.labels.append(lab)
            return lab
        if p == "messages/send":
            msg = message_from_bytes(base64.urlsafe_b64decode(body["raw"] + "=="))
            self.sent.append({"msg": msg, "threadId": body.get("threadId")})
            return {"id": f"s{len(self.sent)}"}
        if p == "drafts":
            self.drafts.append(message_from_bytes(base64.urlsafe_b64decode(body["message"]["raw"] + "==")))
            return {"id": f"d{len(self.drafts)}"}
        if p == "messages/batchModify":
            for i in body["ids"]:
                m = self.messages[i]
                m["labelIds"] = [l for l in m["labelIds"] if l not in body["removeLabelIds"]] + body["addLabelIds"]
            return {}
        if p.endswith("/trash"):
            self.trashed.append(p.split("/")[1])
            return {}
        return {}

    def close(self):
        self.httpd.shutdown()
