"""One "send message" across WhatsApp, Telegram and Gmail (Phase 18), plus contacts.

send_message is a router: it finds the contact, picks the channel the user named (or the only one the contact
has; otherwise it asks), and hands over to send_whatsapp / telegram_send / gmail_send through the gate. Those
are confirm-tier and show the exact text, and send_whatsapp keeps its daily limit. Email never goes through
Gemini. add_contact always asks first.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from friday.contacts import FIELDS, clean, contacts
from friday.tools.base import S, Assessment, ToolError, call_origin, tool

if TYPE_CHECKING:
    from friday.core import Friday

CHANNELS = {"whatsapp": "whatsapp", "wa": "whatsapp", "telegram": "telegram", "tg": "telegram",
            "email": "email", "mail": "email", "gmail": "email", "e-mail": "email"}


def _contact(core: "Friday", who: str) -> dict:
    c, near = contacts(core).find(who or "")
    if c:
        return c
    hint = f" Did you mean: {', '.join(near)}?" if near else ""
    raise ToolError(f"'{who}' isn't in your contacts.{hint} Add them in the panel's Contacts tab, or say 'add contact' with their name and I'll ask you to confirm.")


def _channel(core: "Friday", c: dict, wanted: str) -> str:
    have = contacts(core).channels(c)
    if wanted:
        ch = CHANNELS.get(wanted.lower().strip())
        if not ch:
            raise ToolError("channel must be whatsapp, telegram or email")
        if ch not in have:
            raise ToolError(f"{c['name']} has no {ch} saved. Saved: {', '.join(have) or 'nothing'}.")
        return ch
    if len(have) == 1:
        return have[0]
    if not have:
        raise ToolError(f"{c['name']} has no WhatsApp, Telegram or email saved.")
    raise ToolError(f"Which channel for {c['name']}: {', '.join(have)}? Ask the user.")


@tool("send_message", "Send a message to a contact. channel: whatsapp, telegram or email (use the one the user named; "
      "if they didn't and the contact has several, ask). subject and account (e.g. academic) are for email. "
      "The user approves the exact text.",
      {"to": S, "text": S, "channel": S, "subject": S, "account": S}, ["to", "text"])
def send_message(args: dict, core: "Friday"):
    c = _contact(core, args["to"])
    ch = _channel(core, c, args.get("channel") or "")
    origin = call_origin.get() or "user"
    if ch == "email" and origin.startswith("brain:gemini"):
        raise ToolError("Email never goes through the Gemini brain. Switch to Claude or Local for email.")
    text = str(args["text"])
    if ch == "whatsapp":
        name, sub = "send_whatsapp", {"contact": c["whatsapp"], "text": text}
    elif ch == "telegram":
        name, sub = "telegram_send", {"contact": c["name"], "text": text}
    else:
        subject = (args.get("subject") or "").strip() or " ".join(text.split()[:8])[:80]
        name, sub = "gmail_send", {"to": c["email"], "subject": subject, "body": text}
        account = (args.get("account") or c.get("email_account") or "").strip()   # named, else the contact's
        if account:
            sub["account"] = account
    r = core.gate.call(name, sub, origin=origin)
    out = " ".join(x.get("text", "") for x in r["content"] if x.get("type") == "text")
    if not r["ok"]:
        raise ToolError(out)
    return f"[{ch}] {out}"


def _assess_tg(args: dict, core: "Friday") -> Assessment:
    c = _contact(core, args.get("contact") or "")
    if not c.get("telegram"):
        raise ToolError(f"{c['name']} has no Telegram handle saved")
    chat = (core.state.get("telegram_seen") or {}).get(c["telegram"].lower())
    if not chat:
        raise ToolError(f"Telegram only lets the bot write to people who messaged it first. Ask {c['name']} to send "
                        "your Friday bot any message once, then try again.")
    if "phone" not in core.services:
        raise ToolError("the Telegram bot isn't set up (run: python -m friday.telegram.setup)")
    return Assessment(tier="confirm", title=f"Send a Telegram message to {c['name']}",
                      payload={"To": f"{c['name']} ({c['telegram']})", "Message": str(args.get("text") or "")},
                      trust_key=c["name"], submit=True)


@tool("telegram_send", "Send a Telegram message from the Friday bot to a contact. Always asks first.",
      {"contact": S, "text": S}, ["contact", "text"], assess=_assess_tg)
def telegram_send(args: dict, core: "Friday"):
    c = _contact(core, args["contact"])
    chat = (core.state.get("telegram_seen") or {})[c["telegram"].lower()]
    core.services["phone"].api.send(int(chat), str(args["text"]))
    return f"Sent to {c['name']} on Telegram."


@tool("list_contacts", "List the user's saved contacts and their channels.", gemini=False)
def list_contacts(args: dict, core: "Friday"):
    items = contacts(core).all()
    return "\n".join(f"- {c['name']}" + (f" ({', '.join(c['nicknames'])})" if c.get("nicknames") else "") +
                     ": " + ", ".join(f"{k}={c[k]}" for k in ("whatsapp", "telegram", "email") if c.get(k))
                     for c in items) or "No contacts saved yet."


def _assess_add(args: dict, core: "Friday") -> Assessment:
    try:
        c = clean(args)
    except ValueError as e:
        raise ToolError(str(e)) from None
    if contacts(core).find(c["name"])[0]:
        raise ToolError(f"{c['name']} is already a contact (edit it in the panel)")
    return Assessment(tier="confirm", title=f"Add {c['name']} to your contacts",
                      payload={k: (", ".join(v) if isinstance(v, list) else v) for k, v in c.items() if v})


@tool("add_contact", "Add a contact (name, nicknames, whatsapp chat name, telegram @handle, email). Always asks first.",
      {f: S for f in FIELDS}, ["name"], assess=_assess_add, gemini=False)
def add_contact(args: dict, core: "Friday"):
    store = contacts(core)
    store.save_all(store.all() + [clean(args)])
    return f"Added {args['name']} to your contacts."
