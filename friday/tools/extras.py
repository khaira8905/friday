"""Phase 24 tools: reminders/timers/alarms, quick notes, clipboard history, local screen OCR, media keys, briefing,
and focus mode (blocks listed sites in Friday's browsers during set hours; notifications are muted meanwhile)."""
from __future__ import annotations

import re
from datetime import datetime
from typing import TYPE_CHECKING

from friday import winshell
from friday.features import store as fstore
from friday.policy import PolicyDenied
from friday.tools.base import I, S, ToolError, tool, untrusted

if TYPE_CHECKING:
    from friday.core import Friday

MEDIA_KEYS = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2, "volume_up": 0xAF,
              "volume_down": 0xAE, "mute": 0xAD}


# ---- focus mode ------------------------------------------------------------------------------------------
def focus_active(core: "Friday", now: datetime | None = None) -> bool:
    from friday import quiet
    if quiet.blocks_sites(core):              # Phase 29: Focus / Study sessions block the focus sites too
        return True
    if not core.settings.get("focus.enabled", False):
        return False
    hours = str(core.settings.get("focus.hours", "09:00-17:00"))
    m = re.fullmatch(r"(\d{1,2}):(\d{2})-(\d{1,2}):(\d{2})", hours.strip())
    if not m:
        return False
    now = now or datetime.now()
    a, b = int(m.group(1)) * 60 + int(m.group(2)), int(m.group(3)) * 60 + int(m.group(4))
    cur = now.hour * 60 + now.minute
    return a <= cur < b if a <= b else (cur >= a or cur < b)


def focus_check(core: "Friday", url: str) -> None:
    """Raises PolicyDenied for a blocked site during focus hours (this only ever blocks; it never allows)."""
    if not focus_active(core):
        return
    from friday.trust import host_of
    host = host_of(url)
    for site in core.settings.get("focus.sites", []) or []:
        s = str(site).lower().strip().removeprefix("www.")
        if s and (host == s or host.endswith("." + s)):
            raise PolicyDenied(f"focus mode is on until {str(core.settings.get('focus.hours')).split('-')[-1]}; "
                               f"{host} is on your focus block list")


# ---- reminders, timers, alarms --------------------------------------------------------------------------
@tool("reminder_add", "Set a reminder, timer or alarm. when: 'at 6', 'at 6:30 pm', 'in 10 minutes', 'tomorrow at 7am'. "
      "kind: reminder (default), timer or alarm.", {"text": S, "when": S, "kind": S}, ["text", "when"])
def reminder_add(args: dict, core: "Friday"):
    kind = (args.get("kind") or "reminder").lower()
    if kind not in ("reminder", "timer", "alarm"):
        raise ToolError("kind must be reminder, timer or alarm")
    try:
        due = fstore.parse_when(args["when"])
    except ValueError as e:
        raise ToolError(str(e)) from None
    rid = fstore.store(core).add_reminder(args["text"], due, kind)
    return f"{kind.title()} #{rid} set for {datetime.fromtimestamp(due).strftime('%a %d %b %H:%M')}: {args['text']}"


@tool("reminder_list", "List upcoming reminders, timers and alarms.")
def reminder_list(args: dict, core: "Friday"):
    rows = fstore.store(core).reminders()
    return "\n".join(f"#{r['id']} {r['kind']} {datetime.fromtimestamp(r['due']).strftime('%a %d %b %H:%M')}: {r['text']}"
                     for r in rows) or "Nothing scheduled."


@tool("reminder_cancel", "Cancel a reminder, timer or alarm by its number.", {"id": I}, ["id"])
def reminder_cancel(args: dict, core: "Friday"):
    return "Cancelled." if fstore.store(core).cancel(int(args["id"])) else "No such active reminder."


# ---- notes and clipboard ----------------------------------------------------------------------------------
@tool("note_add", "Save a quick note.", {"text": S}, ["text"], gemini=False)
def note_add(args: dict, core: "Friday"):
    return f"Note #{fstore.store(core).add_note(args['text'])} saved."


@tool("note_search", "Search quick notes (blank query = latest).", {"query": S}, [], gemini=False)
def note_search(args: dict, core: "Friday"):
    rows = fstore.store(core).notes(args.get("query") or "")
    return untrusted("\n".join(f"#{r['id']}: {r['text']}" for r in rows) or "(no notes)", "quick notes")


@tool("clipboard_search", "Search the clipboard history (last 50 text items; passwords are never recorded).",
      {"query": S}, [], gemini=False)
def clipboard_search(args: dict, core: "Friday"):
    clip = core.services.get("clipboard")
    items = clip.search(args.get("query") or "") if clip else []
    return untrusted("\n".join(f"- {i['text'][:300]}" for i in items[:20]) or "(empty)", "clipboard history")


@tool("clipboard_clear", "Clear the clipboard history.")
def clipboard_clear(args: dict, core: "Friday"):
    clip = core.services.get("clipboard")
    if clip:
        clip.clear()
    return "Clipboard history cleared."


# ---- OCR, media, briefing ------------------------------------------------------------------------------------
@tool("screen_ocr", "Extract the text from a screenshot captured with Ctrl+Alt+S, locally with Windows OCR.",
      {"name": S}, ["name"])
def screen_ocr(args: dict, core: "Friday"):
    from friday import screen
    from friday.features.desk import ocr
    name = (args.get("name") or "").strip()
    if not screen.valid_name(name) or not (core.paths.screens / name).is_file():
        raise ToolError("not one of Friday's screenshots")
    try:
        text = ocr(str(core.paths.screens / name))
    except (RuntimeError, OSError) as e:
        raise ToolError(f"OCR failed: {e}") from None
    return untrusted(text or "(no text found)", f"OCR of {name}")


@tool("media_control", "Media keys: play_pause, next, previous, stop, volume_up, volume_down, mute.",
      {"action": {"type": "string", "enum": list(MEDIA_KEYS)}}, ["action"])
def media_control(args: dict, core: "Friday"):
    vk = MEDIA_KEYS.get(args.get("action", ""))
    if vk is None:
        raise ToolError("unknown media action")
    winshell.press_key(vk)
    return f"Media: {args['action'].replace('_', ' ')}."


@tool("briefing", "The daily briefing: weather, schedules, unread mail per account, pending approvals.")
def briefing(args: dict, core: "Friday"):
    from friday.features.desk import briefing as make
    return make(core)
