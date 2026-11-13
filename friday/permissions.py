"""Permissions the user controls (Phase 26): Auto / Ask / Off per action, with per-contact, per-account and per-site
overrides, kept in the `permissions:` block of config/policy.yaml (written only by the PIN-gated policy helper).

The rules that make "Auto" safe:
- Auto only skips the approval when the request comes straight from the user: their own words typed or spoken in the
  orb/panel/terminal, or their own Telegram messages. Schedules, routines and anything else Friday started never count.
- A task is "tainted" once content Friday *read* entered it: any tool result wrapped as untrusted data (web pages,
  emails, files, window text, OCR, memory search), a forwarded message, attachments, or a memory saved while reading
  such content. A tainted task always asks, whatever the setting, so text in an email can't make Friday act.
- At most `hourly_auto_cap` (30) auto messages per hour across all channels; after that everything asks until the
  user resets it in the Permissions tab.
- Never-tier actions, Gemini's privacy confirmations and the fixed rules below are not settings at all.
"""
from __future__ import annotations

import re
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday
    from friday.tools.base import Assessment

VALUES = ("auto", "ask", "off")
# key: (label, default). Order = order in the Permissions tab.
ACTIONS: dict[str, tuple[str, str]] = {
    "message_contact": ("Send a message to a saved contact (WhatsApp, Telegram, email)", "auto"),
    "message_new": ("Send a message to a new number or address", "ask"),
    "form_submit": ("Submit a form or click a submit/send button on a website", "ask"),
    "type_personal": ("Type personal details into a website", "ask"),
    "file_write": ("Create files and folders in Downloads\\Friday and FridayData", "auto"),
    "file_move": ("Move or rename files", "ask"),
    "recycle": ("Move files to the Recycle Bin", "ask"),
    "undo": ("Undo file actions", "ask"),
    "download": ("Download files and papers (into Downloads\\Friday)", "auto"),
    "new_site": ("Open a page on a website Friday hasn't used before", "ask"),
    "close_app": ("Close an app", "ask"),
    "desktop_type": ("Type into a desktop app", "ask"),
    "desktop_risky_click": ("Click send/submit/delete-style buttons in desktop apps", "ask"),
    "run_routine": ("Run a routine (Amizone feedback, quizzes and others)", "ask"),
    "schedules": ("Add or remove scheduled tasks", "ask"),
    "email_trash": ("Move emails to Trash", "ask"),
    "email_bulk": ("Label, archive or mark more than 10 emails at once", "ask"),
    "contact_add": ("Add a contact", "ask"),
    "memory_forget": ("Delete a memory", "ask"),
    "file_to_brain": ("Send a file's contents to the brain (outside FridayData)", "ask"),
    "file_to_phone": ("Send a file to your phone", "ask"),
    "vault_save": ("Save a secret from a page into the vault", "ask"),
    "backup_restore": ("Restore Friday's data from a backup", "ask"),
    "vision": ("Look at a window and click or type by sight (vision fallback, Claude only)", "ask"),   # Phase 44
}
MESSAGE_TOOLS = {"send_whatsapp", "telegram_send", "gmail_send", "send_voice_note"}
TOOL_ACTION = {
    "browser_submit": "form_submit", "browser_fill_form": "type_personal", "write_file": "file_write",
    "make_folder": "file_write", "move_file": "file_move", "rename_file": "file_move", "recycle_file": "recycle",
    "undo": "undo", "browser_download": "download", "research_download": "download", "close_app": "close_app",
    "desktop_type": "desktop_type", "run_routine": "run_routine", "schedule_add": "schedules",
    "schedule_remove": "schedules", "gmail_trash": "email_trash", "add_contact": "contact_add",
    "forget": "memory_forget", "send_file_to_phone": "file_to_phone",
    "vault_store_from_page": "vault_save", "backup_restore": "backup_restore",
    "vision_look": "vision", "vision_click": "vision", "vision_type": "vision",
}
# These tools only map to an action when their own check raised the call to confirm (the risky kind of call).
RAISED_ONLY = {"read_file": "file_to_brain", "browser_click": "form_submit", "browser_type": "type_personal", "desktop_click": "desktop_risky_click",
               "browser_open": "new_site", "open_url": "new_site", "gmail_label": "email_bulk",
               "gmail_archive": "email_bulk", "gmail_mark": "email_bulk"}
FIXED = ["Payments and checkout", "Typing passwords into sites not on your per-site list", "OTPs and CAPTCHAs",
         "Permanent delete", "Friday editing its own code, settings, logs or policy", "Sending anything from deny zones",
         "Windows settings beyond volume and brightness", "Anything sent to the Gemini brain that its privacy rules ask "
         "about"]
DIRECT_CHANNELS = ("desktop", "terminal", "phone")
MAX_HOURLY = 30
BEGIN = "# --- permissions (managed by the panel's Permissions tab; PIN required) ---"
END = "# --- end permissions ---"


def norm(v) -> str:
    """YAML 1.1 reads a bare off/no as False; treat that as 'off'. Anything else unknown is not a valid value."""
    if v is False:
        return "off"
    return str(v).strip().lower() if isinstance(v, str) else ""


def settings(core: "Friday") -> dict:
    p = core.policy.section("permissions", {}) or {}
    return p if isinstance(p, Mapping) else {}       # policy.raw is frozen (read-only mappings)


def action_for(name: str, a: "Assessment") -> str:
    if name in MESSAGE_TOOLS:
        return "message"
    if name in TOOL_ACTION:
        return TOOL_ACTION[name]
    if name in RAISED_ONLY and a.tier == "confirm":
        return RAISED_ONLY[name]
    return ""


def _host(key: str | None) -> str:
    m = re.search(r"([a-z0-9-]+(?:\.[a-z0-9-]+)+)", (key or "").lower())
    return m.group(1) if m else ""


def _addresses(text: str) -> list[str]:
    return [x.lower() for x in re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text or "")]


def message_target(core: "Friday", name: str, args: dict, a: "Assessment") -> tuple[bool, str]:
    """(every recipient is a saved contact, contact name for overrides)."""
    from friday.contacts import contacts
    items = contacts(core).all()
    if name == "send_whatsapp":
        who = (args.get("contact") or "").strip().lower()
        for c in items:
            if who and who in {(c.get("whatsapp") or "").lower(), c["name"].lower()}:
                return True, c["name"]
        return False, ""
    if name in ("telegram_send", "send_voice_note"):                 # both only ever go to a saved contact
        c, _ = contacts(core).find(args.get("contact") or args.get("to") or "")
        return (True, c["name"]) if c else (False, "")
    emails = {(c.get("email") or "").lower(): c["name"] for c in items if c.get("email")}
    rcpts = _addresses(f"{a.payload.get('To', '')} {a.payload.get('Cc', '')} {args.get('bcc', '')}")
    if rcpts and all(r in emails for r in rcpts):
        return True, emails[rcpts[0]] if len(rcpts) == 1 else ""
    return False, ""


def _account(core: "Friday", name: str, args: dict, a: "Assessment") -> str:
    if name != "gmail_send":
        return ""
    m = re.search(r"\(([^)]+)\)\s*$", str(a.payload.get("From", "")))   # "Name <x@y> (academic)" style
    return (args.get("account") or (m.group(1) if m else "")).strip().lower()


def resolve(core: "Friday", name: str, args: dict, a: "Assessment") -> tuple[str, str]:
    """(setting 'auto'|'ask'|'off'|'' when no setting applies, action key)."""
    action = action_for(name, a)
    if not action:
        return "", ""
    p = settings(core)
    acts = p.get("actions") or {}
    if action == "message":
        known, contact = message_target(core, name, args, a)
        action = "message_contact" if known else "message_new"
        over = {k.lower(): v for k, v in (p.get("contacts") or {}).items()}
        if contact and contact.lower() in over:
            return norm(over[contact.lower()]) or "ask", action
        account = _account(core, name, args, a)
        accts = {k.lower(): v for k, v in (p.get("accounts") or {}).items()}
        if account and account in accts:
            return norm(accts[account]) or "ask", action
    if action in ("form_submit", "type_personal", "new_site"):
        host = _host(a.trust_key or args.get("url") or a.title)
        for site, v in (p.get("sites") or {}).items():
            s = str(site).lower()
            if host and (host == s or host.endswith("." + s)):
                return norm(v) or "ask", action
    return norm(acts.get(action, ACTIONS[action][1])) or "ask", action


def direct(core: "Friday", origin: str) -> tuple[bool, str]:
    """Did this call come straight from the user's own words, with nothing Friday read mixed in?"""
    if origin in ("user", "phone"):         # commands the user typed (panel/fast path) or sent from their phone
        return True, ""
    t = core.current
    if not origin.startswith("brain:") or t is None:
        return False, "Friday started this itself"
    if t.channel not in DIRECT_CHANNELS or t.flags.get("routine") or t.flags.get("replay"):
        return False, "it came from a schedule or routine"
    if t.flags.get("tainted"):
        return False, f"this task used content Friday read ({t.flags['tainted']})"
    if t.attachments:
        return False, "this task has attachments"
    return True, ""


def mark_tainted(core: "Friday", why: str) -> None:
    if core.current is not None and not core.current.flags.get("tainted"):
        core.current.flags["tainted"] = why


def cap_reached(core: "Friday") -> bool:
    if core.state.get("auto_paused"):
        return True
    cap = min(int(settings(core).get("hourly_auto_cap", MAX_HOURLY)), MAX_HOURLY)
    recent = [t for t in core.state.get("auto_messages") or [] if t > time.time() - 3600]
    if len(recent) >= cap:
        core.state.set("auto_paused", True)
        core.notify("Friday", f"{cap} automatic messages in the last hour: messages ask again until you reset this "
                              "in the Permissions tab.", urgent=True)
        return True
    return False


def count_auto_message(core: "Friday") -> None:
    recent = [t for t in core.state.get("auto_messages") or [] if t > time.time() - 3600]
    core.state.set("auto_messages", recent + [time.time()])


def reset_cap(core: "Friday") -> None:
    core.state.set("auto_paused", False)
    core.state.set("auto_messages", [])


def may_auto(core: "Friday", origin: str, action: str) -> tuple[bool, str]:
    ok, why = direct(core, origin)
    if not ok:
        return False, why
    if action.startswith("message") and cap_reached(core):
        return False, "the hourly limit for automatic messages is reached"
    return True, ""


# ---- the managed block in policy.yaml ------------------------------------------------------------------------------
def _q(s: str) -> str:
    """A YAML-safe quoted name: control characters dropped (a property test found '\\r' and '\\x1f' broke the
    block), then a JSON string, which is a valid YAML double-quoted scalar."""
    import json
    return json.dumps("".join(ch for ch in str(s) if ch.isprintable()), ensure_ascii=False)


def to_block(p: dict) -> str:
    """policy.yaml text for a permissions dict (actions, contacts, accounts, sites, hourly_auto_cap)."""
    lines = [BEGIN, "# Auto only ever applies to your own direct requests; anything triggered by content Friday read",
             "# always asks. Fixed rules (payments, passwords, OTPs, permanent delete, self-edit) are not listed here.",
             "permissions:", f"  hourly_auto_cap: {min(int(p.get('hourly_auto_cap', MAX_HOURLY)), MAX_HOURLY)}",
             "  actions:"]
    acts = p.get("actions") or {}
    lines += [f'    {k}: "{norm(acts.get(k, d)) or d}"' for k, (_, d) in ACTIONS.items()]
    for section in ("contacts", "accounts", "sites"):
        items = p.get(section) or {}
        lines.append(f"  {section}:" + ("" if items else " {}"))
        lines += [f'    {_q(k)}: "{norm(v)}"' for k, v in sorted(items.items()) if norm(v) in VALUES]
    return "\n".join(lines + [END]) + "\n"


def replace_block(text: str, block: str) -> str:
    if BEGIN in text and END in text:
        head, rest = text.split(BEGIN, 1)
        return head + block.rstrip("\n") + rest.split(END, 1)[1]
    return text.rstrip("\n") + "\n\n" + block


def validate(raw: dict) -> str:
    """'' if the permissions section is acceptable, else why. Unknown actions (e.g. payments) can't be set at all."""
    p = raw.get("permissions")
    if p is None:
        return ""
    if not isinstance(p, Mapping):
        return "permissions must be a section"
    cap = p.get("hourly_auto_cap", MAX_HOURLY)
    if not isinstance(cap, int) or not 0 <= cap <= MAX_HOURLY:
        return f"permissions.hourly_auto_cap must be a whole number from 0 to {MAX_HOURLY}"
    for k, v in (p.get("actions") or {}).items():
        if k not in ACTIONS:
            return f"'{k}' isn't an action you can set (fixed rules can't be changed here)"
        if norm(v) not in VALUES:
            return f"permissions.actions.{k} must be auto, ask or off"
    for section in ("contacts", "accounts", "sites"):
        items = p.get(section) or {}
        if not isinstance(items, Mapping):
            return f"permissions.{section} must be a list of name: auto/ask/off"
        for k, v in items.items():
            if norm(v) not in VALUES:
                return f"permissions.{section}.{k} must be auto, ask or off"
    return ""
