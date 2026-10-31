"""IMAP/SMTP Gmail backend (Phase 21): the same interface as gmail.api.GmailAPI, using a Google app password.

Why: an app in Google's "Testing" status must sign in again every 7 days; an app password doesn't expire.
- The app password lives only in the vault (gmail_app_password_<label>); it is entered through a hidden prompt.
- IMAP (imap.gmail.com:993, TLS) with Gmail's extensions: X-GM-RAW (Gmail search syntax), X-GM-MSGID / X-GM-THRID
  (the same message/thread ids as the Gmail API, in hex) and X-GM-LABELS (labels).
- Trash = add Gmail's \\Trash label (Gmail empties it after 30 days). Friday never sets \\Deleted and never EXPUNGEs,
  so nothing is ever deleted permanently. SMTP (smtp.gmail.com:465, TLS) only sends.
Messages are returned in the Gmail API's shape so the tools (and their untrusted wrapping) don't change.
"""
from __future__ import annotations

import email
import email.policy
import imaplib
import re
import smtplib
import ssl
from email.utils import getaddresses
from typing import Callable

from friday.gmail.api import GmailError, b64url, html_to_text, unb64url

IMAP_HOST, SMTP_HOST = "imap.gmail.com", "smtp.gmail.com"
HEADERS = "FROM TO CC SUBJECT DATE MESSAGE-ID REFERENCES REPLY-TO"
META_RX = re.compile(rb"UID (\d+)|X-GM-MSGID (\d+)|X-GM-THRID (\d+)|FLAGS \(([^)]*)\)|X-GM-LABELS \(([^)]*)\)")
SYSTEM = {"INBOX": "\\Inbox", "STARRED": "\\Starred", "IMPORTANT": "\\Important", "SENT": "\\Sent", "TRASH": "\\Trash",
          "SPAM": "\\Spam", "DRAFT": "\\Draft"}


def _quote(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


class ImapGmail:
    def __init__(self, address: str, password: Callable[[], str | None],
                 imap_factory: Callable | None = None, smtp_factory: Callable | None = None):
        self.address = address
        self._password = password
        self._imap_factory = imap_factory or (lambda: imaplib.IMAP4_SSL(IMAP_HOST, 993,
                                                                         ssl_context=ssl.create_default_context()))
        self._smtp_factory = smtp_factory or (lambda: smtplib.SMTP_SSL(SMTP_HOST, 465,
                                                                        context=ssl.create_default_context(),
                                                                        timeout=30))

    # ---- connection ------------------------------------------------------------------------------------
    def _secret(self) -> str:
        pw = self._password()
        if not pw:
            raise GmailError("no app password stored for this account (run the setup with --imap)")
        return pw

    def _conn(self):
        try:
            c = self._imap_factory()
            c.login(self.address, self._secret())
            return c
        except imaplib.IMAP4.error as e:
            raise GmailError(f"Gmail IMAP sign-in failed ({e}); check the app password") from None
        except OSError as e:
            raise GmailError(f"Gmail IMAP not reachable: {e}") from None

    def _special(self, c, flag: str, default: str) -> str:
        typ, data = c.list()
        for line in data or []:
            line = line.decode("utf-8", "replace") if isinstance(line, bytes) else str(line)
            if flag in line:
                return line.rsplit(' "/" ', 1)[-1].strip().strip('"')
        return default

    def _all_mail(self, c) -> str:
        box = self._special(c, "\\All", "[Gmail]/All Mail")
        c.select(_quote(box), readonly=False)
        return box

    def _uids(self, c, criteria: list[str]) -> list[bytes]:
        typ, data = c.uid("SEARCH", *criteria)
        if typ != "OK":
            raise GmailError(f"Gmail IMAP search failed: {data}")
        return (data[0] or b"").split()

    def _uid_for(self, c, mid: str) -> bytes:
        uids = self._uids(c, ["X-GM-MSGID", str(int(mid, 16))])
        if not uids:
            raise GmailError(f"no message with id {mid}")
        return uids[0]

    def _fetch(self, c, uids: list[bytes], full: bool) -> list[dict]:
        if not uids:
            return []
        part = "BODY.PEEK[]" if full else f"BODY.PEEK[HEADER.FIELDS ({HEADERS})]"
        typ, data = c.uid("FETCH", b",".join(uids).decode(), f"(UID X-GM-MSGID X-GM-THRID FLAGS X-GM-LABELS {part})")
        out = []
        for item in data or []:
            if not isinstance(item, tuple):
                continue
            meta, raw = item[0], item[1]
            got = {"uid": "", "msgid": "0", "thrid": "0", "flags": b"", "labels": b""}
            for m in META_RX.finditer(meta):
                for key, val in zip(("uid", "msgid", "thrid", "flags", "labels"), m.groups()):
                    if val is not None:
                        got[key] = val.decode() if key in ("uid", "msgid", "thrid") else val
            out.append(self._to_api(got, raw))
        return out

    def _to_api(self, got: dict, raw: bytes) -> dict:
        msg = email.message_from_bytes(raw, policy=email.policy.default)
        headers = [{"name": k, "value": str(v)} for k, v in msg.items()]
        plain, rich = [], []
        for p in msg.walk() if msg.is_multipart() else [msg]:
            ctype = p.get_content_type()
            if ctype in ("text/plain", "text/html") and not p.get_filename():
                try:
                    text = p.get_content()
                except (LookupError, ValueError):
                    text = (p.get_payload(decode=True) or b"").decode("utf-8", "replace")
                (plain if ctype == "text/plain" else rich).append(str(text))
        body = "\n".join(plain) or html_to_text("\n".join(rich))
        labels = [] if b"\\Seen" in got["flags"] else ["UNREAD"]
        if b"\\Inbox" in got["labels"]:
            labels.append("INBOX")
        return {"id": format(int(got["msgid"]), "x"), "threadId": format(int(got["thrid"]), "x"), "labelIds": labels,
                "snippet": " ".join(body.split())[:160], "uid": got["uid"],
                "payload": {"mimeType": "text/plain", "headers": headers, "body": {"data": b64url(body.encode())}}}

    def _run(self, fn):
        c = self._conn()
        try:
            return fn(c)
        except imaplib.IMAP4.error as e:
            raise GmailError(f"Gmail IMAP error: {e}") from None
        finally:
            try:
                c.logout()
            except Exception:  # noqa: BLE001
                pass

    # ---- the GmailAPI interface ----------------------------------------------------------------------------
    def profile(self) -> dict:
        return {"emailAddress": self.address}

    def search(self, q: str, max_results: int = 10, label: str | None = None) -> list[dict]:
        query = q.strip()
        if label:
            query = ("in:inbox " if label == "INBOX" else f"label:{label} ") + query
        def go(c):
            self._all_mail(c)
            uids = self._uids(c, ["X-GM-RAW", _quote(query or "in:anywhere")])[-max(1, min(int(max_results), 50)):]
            return list(reversed(self._fetch(c, uids, full=False)))
        return self._run(go)

    def message(self, mid: str, fmt: str = "full") -> dict:
        def go(c):
            self._all_mail(c)
            return self._fetch(c, [self._uid_for(c, mid)], full=fmt == "full")[0]
        return self._run(go)

    def thread(self, tid: str) -> dict:
        def go(c):
            self._all_mail(c)
            return {"id": tid, "messages": self._fetch(c, self._uids(c, ["X-GM-THRID", str(int(tid, 16))]), True)}
        return self._run(go)

    def label_info(self, label: str) -> dict:
        def go(c):
            box = "INBOX" if label == "INBOX" else label
            typ, data = c.status(_quote(box), "(MESSAGES UNSEEN)")
            text = (data[0] or b"").decode() if data else ""
            total = re.search(r"MESSAGES (\d+)", text)
            unseen = re.search(r"UNSEEN (\d+)", text)
            return {"id": label, "name": label, "messagesTotal": int(total.group(1)) if total else 0,
                    "messagesUnread": int(unseen.group(1)) if unseen else 0}
        return self._run(go)

    def labels(self) -> list[dict]:
        def go(c):
            typ, data = c.list()
            names = [(l.decode() if isinstance(l, bytes) else l).rsplit(' "/" ', 1)[-1].strip().strip('"')
                     for l in data or []]
            return [{"id": n, "name": n} for n in names]
        return self._run(go)

    def create_label(self, name: str) -> dict:
        self._run(lambda c: c.create(_quote(name)))
        return {"id": name, "name": name}

    def modify(self, ids: list[str], add: list[str] = (), remove: list[str] = ()) -> None:
        def go(c):
            self._all_mail(c)
            for mid in ids:
                uid = self._uid_for(c, mid).decode()
                for names, sign in ((add, "+"), (remove, "-")):
                    if "UNREAD" in names:   # unread is the absence of \Seen
                        c.uid("STORE", uid, ("-" if sign == "+" else "+") + "FLAGS", "(\\Seen)")
                    labels = [SYSTEM.get(n, n) for n in names if n != "UNREAD"]
                    if labels:
                        c.uid("STORE", uid, sign + "X-GM-LABELS", "(" + " ".join(_quote(l) if " " in l else l
                                                                                 for l in labels) + ")")
        self._run(go)

    def trash(self, mid: str) -> None:
        """Moves to Gmail's Trash (30-day bin). Never \\Deleted + EXPUNGE: no permanent delete."""
        def go(c):
            self._all_mail(c)
            c.uid("STORE", self._uid_for(c, mid).decode(), "+X-GM-LABELS", "(\\Trash)")
        self._run(go)

    def draft(self, raw: str, thread_id: str | None = None) -> dict:
        msg = email.message_from_bytes(unb64url(raw), policy=email.policy.default)
        msg["From"] = self.address

        def go(c):
            box = self._special(c, "\\Drafts", "[Gmail]/Drafts")
            c.append(_quote(box), "(\\Draft)", None, msg.as_bytes())
            return {"id": "imap-draft"}
        return self._run(go)

    def send(self, raw: str, thread_id: str | None = None) -> dict:
        msg = email.message_from_bytes(unb64url(raw), policy=email.policy.default)
        del msg["From"]
        msg["From"] = self.address
        rcpts = [a for _, a in getaddresses([str(msg.get("To", "")), str(msg.get("Cc", ""))]) if a]
        try:
            with self._smtp_factory() as s:
                s.login(self.address, self._secret())
                s.send_message(msg, from_addr=self.address, to_addrs=rcpts)
        except smtplib.SMTPAuthenticationError:
            raise GmailError("Gmail SMTP sign-in failed; check the app password") from None
        except (smtplib.SMTPException, OSError) as e:
            raise GmailError(f"Gmail SMTP error: {e}") from None
        return {"id": "smtp"}
