"""Minimal Gmail REST client (users/me only). Standard library: urllib + email.

`base` points at gmail.googleapis.com, or a fake server in tests. Bodies are plain text extracted from the
message (HTML stripped); callers wrap them as untrusted data.
"""
from __future__ import annotations

import base64
import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage
from email.utils import getaddresses
from typing import Any

from friday.gmail.oauth import GmailAuthError, TokenProvider

BASE = "https://gmail.googleapis.com"
ADDR_RX = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$")


class GmailError(Exception):
    pass


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unb64url(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def check_addresses(value: str) -> list[str]:
    addrs = [a for _, a in getaddresses([value or ""]) if a]
    bad = [a for a in addrs if not ADDR_RX.match(a)]
    if bad:
        raise GmailError("not an email address: " + ", ".join(bad))
    return addrs


def html_to_text(s: str) -> str:
    s = re.sub(r"(?is)<(script|style).*?</\1>", "", s)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", s)
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(s)).strip()


def body_text(payload: dict) -> str:
    """Prefer text/plain parts; fall back to HTML converted to text."""
    plain, rich = [], []

    def walk(p: dict) -> None:
        mime = p.get("mimeType", "")
        data = (p.get("body") or {}).get("data")
        if data and mime == "text/plain":
            plain.append(unb64url(data).decode("utf-8", "replace"))
        elif data and mime == "text/html":
            rich.append(html_to_text(unb64url(data).decode("utf-8", "replace")))
        for part in p.get("parts") or []:
            walk(part)
    walk(payload or {})
    return ("\n".join(plain) or "\n".join(rich)).strip()


def headers(msg: dict) -> dict:
    return {h["name"].lower(): h["value"] for h in (msg.get("payload") or {}).get("headers") or []}


def build_raw(to: str, subject: str, body: str, cc: str = "", reply: dict | None = None,
              attach: tuple[str, bytes, str] | None = None) -> str:
    """`attach` is (filename, bytes, mime type); only the voice-note tool passes it (audio Friday made itself)."""
    m = EmailMessage()
    m["To"] = to
    if cc:
        m["Cc"] = cc
    m["Subject"] = subject
    if reply:
        mid = reply.get("message-id", "")
        if mid:
            m["In-Reply-To"] = mid
            m["References"] = (reply.get("references", "") + " " + mid).strip()
    m.set_content(body)
    if attach:
        name, data, mime = attach
        maintype, _, subtype = mime.partition("/")
        m.add_attachment(data, maintype=maintype, subtype=subtype or "octet-stream", filename=name)
    return b64url(m.as_bytes())


class GmailAPI:
    def __init__(self, tokens: TokenProvider, base: str = BASE):
        self.tokens = tokens
        self.base = base.rstrip("/")

    def _req(self, method: str, path: str, query: dict | None = None, body: Any = None, retry: bool = True) -> Any:
        url = f"{self.base}/gmail/v1/users/me/{path}"
        if query:
            url += "?" + urllib.parse.urlencode(query, doseq=True)
        try:
            token = self.tokens.token()
        except GmailAuthError as e:
            raise GmailError(str(e)) from None
        req = urllib.request.Request(url, method=method,
                                     data=None if body is None else json.dumps(body).encode("utf-8"),
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            if e.code == 401 and retry:
                self.tokens.forget()
                return self._req(method, path, query, body, retry=False)
            try:
                msg = json.loads(e.read().decode("utf-8", "replace"))["error"]["message"]
            except Exception:  # noqa: BLE001
                msg = str(e.reason)
            raise GmailError(f"Gmail error {e.code}: {msg}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise GmailError(f"Gmail not reachable: {e}") from None

    # ---- reading --------------------------------------------------------------------------------------
    def profile(self) -> dict:
        return self._req("GET", "profile")

    def search(self, q: str, max_results: int = 10, label: str | None = None) -> list[dict]:
        query = {"q": q, "maxResults": max(1, min(int(max_results), 50))}
        if label:
            query["labelIds"] = label
        ids = [m["id"] for m in self._req("GET", "messages", query).get("messages") or []]
        return [self.message(i, "metadata") for i in ids]

    def message(self, mid: str, fmt: str = "full") -> dict:
        q = {"format": fmt}
        if fmt == "metadata":
            q["metadataHeaders"] = ["From", "To", "Subject", "Date"]
        return self._req("GET", f"messages/{urllib.parse.quote(mid)}", q)

    def thread(self, tid: str) -> dict:
        return self._req("GET", f"threads/{urllib.parse.quote(tid)}", {"format": "full"})

    def label_info(self, label: str) -> dict:
        return self._req("GET", f"labels/{urllib.parse.quote(label)}")

    def labels(self) -> list[dict]:
        return self._req("GET", "labels").get("labels") or []

    # ---- changes ---------------------------------------------------------------------------------------
    def send(self, raw: str, thread_id: str | None = None) -> dict:
        return self._req("POST", "messages/send", body={"raw": raw, **({"threadId": thread_id} if thread_id else {})})

    def draft(self, raw: str, thread_id: str | None = None) -> dict:
        msg = {"raw": raw, **({"threadId": thread_id} if thread_id else {})}
        return self._req("POST", "drafts", body={"message": msg})

    def modify(self, ids: list[str], add: list[str] = (), remove: list[str] = ()) -> None:
        self._req("POST", "messages/batchModify",
                  body={"ids": list(ids), "addLabelIds": list(add), "removeLabelIds": list(remove)})

    def trash(self, mid: str) -> None:
        self._req("POST", f"messages/{urllib.parse.quote(mid)}/trash")

    def create_label(self, name: str) -> dict:
        return self._req("POST", "labels", body={"name": name, "labelListVisibility": "labelShow",
                                                 "messageListVisibility": "show"})
