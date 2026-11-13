"""Round 9b: what the panel needs for motion that follows Friday's state.

GET /api/live is polled a few times a second, and only while Friday is speaking or listening, to draw the live
waveform: the loudness of what Friday is saying, or of the microphone. It returns numbers only; no audio ever leaves
the voice service.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from friday.webapi import get, post

if TYPE_CHECKING:
    from friday.core import Friday


@get("/api/live")
def live(core: "Friday", q: dict) -> dict:
    voice = core.services.get("voice")
    recording = bool(getattr(voice, "recording", False))
    speaking = bool(getattr(voice, "speaking", False))
    level = 0.0
    if recording:
        level = float(getattr(voice, "level", 0.0) or 0.0)
    elif speaking:
        level = float(getattr(getattr(voice, "speaker", None), "level", 0.0) or 0.0)
    return {"speaking": speaking, "recording": recording, "level": round(max(0.0, min(1.0, level)), 3)}


@post("/api/voice/say")
def say(core: "Friday", body: dict) -> dict:
    """The "read it aloud" button on a chat message: Friday speaks text it already showed (quiet modes stay quiet)."""
    from friday import quiet
    voice = core.services.get("voice")
    text = str(body.get("text") or "").strip()[:2000]
    if voice is None:
        return {"ok": False, "error": "Voice isn't running in this session. Start Friday from the tray or start.bat."}
    if not text:
        return {"ok": False, "error": "There is nothing to read."}
    if quiet.silences_voice(core):
        return {"ok": False, "error": "A quiet mode is on, so Friday stays silent. End it from the Focus tab to hear replies."}
    voice.say(text)
    return {"ok": True}
