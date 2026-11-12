"""Fast path for "send <contact> a voice note ... saying <text>" (Round 9b), so it works the same from chat, voice
and Telegram without depending on a brain to pick the tool. English and Hinglish. It only builds the tool call:
the gate, the contact check, the permissions and the approval card are the normal ones for send_voice_note.
"""
from __future__ import annotations

import re

from friday import hindi

_PREFIX = re.compile(r"^(?:(?:hey|hi|ok|okay|ae|arre)\s+)?(?:friday)?[\s,!.:]*(?:please|plz|pls|zara|jaldi)?\s*", re.I)
_CH = r"(?:(?:on|via|over|through|by)\s+)?(whatsapp|telegram|e-?mail|gmail)"
_VN = r"voice\s*(?:note|message|msg)"
_NAME = r"([^\s,:][^,:]{0,39}?)"
_STYLE = r"(?:\s+(?:in|with|using|as)\s+(?:a\s+|an\s+|the\s+|my\s+)?([a-z][a-z0-9 _-]{1,24}?)(?:\s+(?:voice|effect|preset|style))?)?"
_SAY = r"\s*(?:,|:|\bsaying(?: that)?\b|\bthat says\b|\bto say\b|\band say\b|\bsay\b)\s*[:,]?\s*"
_EN = [
    re.compile(rf"(?:send|record|drop|shoot)\s+(?:a\s+)?{_VN}\s+to\s+{_NAME}(?:\s+{_CH})?{_STYLE}{_SAY}(.+)", re.I | re.S),
    re.compile(rf"(?:send|record|drop|shoot)\s+{_NAME}\s+(?:a\s+)?{_VN}(?:\s+{_CH})?{_STYLE}{_SAY}(.+)", re.I | re.S),
    re.compile(rf"(?:send\s+)?(?:a\s+)?{_VN}\s+{_NAME}(?:\s+{_CH})?{_STYLE}{_SAY}(.+)", re.I | re.S),
]
_HI_CH = r"(?:(whatsapp|telegram|e-?mail|gmail)\s+(?:pe|par|per|se)\s+)?"
_HI = re.compile(rf"{_NAME}\s+ko\s+{_HI_CH}(?:ek\s+)?{_VN}\s+(?:bhejo|bhej do|bhej dena|send karo|send kar do|kar do|karo)"
                 rf"(?:\s+(whatsapp|telegram|e-?mail|gmail)\s+(?:pe|par|per|se))?\s*(?:,|:|\bki\b|\bke\b|\bkeh do\b|\bbolo\b)\s*(.+)",
                 re.I | re.S)
EFFECTS = {"robot", "radio", "deep", "chipmunk", "echo", "whisper"}


def _channel(ch: str | None) -> str:
    ch = (ch or "").lower().replace("-", "")
    return "email" if ch in ("email", "gmail") else ch


def _args(to: str, ch: str | None, style: str | None, text: str) -> dict | None:
    to = re.sub(r"^(?:my friend|my|mere|meri)\s+", "", to.strip(), flags=re.I)
    text = text.strip().strip("\"'“”‘’ ").strip()
    if not to or not text or len(to.split()) > 4:
        return None
    args = {"to": to, "text": text}
    if _channel(ch):
        args["channel"] = _channel(ch)
    style = (style or "").strip().lower()
    if style:
        args["effect" if style in EFFECTS else "preset"] = style
    return args


def voice_note(text: str) -> dict | None:
    """send_voice_note arguments if the text is a plain voice-note request, else None (the brain handles it)."""
    t = _PREFIX.sub("", hindi.to_hinglish(text.strip()), count=1).strip()
    if not re.search(_VN, t, re.I):
        return None
    for rx in _EN:
        if m := rx.fullmatch(t):
            return _args(m.group(1), m.group(2), m.group(3), m.group(4))
    if m := _HI.fullmatch(t):
        return _args(m.group(1), m.group(2) or m.group(3), None, m.group(4))
    return None
