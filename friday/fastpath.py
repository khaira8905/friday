"""Rule-based fast path: simple local commands handled with no brain call at all.

`control()` recognises commands about Friday itself (switch brain, stop, pause, undo...).
`match()` recognises simple local actions and maps them to a tool call.
Both understand common English, Hindi and Hinglish phrasings.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

from friday import hindi

if TYPE_CHECKING:
    from friday.core import Friday

_PREFIX = re.compile(r"^(?:(?:hey|hi|ok|okay|ae|arre)\s+)?(?:friday)?[\s,!.:]*(?:please|plz|pls|zara|jaldi)?\s*", re.I)
_SUFFIX = re.compile(r"[\s,]*(?:please|plz|pls|na|yaar|friday|for me|abhi)?[\s.!?।]*$", re.I)
_HINGLISH = re.compile(r"\b(kya|hai|hain|karo|kar do|kholo|khol do|chalao|badhao|kam|ghatao|baje|aaj|"
                       r"batao|band|awaaz|abhi|mera|meri|mujhe|wapas|ruko|ho gaya)\b|[ऀ-ॿ]", re.I)


def clean(text: str) -> str:
    t = hindi.to_hinglish(text.strip())   # Devanagari -> Hinglish so the patterns below match
    t = _PREFIX.sub("", t, count=1)
    t = _SUFFIX.sub("", t, count=1)
    return re.sub(r"\s+", " ", t).strip().lower()


def is_hinglish(text: str) -> bool:
    return bool(_HINGLISH.search(text))


# ---- control commands ------------------------------------------------------------------------
_CONTROL = [
    ("record", re.compile(r"record(?: a)?(?: new)? routine ([a-z][a-z0-9_]{1,40})(?: (?:at|on|from) (\S+))?")),
    ("stop_recording", re.compile(r"stop recording|recording (?:band|stop) karo|save (?:the )?recording")),
    ("routine", re.compile(r"(?:run|start|do)(?: the| my)? routine ([a-z][a-z0-9_]{1,40})(?:\s.*)?|"
                           r"routine ([a-z][a-z0-9_]{1,40}) chalao(?:\s.*)?")),
    ("brain", re.compile(r"(?:/brain\s+|/mode\s+|(?:switch|change)(?: the)?(?: brain| model| mode)?(?: to| over to)?\s+"
                         r"|use\s+|go\s+)(gemini|claude|local strong|local light|local eco|local tiny|local|offline|online)"
                         r"(?: brain| mode| model| instead| now)?|"
                         r"(gemini|claude|local|offline)(?: mode)?(?: pe| par)?(?: switch karo| use karo| chalao| karo)|"
                         r"(local|offline) mode")),
    ("profile", re.compile(r"(?:(?:switch|change|go|set)(?: the)?(?: power)?(?: profile)?(?: to| into)? )?"
                           r"(eco|balanced|performance|battery saver)(?: power)?(?: mode| profile)?(?: on| karo| kar do)?|"
                           r"power profile (auto|eco|balanced|performance)|/profile (auto|eco|balanced|performance)")),
    ("demo", re.compile(r"(?:start |run |begin )?(?:the )?demo(?: mode)?|demo (?:mode )?(?:chalao|start karo|dikhao)")),
    ("quiet", re.compile(r"((?:start |turn on |enable |go into |begin )?(?:do not disturb|dnd|focus|study|sleep)"
                         r"(?: mode| session)?(?: for \d+(?:\.\d+)? ?(?:m|min|mins|minutes?|h|hr|hrs|hours?))?|"
                         r"(?:stop|end|turn off|disable|exit|cancel) (?:do not disturb|dnd|focus|study|sleep|quiet)"
                         r"(?: mode| session)?|/(?:dnd|focus|study|sleep)(?: \d+)?|/quiet off)")),
    ("kill", re.compile(r"/stop|stop(?: it| that| now| everything| the task)?|kill(?: it| switch)?|abort|"
                        r"cancel(?: it| that| everything)?|ruko|ruk jao|band karo|bas karo|रुको")),
    ("pause", re.compile(r"/pause|pause(?: friday)?")),
    ("resume", re.compile(r"/resume|resume|unpause|wapas shuru karo")),
    ("continue", re.compile(r"/continue|continue|done|i'?m done|ho gaya|ho gya|kar diya|carry on|go ahead")),
    ("undo", re.compile(r"undo(?: that| it| the last(?: one| action| change)?)?|undo(?: the)? last (\d+)(?: actions?| changes?| steps?)?|"
                        r"(?:pichla |pichhla |last )?(?:kaam |wala )?(?:wapas|undo) karo|undo kar do|wapas kar do|"
                        r"(?:pichle|pichhle|last) (\d+)(?: kaam| changes?)? (?:wapas|undo) karo")),
    ("skill", re.compile(r"(?:please )?save (?:that|this|it)(?: task)? as (?:a )?skill(?: called ([a-z0-9 -]{2,40}))?|"
                         r"(?:isko|ise|ye) skill (?:bana|save kar)(?: do|o| lo)?")),
    ("usage", re.compile(r"/usage|usage|how many (?:calls|requests)(?: today)?|aaj kitni calls")),
    ("status", re.compile(r"/status|status")),
]


def control(text: str) -> tuple[str, str] | None:
    t = clean(text)
    for name, rx in _CONTROL:
        m = rx.fullmatch(t)
        if m:
            arg = next((g for g in m.groups() if g), "") if m.groups() else ""
            return name, arg
    return None


# ---- local actions ---------------------------------------------------------------------------
@dataclass
class Intent:
    tool: str
    args: dict
    reply: Callable[[dict, bool], str]   # (gate result, hinglish) -> reply text


def _text(res: dict) -> str:
    return " ".join(c.get("text", "") for c in res.get("content", []) if c.get("type") == "text")


def _simple(en: str, hi: str) -> Callable[[dict, bool], str]:
    def reply(res: dict, hinglish: bool) -> str:
        if not res["ok"]:
            return _text(res)
        return hi if hinglish else en
    return reply


def _echo(res: dict, hinglish: bool) -> str:
    return _text(res)


_TIME = re.compile(r"(?:what(?:'s| is) the time(?: now)?|what time is it(?: now)?|time(?: kya hai| kya ho raha hai| batao)?|"
                   r"(?:abhi )?kitne baje(?: hain| hai)?(?: abhi)?|(?:abhi )?time kya hai|samay kya hai|टाइम क्या है|समय क्या है)")
_DATE = re.compile(r"(?:what(?:'s| is) (?:the |today'?s )?date(?: today)?|what day is (?:it|today)|today'?s date|"
                   r"aaj (?:ki )?(?:date|tarikh|tareekh)(?: kya hai)?|aaj kya (?:din|date|tarikh) hai|आज की तारीख क्या है)")
_VOL_UP = re.compile(r"(?:turn |increase |raise )?(?:the )?volume up|(?:increase|raise) (?:the )?volume|louder|"
                     r"volume (?:badhao|badha do|tez karo|up)|awaaz (?:badhao|badha do|tez karo)")
_VOL_DOWN = re.compile(r"(?:turn |decrease |lower )?(?:the )?volume down|(?:decrease|lower|reduce) (?:the )?volume|quieter|"
                       r"volume (?:kam karo|kam kar do|ghatao|down)|awaaz (?:kam karo|kam kar do|dheere karo)")
_MUTE = re.compile(r"(?:un)?mute(?: the)?(?: volume| sound| audio)?|mute karo|awaaz band karo|sound band karo")
_VOL_SET = re.compile(r"(?:set )?(?:the )?volume(?: to| at| par| pe)? (\d{1,3})(?: ?%| percent)?(?: kar do| karo)?")
_BRIGHT = re.compile(r"(?:set )?(?:the )?(?:screen )?brightness(?: to| at| par| pe)? (\d{1,3})(?: ?%| percent)?(?: kar do| karo)?")
_LOCK = re.compile(r"lock(?: the| my)? (?:screen|computer|pc|laptop|system)|lock it|(?:screen|laptop) lock(?: karo| kar do)?|lock karo")
_URL = re.compile(r"(?:open|go to|visit|kholo)\s+((?:https?://)?(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*"
                  r"\.(?:com|org|net|in|io|edu|ai|dev|co|gov|me|app|ac\.in|co\.in)(?:/\S*)?)(?: kholo| khol do)?")
_FOLDER = re.compile(r"(?:open|show)(?: my| the)? (downloads|documents|desktop)(?: folder)?|"
                     r"(downloads|documents|desktop)(?: folder)? (?:kholo|khol do|dikhao)")
_APP = re.compile(r"(?:open|launch|start|run)\s+(?:the |my )?([a-z0-9][a-z0-9 .+'-]{0,30}?)(?: app)?|"
                  r"([a-z0-9][a-z0-9 .+'-]{0,30}?) (?:kholo|khol do|chalao|chala do|start karo|open karo)")
_NOT_APP = re.compile(r"\b(and|then|aur|phir|website|site|page|file|tab|link|email|mail|message|whatsapp|"
                      r"folder|amizone|search|google|youtube)\b")


_AMZ_LOGIN = re.compile(r"(?:log ?in|sign ?in)(?: to| into)? amizone|amizone (?:log ?in|login)(?: karo| kar do)?")
_AMZ_CHECK = re.compile(r"(?:check|sync|refresh|update)(?: my)? amizone(?: now)?|amizone (?:check|sync)(?: karo| kar do)?")
_AMZ_ASK = re.compile(r".*\b(attendance|bunk|(?:skip|miss) (?:class(?:es)? )?(?:tomorrow|today|kal|aaj)|can i skip\b.*|"
                      r"what'?s due|due this week|deadlines?|did my marks|marks (?:aaye|came|come)|my marks)\b.*")
# Requests to *do* something on Amizone (feedback, quizzes, opening pages) go to the brain and the routines.
_AMZ_ACTION = re.compile(r"\b(open|fill|submit|start|run|do|attempt|give|kholo|bhar)\b")


# Phase 52: routines by voice. "every friday at 6 pm, check amizone" -> schedule_add, whose approval card is the preview.
_DAYWORDS = r"(?:day|weekday|weekend|monday|tuesday|wednesday|thursday|friday|saturday|sunday|morning|evening)"
_EVERY = re.compile(rf"(?:every|har) ({_DAYWORDS}|\d+ (?:minutes?|hours?))(?: ko)?(?: at| @)? ?(\d{{1,2}}(?::\d{{2}})?"
                    rf"(?: ?(?:am|pm))?)?(?: baje)?\s*,?\s*(?:then |do |please |karo )?(.{{3,200}})")


def routine(t: str) -> dict | None:
    m = _EVERY.fullmatch(t)
    if not m:
        return None
    when = f"every {m.group(1)}" + (f" at {m.group(2)}" if m.group(2) else "")
    task = m.group(3).strip(" ,.")
    name = "voice_" + "_".join(re.findall(r"[a-z0-9]+", task)[:4])[:34]
    return {"name": name, "when": when, "task": task}


def _amizone_text(res: dict, hinglish: bool) -> str:
    out = _text(res)
    return re.sub(r"</?untrusted_data[^>]*>\n?", "", out).strip()   # the user's own data, shown to the user


def match(text: str, core: "Friday | None" = None) -> Intent | None:
    t = clean(text)
    if "voice" in t:
        from friday.fastpath_send import voice_note
        if args := voice_note(text):                        # original text: the message keeps its capitals
            return Intent("send_voice_note", args, _echo)
    if args := routine(t):                              # Phase 52: a schedule, previewed on its approval card
        return Intent("schedule_add", args, _echo)
    if _AMZ_LOGIN.fullmatch(t):                         # Phase 50: open the login page, fill the vault login
        return Intent("amizone_login_fill", {}, _echo)
    if _AMZ_CHECK.fullmatch(t):
        return Intent("amizone_sync", {}, _echo)
    if _AMZ_ASK.fullmatch(t) and not _AMZ_ACTION.search(t):
        return Intent("amizone_info", {"question": t}, _amizone_text)
    if _TIME.fullmatch(t):
        return Intent("time_now", {}, lambda r, h: (f"Abhi {_text(r).split(', ')[-1]} ho rahe hain." if h
                                                     else f"It's {_text(r).split(', ')[-1]}.") if r["ok"] else _text(r))
    if _DATE.fullmatch(t):
        return Intent("time_now", {}, lambda r, h: (f"Aaj {_text(r).split(', ')[0]} hai." if h
                                                     else f"Today is {_text(r).split(', ')[0]}.") if r["ok"] else _text(r))
    if m := _VOL_SET.fullmatch(t):
        return Intent("set_volume", {"action": "set", "level": int(m.group(1))}, _echo)
    if _VOL_UP.fullmatch(t):
        return Intent("set_volume", {"action": "up"}, _simple("Volume up.", "Volume badha diya."))
    if _VOL_DOWN.fullmatch(t):
        return Intent("set_volume", {"action": "down"}, _simple("Volume down.", "Volume kam kar diya."))
    if _MUTE.fullmatch(t):
        return Intent("set_volume", {"action": "mute"}, _simple("Toggled mute.", "Mute toggle kar diya."))
    if m := _BRIGHT.fullmatch(t):
        return Intent("set_brightness", {"level": int(m.group(1))}, _echo)
    if _LOCK.fullmatch(t):
        return Intent("lock_screen", {}, _simple("Locked.", "Lock kar diya."))
    if m := _URL.fullmatch(t):
        url = m.group(1)
        if not url.startswith("http"):
            url = "https://" + url
        return Intent("open_url", {"url": url}, _simple(f"Opened {url}.", f"{url} khol diya."))
    if m := _FOLDER.fullmatch(t):
        which = (m.group(1) or m.group(2)).title()
        if core is None:
            return Intent("open_path", {"path": which}, _echo)
        return Intent("open_path", {"path": str(core.paths.folders[which])},
                      _simple(f"Opened {which}.", f"{which} khol diya."))
    if (m := _APP.fullmatch(t)) and core is not None:
        name = (m.group(1) or m.group(2) or "").strip()
        if name and len(name.split()) <= 4 and not _NOT_APP.search(name):
            from friday.tools.system import find_app
            if find_app(name, core):
                return Intent("open_app", {"name": name}, _simple(f"Opened {name}.", f"{name} khol diya."))
    return None
