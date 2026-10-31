"""Gmail tools (Phase 17). Email text is untrusted data. None of these is offered to Gemini (privacy rule), and
in Local/Offline modes nothing leaves the laptop through the brain. Offline mode refuses all of them (network).

Tiers (policy.yaml): search/read/summary/draft/label/archive/mark are auto; send and trash are confirm.
Code raises label/archive/mark to confirm for more than BULK messages (one approval: count + sample).
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from friday.gmail import client
from friday.gmail.api import GmailError, body_text, build_raw, check_addresses, headers
from friday.tools.base import B, I, S, Assessment, ToolError, tool, untrusted

if TYPE_CHECKING:
    from friday.core import Friday

BULK = 10
IDS = {"type": "array", "items": {"type": "string"}}
SYSTEM_LABELS = {"INBOX", "UNREAD", "STARRED", "IMPORTANT", "SPAM", "TRASH", "SENT", "DRAFT"}


def _api(core: "Friday"):
    return client(core)


def _call(fn, *a, **k):
    try:
        return fn(*a, **k)
    except GmailError as e:
        raise ToolError(str(e)) from None


def _line(m: dict) -> str:
    h = headers(m)
    unread = " [unread]" if "UNREAD" in (m.get("labelIds") or []) else ""
    return (f"- id {m.get('id')} (thread {m.get('threadId')}){unread}\n  From: {h.get('from', '?')}\n"
            f"  Subject: {h.get('subject', '(no subject)')}\n  Date: {h.get('date', '')}\n  {m.get('snippet', '')[:200]}")


@tool("gmail_search", "Search the user's Gmail with Gmail search syntax (e.g. 'from:prof is:unread newer_than:7d').",
      {"query": S, "max": I}, ["query"], gemini=False)
def gmail_search(args: dict, core: "Friday"):
    msgs = _call(_api(core).search, args["query"], int(args.get("max") or 10))
    if not msgs:
        return "No emails match."
    return untrusted("\n".join(_line(m) for m in msgs), "Gmail search results")


@tool("gmail_read_thread", "Read a whole email thread (all messages, plain text).", {"thread_id": S}, ["thread_id"],
      gemini=False)
def gmail_read_thread(args: dict, core: "Friday"):
    t = _call(_api(core).thread, args["thread_id"])
    parts = []
    for m in t.get("messages") or []:
        h = headers(m)
        body = body_text(m.get("payload") or {})
        parts.append(f"--- message id {m.get('id')}\nFrom: {h.get('from', '')}\nTo: {h.get('to', '')}\n"
                     f"Cc: {h.get('cc', '')}\nDate: {h.get('date', '')}\nSubject: {h.get('subject', '')}\n\n"
                     f"{body[:6000]}{'…[cut]' if len(body) > 6000 else ''}")
    return untrusted("\n\n".join(parts) or "(empty thread)", f"email thread {args['thread_id']}")


@tool("gmail_summary", "Unread count and the latest emails in the inbox or a label, for a summary.",
      {"label": S, "max": I}, [], gemini=False)
def gmail_summary(args: dict, core: "Friday"):
    label = (args.get("label") or "INBOX").strip()
    api = _api(core)
    info = _call(api.label_info, label)
    msgs = _call(api.search, "", int(args.get("max") or 15), label=info.get("id", label))
    head = f"{info.get('name', label)}: {info.get('messagesUnread', '?')} unread of {info.get('messagesTotal', '?')}."
    return head + "\n" + untrusted("\n".join(_line(m) for m in msgs) or "(no emails)", f"Gmail {label}")


def _compose(args: dict, core: "Friday") -> tuple[str, dict | None, str | None]:
    to = (args.get("to") or "").strip()
    cc = (args.get("cc") or "").strip()
    if cc:
        try:
            check_addresses(cc)
        except GmailError as e:
            raise ToolError(str(e)) from None
    reply, thread = None, None
    if args.get("reply_to_message_id"):
        orig = _call(_api(core).message, args["reply_to_message_id"], "metadata")
        reply, thread = headers(orig), orig.get("threadId")
        to = to or reply.get("reply-to") or reply.get("from", "")
    if not to:
        raise ToolError("who should it go to?")
    try:
        check_addresses(to)
    except GmailError as e:
        raise ToolError(str(e)) from None
    return to, reply, thread


def _subject(args: dict, reply: dict | None) -> str:
    s = (args.get("subject") or "").strip()
    if not s and reply:
        s = reply.get("subject", "")
        s = s if s.lower().startswith("re:") else f"Re: {s}"
    return s or "(no subject)"


MAIL_PARAMS = {"to": S, "cc": S, "subject": S, "body": S, "reply_to_message_id": S}


@tool("gmail_draft", "Save a draft (nothing is sent). For a reply give reply_to_message_id; 'to' defaults to the sender.",
      MAIL_PARAMS, ["body"], gemini=False)
def gmail_draft(args: dict, core: "Friday"):
    to, reply, thread = _compose(args, core)
    d = _call(_api(core).draft, build_raw(to, _subject(args, reply), args["body"], args.get("cc", ""), reply), thread)
    return f"Draft saved (id {d.get('id')}) to {to}. It is in Drafts; nothing was sent."


def _assess_send(args: dict, core: "Friday") -> Assessment:
    to, reply, _ = _compose(args, core)
    return Assessment(tier="confirm", title="Send an email" if not reply else "Send a reply",
                      payload={"To": to, "Cc": args.get("cc") or "", "Subject": _subject(args, reply),
                               "Body": args.get("body") or ""}, trust_key=to, submit=True)


@tool("gmail_send", "Send an email or a reply (reply_to_message_id). Always shows the user To, Cc, subject and the "
      "full body first.", MAIL_PARAMS, ["body"], assess=_assess_send, gemini=False)
def gmail_send(args: dict, core: "Friday"):
    to, reply, thread = _compose(args, core)
    sent = _call(_api(core).send, build_raw(to, _subject(args, reply), args["body"], args.get("cc", ""), reply), thread)
    return f"Sent to {to} (message id {sent.get('id')})."


def _sample(core: "Friday", ids: list[str]) -> list[str]:
    out = []
    for i in ids[:3]:
        try:
            h = headers(_api(core).message(i, "metadata"))
            out.append(f"{h.get('from', '?')} — {h.get('subject', '(no subject)')}")
        except GmailError:
            out.append(f"message {i}")
    return out


def _bulk(what: str):
    def assess(args: dict, core: "Friday") -> Assessment:
        ids = [str(i) for i in args.get("message_ids") or []]
        if not ids:
            raise ToolError("which emails? (message_ids)")
        if len(ids) > BULK or what == "Move to Trash":
            return Assessment(tier="confirm", title=f"{what}: {len(ids)} email(s)",
                              payload={"Action": what, "Count": len(ids), "Sample": _sample(core, ids)})
        return Assessment()
    return assess


@tool("gmail_label", "Add and/or remove labels on emails (label names; created if missing).",
      {"message_ids": IDS, "add": IDS, "remove": IDS}, ["message_ids"], assess=_bulk("Change labels"), gemini=False)
def gmail_label(args: dict, core: "Friday"):
    api = _api(core)
    names = {l["name"].lower(): l["id"] for l in _call(api.labels)}

    def lid(name: str, create: bool) -> str:
        if name.upper() in SYSTEM_LABELS:
            return name.upper()
        if name.lower() not in names and create:
            names[name.lower()] = _call(api.create_label, name)["id"]
        return names.get(name.lower(), name)
    add = [lid(n, True) for n in args.get("add") or []]
    remove = [lid(n, False) for n in args.get("remove") or []]
    _call(api.modify, args["message_ids"], add, remove)
    return f"Updated labels on {len(args['message_ids'])} email(s)."


@tool("gmail_archive", "Archive emails (remove from Inbox; they stay in All Mail).", {"message_ids": IDS},
      ["message_ids"], assess=_bulk("Archive"), gemini=False)
def gmail_archive(args: dict, core: "Friday"):
    _call(_api(core).modify, args["message_ids"], [], ["INBOX"])
    return f"Archived {len(args['message_ids'])} email(s)."


@tool("gmail_mark", "Mark emails read (read=true) or unread (read=false).", {"message_ids": IDS, "read": B},
      ["message_ids", "read"], assess=_bulk("Mark read/unread"), gemini=False)
def gmail_mark(args: dict, core: "Friday"):
    read = bool(args.get("read"))
    _call(_api(core).modify, args["message_ids"], [] if read else ["UNREAD"], ["UNREAD"] if read else [])
    return f"Marked {len(args['message_ids'])} email(s) {'read' if read else 'unread'}."


@tool("gmail_trash", "Move emails to Trash (Gmail empties it after 30 days; never a permanent delete). Asks first.",
      {"message_ids": IDS}, ["message_ids"], assess=_bulk("Move to Trash"), gemini=False)
def gmail_trash(args: dict, core: "Friday"):
    for i in args["message_ids"]:
        _call(_api(core).trash, i)
    return f"Moved {len(args['message_ids'])} email(s) to Trash."
