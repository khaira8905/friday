"""Fake Gmail IMAP and SMTP connections for tests (stand in for imaplib.IMAP4_SSL / smtplib.SMTP_SSL).

Implements the commands friday.gmail.imap uses: login, list, select, uid SEARCH (X-GM-RAW / X-GM-MSGID /
X-GM-THRID), uid FETCH, uid STORE (FLAGS / X-GM-LABELS), status, create, append, logout. Records everything, so tests
can prove which password was used and that nothing was ever expunged or flagged \\Deleted.
"""
from __future__ import annotations

import imaplib
from email.message import EmailMessage


class FakeMailbox:
    def __init__(self, address: str, password: str):
        self.address, self.password = address, password
        self.msgs: dict[int, dict] = {}          # uid -> {msgid, thrid, flags, labels, raw}
        self.logins: list[tuple[str, str]] = []
        self.commands: list[tuple] = []
        self.appended: list[tuple] = []
        self.sent: list[dict] = []
        self.created: list[str] = []

    def add(self, uid, msgid, thrid, frm, subject, body, labels=("\\Inbox",), seen=False, mid_header=None):
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = frm, self.address, subject
        m["Date"], m["Message-ID"] = "Sun, 1 Nov 2026 09:00:00 +0530", mid_header or f"<{msgid}@mail.example>"
        m.set_content(body)
        self.msgs[uid] = {"msgid": msgid, "thrid": thrid, "flags": {"\\Seen"} if seen else set(),
                          "labels": set(labels), "raw": m.as_bytes()}

    # factories handed to ImapGmail
    def imap(self):
        return _Imap(self)

    def smtp(self):
        return _Smtp(self)


class _Imap:
    def __init__(self, box: FakeMailbox):
        self.box = box

    def login(self, user, pw):
        self.box.logins.append((user, pw))
        if (user, pw) != (self.box.address, self.box.password):
            raise imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials")
        return "OK", [b"LOGIN completed"]

    def list(self):
        return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\All \\HasNoChildren) "/" "[Gmail]/All Mail"',
                      b'(\\Drafts \\HasNoChildren) "/" "[Gmail]/Drafts"', b'(\\HasNoChildren) "/" "Uni"']

    def select(self, box, readonly=False):
        self.box.commands.append(("SELECT", box))
        return "OK", [str(len(self.box.msgs)).encode()]

    def status(self, box, items):
        inbox = [m for m in self.box.msgs.values() if "\\Inbox" in m["labels"]]
        unseen = sum("\\Seen" not in m["flags"] for m in inbox)
        return "OK", [f'"INBOX" (MESSAGES {len(inbox)} UNSEEN {unseen})'.encode()]

    def create(self, name):
        self.box.created.append(name)
        return "OK", [b""]

    def append(self, box, flags, date, raw):
        self.box.appended.append((box, flags, raw))
        return "OK", [b""]

    def logout(self):
        return "BYE", [b""]

    def uid(self, cmd, *args):
        self.box.commands.append((cmd,) + args)
        if cmd == "SEARCH":
            key, val = args[0], args[1].strip('"')
            if key == "X-GM-MSGID":
                hits = [u for u, m in self.box.msgs.items() if str(m["msgid"]) == val]
            elif key == "X-GM-THRID":
                hits = [u for u, m in self.box.msgs.items() if str(m["thrid"]) == val]
            else:
                words = [w for w in val.lower().split() if w not in ("in:anywhere",)]
                hits = []
                for u, m in sorted(self.box.msgs.items()):
                    text = m["raw"].decode().lower()
                    if "in:inbox" in words and "\\Inbox" not in m["labels"]:
                        continue
                    if all(w in text for w in words if w != "in:inbox"):
                        hits.append(u)
            return "OK", [" ".join(str(u) for u in hits).encode()]
        if cmd == "FETCH":
            out = []
            for u in args[0].split(","):
                m = self.box.msgs[int(u)]
                meta = (f"1 (UID {u} X-GM-MSGID {m['msgid']} X-GM-THRID {m['thrid']} "
                        f"FLAGS ({' '.join(sorted(m['flags']))}) X-GM-LABELS ({' '.join(sorted(m['labels']))}) "
                        f"BODY[] {{{len(m['raw'])}}}").encode()
                out += [(meta, m["raw"]), b")"]
            return "OK", out
        if cmd == "STORE":
            uid, op, items = args
            m = self.box.msgs[int(uid)]
            vals = set(items.strip("()").replace('"', "").split())
            target = m["flags"] if op.endswith("FLAGS") and "X-GM" not in op else m["labels"]
            (target.update if op.startswith("+") else target.difference_update)(vals)
            return "OK", [b""]
        raise AssertionError(f"unexpected IMAP command {cmd}")

    def expunge(self):   # Friday must never call this
        raise AssertionError("EXPUNGE called: that would delete mail permanently")


class _Smtp:
    def __init__(self, box: FakeMailbox):
        self.box = box
        self.user = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def login(self, user, pw):
        if (user, pw) != (self.box.address, self.box.password):
            import smtplib
            raise smtplib.SMTPAuthenticationError(535, b"bad credentials")
        self.user = user

    def send_message(self, msg, from_addr=None, to_addrs=None):
        self.box.sent.append({"from": from_addr, "to": list(to_addrs or []), "msg": msg})
