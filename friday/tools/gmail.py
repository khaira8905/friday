"""Gmail tools (Phases 17 + 20). Email text is untrusted data. None of these is offered to Gemini (privacy rule), and
in Local/Offline modes nothing leaves the laptop through the brain. Offline mode refuses all of them (network).

Several accounts: every tool takes an optional `account` (label like "personal"/"academic", or its address).
Searches and summaries cover all accounts by default, each result tagged; ids come back as "label/id", so a reply,
label, archive or Trash acts in the mailbox that received the message. Sending defaults to the default account
(personal) unless an account is named; a reply always goes out from the receiving account.

Tiers (policy.yaml): search/read/summary/draft/label/archive/mark are auto; send and trash are confirm.
Code raises label/archive/mark to confirm for more than BULK messages (one approval: count + sample).
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from friday.gmail import accounts
from friday.gmail.accounts import AccountError
from friday.gmail.api import GmailError, body_text, build_raw, check_addresses, headers
from friday.tools.base import B, I, S, Assessment, ToolError, tool, untrusted

if TYPE_CHECKING:
    from friday.core import Friday

BULK = 10
IDS = {"type": "array", "items": {"type": "string"}}
ACCOUNT = {"type": "string", "description": "account label (e.g. personal, academic) or 'both'; optional"}
SYSTEM_LABELS = {"INBOX", "UNREAD", "STARRED", "IMPORTANT", "SPAM", "TRASH", "SENT", "DRAFT"}


def _call(fn, *a, **k):
    try:
        return fn(*a, **k)
    except (GmailError, AccountError) as e:
        raise ToolError(str(e)) from None


def _labels(core: "Friday", account, many: bool) -> list[str]:
    return _call(accounts.resolve, core, account, many)


def _split(core: "Friday", ref, account=None) -> tuple[str, str]:
    return _call(accounts.split_id, core, ref, account)


def _api(core: "Friday", label: str):
    return accounts.client(core, label)


def _line(label: str, m: dict) -> str:
    h = headers(m)
    unread = " [unread]" if "UNREAD" in (m.get("labelIds") or []) else ""
    return (f"- [{label}] id {label}/{m.get('id')} (thread {label}/{m.get('threadId')}){unread}\n"
            f"  From: {h.get('from', '?')}\n  Subject: {h.get('subject', '(no subject)')}\n"
            f"  Date: {h.get('date', '')}\n  {m.get('snippet', '')[:200]}")


@tool("gmail_search", "Search Gmail with Gmail search syntax (e.g. 'from:prof is:unread newer_than:7d'). Searches every "
      "connected account unless `account` is given; results are tagged with their account.",
      {"query": S, "max": I, "account": ACCOUNT}, ["query"], gemini=False)
def gmail_search(args: dict, core: "Friday"):
    out = []
    for label in _labels(core, args.get("account"), True):
        out += [_line(label, m) for m in _call(_api(core, label).search, args["query"], int(args.get("max") or 10))]
    return untrusted("\n".join(out), "Gmail search results") if out else "No emails match."


@tool("gmail_read_thread", "Read a whole email thread (all messages, plain text). thread_id as given by search "
      "(e.g. academic/18f2c...).", {"thread_id": S, "account": ACCOUNT}, ["thread_id"], gemini=False)
def gmail_read_thread(args: dict, core: "Friday"):
    label, tid = _split(core, args["thread_id"], args.get("account"))
    t = _call(_api(core, label).thread, tid)
    parts = []
    for m in t.get("messages") or []:
        h = headers(m)
        body = body_text(m.get("payload") or {})
        parts.append(f"--- message id {label}/{m.get('id')} (account {label})\nFrom: {h.get('from', '')}\n"
                     f"To: {h.get('to', '')}\nCc: {h.get('cc', '')}\nDate: {h.get('date', '')}\n"
                     f"Subject: {h.get('subject', '')}\n\n{body[:6000]}{'…[cut]' if len(body) > 6000 else ''}")
    return untrusted("\n\n".join(parts) or "(empty thread)", f"email thread {label}/{tid}")


@tool("gmail_summary", "Unread count and the latest emails in the inbox (or a label), per account, for a summary. "
      "All accounts unless `account` is given.", {"label": S, "max": I, "account": ACCOUNT}, [], gemini=False)
def gmail_summary(args: dict, core: "Friday"):
    box = (args.get("label") or "INBOX").strip()
    out = []
    for label in _labels(core, args.get("account"), True):
        api = _api(core, label)
        info = _call(api.label_info, box)
        msgs = _call(api.search, "", int(args.get("max") or 10), label=info.get("id", box))
        head = (f"[{label}] {accounts.email_of(core, label)} — {info.get('name', box)}: "
                f"{info.get('messagesUnread', '?')} unread of {info.get('messagesTotal', '?')}.")
        out.append(head + "\n" + untrusted("\n".join(_line(label, m) for m in msgs) or "(no emails)",
                                           f"Gmail {label} {box}"))
    return "\n\n".join(out)


def _compose(args: dict, core: "Friday") -> tuple[str, str, dict | None, str | None]:
    """(account label, To, original headers if a reply, thread id). A reply uses the receiving account."""
    to = (args.get("to") or "").strip()
    reply, thread = None, None
    if args.get("reply_to_message_id"):
        label, mid = _split(core, args["reply_to_message_id"], args.get("account"))
        orig = _call(_api(core, label).message, mid, "metadata")
        reply, thread = headers(orig), orig.get("threadId")
        to = to or reply.get("reply-to") or reply.get("from", "")
    else:
        label = _labels(core, args.get("account"), False)[0]
    if not to:
        raise ToolError("who should it go to?")
    for field in (to, (args.get("cc") or "").strip()):
        if field:
            try:
                check_addresses(field)
            except GmailError as e:
                raise ToolError(str(e)) from None
    return label, to, reply, thread


def _subject(args: dict, reply: dict | None) -> str:
    s = (args.get("subject") or "").strip()
    if not s and reply:
        s = reply.get("subject", "")
        s = s if s.lower().startswith("re:") else f"Re: {s}"
    return s or "(no subject)"


MAIL_PARAMS = {"to": S, "cc": S, "subject": S, "body": S, "reply_to_message_id": S, "account": ACCOUNT}


def _from(core: "Friday", label: str) -> str:
    return f"{accounts.email_of(core, label) or '(unknown address)'}  ({label})"


@tool("gmail_draft", "Save a draft (nothing is sent). For a reply give reply_to_message_id; it goes in the receiving "
      "account's Drafts and 'to' defaults to the sender.", MAIL_PARAMS, ["body"], gemini=False)
def gmail_draft(args: dict, core: "Friday"):
    label, to, reply, thread = _compose(args, core)
    raw = build_raw(to, _subject(args, reply), args["body"], args.get("cc", ""), reply)
    d = _call(_api(core, label).draft, raw, thread)
    return f"Draft saved in {_from(core, label)} (id {d.get('id')}) to {to}. Nothing was sent."


def _assess_send(args: dict, core: "Friday") -> Assessment:
    label, to, reply, _ = _compose(args, core)
    # "From" comes first; the panel shows it in large text so mail never leaves from the wrong account.
    return Assessment(tier="confirm", title="Send a reply" if reply else "Send an email",
                      payload={"From": _from(core, label), "To": to, "Cc": args.get("cc") or "",
                               "Subject": _subject(args, reply), "Body": args.get("body") or ""},
                      trust_key=to, submit=True)


@tool("gmail_send", "Send an email or a reply (reply_to_message_id; sent from the account that received it). Always "
      "shows the user From, To, Cc, subject and the full body first.", MAIL_PARAMS, ["body"],
      assess=_assess_send, gemini=False)
def gmail_send(args: dict, core: "Friday"):
    label, to, reply, thread = _compose(args, core)
    raw = build_raw(to, _subject(args, reply), args["body"], args.get("cc", ""), reply)
    sent = _call(_api(core, label).send, raw, thread)
    return f"Sent from {_from(core, label)} to {to} (message id {label}/{sent.get('id')})."


def _grouped(core: "Friday", args: dict) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    for ref in args.get("message_ids") or []:
        label, mid = _split(core, ref, args.get("account"))
        groups.setdefault(label, []).append(mid)
    if not groups:
        raise ToolError("which emails? (message_ids)")
    return groups


def _sample(core: "Friday", groups: dict[str, list[str]]) -> list[str]:
    out = []
    for label, ids in groups.items():
        for i in ids[:3 - len(out)]:
            try:
                h = headers(_api(core, label).message(i, "metadata"))
                out.append(f"[{label}] {h.get('from', '?')} — {h.get('subject', '(no subject)')}")
            except GmailError:
                out.append(f"[{label}] message {i}")
    return out


def _bulk(what: str):
    def assess(args: dict, core: "Friday") -> Assessment:
        groups = _grouped(core, args)
        n = sum(len(v) for v in groups.values())
        if n > BULK or what == "Move to Trash":
            return Assessment(tier="confirm", title=f"{what}: {n} email(s)",
                              payload={"Action": what, "Accounts": ", ".join(groups), "Count": n,
                                       "Sample": _sample(core, groups)})
        return Assessment()
    return assess


MOD_PARAMS = {"message_ids": IDS, "account": ACCOUNT}


@tool("gmail_label", "Add and/or remove labels on emails (label names; created if missing).",
      {**MOD_PARAMS, "add": IDS, "remove": IDS}, ["message_ids"], assess=_bulk("Change labels"), gemini=False)
def gmail_label(args: dict, core: "Friday"):
    for label, ids in _grouped(core, args).items():
        api = _api(core, label)
        names = {l["name"].lower(): l["id"] for l in _call(api.labels)}

        def lid(name: str, create: bool) -> str:
            if name.upper() in SYSTEM_LABELS:
                return name.upper()
            if name.lower() not in names and create:
                names[name.lower()] = _call(api.create_label, name)["id"]
            return names.get(name.lower(), name)
        _call(api.modify, ids, [lid(n, True) for n in args.get("add") or []],
              [lid(n, False) for n in args.get("remove") or []])
    return f"Updated labels on {len(args['message_ids'])} email(s)."


@tool("gmail_archive", "Archive emails (remove from Inbox; they stay in All Mail).", MOD_PARAMS, ["message_ids"],
      assess=_bulk("Archive"), gemini=False)
def gmail_archive(args: dict, core: "Friday"):
    for label, ids in _grouped(core, args).items():
        _call(_api(core, label).modify, ids, [], ["INBOX"])
    return f"Archived {len(args['message_ids'])} email(s)."


@tool("gmail_mark", "Mark emails read (read=true) or unread (read=false).", {**MOD_PARAMS, "read": B},
      ["message_ids", "read"], assess=_bulk("Mark read/unread"), gemini=False)
def gmail_mark(args: dict, core: "Friday"):
    read = bool(args.get("read"))
    for label, ids in _grouped(core, args).items():
        _call(_api(core, label).modify, ids, [] if read else ["UNREAD"], ["UNREAD"] if read else [])
    return f"Marked {len(args['message_ids'])} email(s) {'read' if read else 'unread'}."


@tool("gmail_trash", "Move emails to Trash (Gmail empties it after 30 days; never a permanent delete). Asks first.",
      MOD_PARAMS, ["message_ids"], assess=_bulk("Move to Trash"), gemini=False)
def gmail_trash(args: dict, core: "Friday"):
    for label, ids in _grouped(core, args).items():
        for i in ids:
            _call(_api(core, label).trash, i)
    return f"Moved {len(args['message_ids'])} email(s) to Trash."
