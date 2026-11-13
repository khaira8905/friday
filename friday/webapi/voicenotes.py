"""Phase 40: the panel's voice-notes card. List, play, star, delete, make a test note, and the user's presets.

Everything here is the user's own click in the panel and stays on the laptop; sending a note goes through the
send_voice_note tool and its approval, never through these routes.
"""
from __future__ import annotations

import base64
from typing import TYPE_CHECKING

from friday import voicefx
from friday.voicenotes import KEEP_DAYS, MAX_TEXT, VoiceNoteError, notes
from friday.webapi import get, post

if TYPE_CHECKING:
    from friday.core import Friday


def _wrap(fn) -> dict:
    try:
        return {"ok": True, **(fn() or {})}
    except VoiceNoteError as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:  # noqa: BLE001 - synthesis or audio device failure: shown in the panel
        from friday import errors
        return {"ok": False, "error": errors.explain(e, "making the voice note")}


@get("/api/voicenotes")
def listing(core: "Friday", q: dict) -> dict:
    vn = notes(core)
    eng = vn.engine()
    return {"notes": sorted(vn.all(), key=lambda r: -float(r.get("created") or 0)), "presets": vn.presets(),
            "builtin": ["Friday", "formal", "fun"], "effects": [[e, voicefx.EFFECT_LABELS.get(e, e)] for e in voicefx.EFFECTS],
            "voices": [v for v in eng.voices() if v["lang"] != "hi"], "installed": eng.available(),
            "keep_days": KEEP_DAYS, "max_text": MAX_TEXT}


@get("/api/voicenote/audio")
def audio(core: "Friday", q: dict) -> dict:
    """The note's OGG Opus bytes as base64, for the panel's <audio> player."""
    def go() -> dict:
        data = notes(core).data(str(q.get("id") or ""))
        return {"b64": base64.b64encode(data).decode("ascii"),
                "mime": "audio/wav" if data[:4] == b"RIFF" else "audio/ogg"}
    return _wrap(go)


@post("/api/voicenote/make")
def make(core: "Friday", body: dict) -> dict:
    over = {k: body.get(k) for k in ("voice", "mix", "mix_percent", "effect", "pitch", "speed")}
    return _wrap(lambda: {"note": notes(core).make(str(body.get("text") or ""), str(body.get("preset") or ""), over)})


@post("/api/voicenote/play")
def play(core: "Friday", body: dict) -> dict:
    return _wrap(lambda: {"seconds": notes(core).play(str(body.get("id") or ""))})


@post("/api/voicenote/star")
def star(core: "Friday", body: dict) -> dict:
    return {"ok": notes(core).update(str(body.get("id") or ""), starred=bool(body.get("starred")))}


@post("/api/voicenote/delete")
def delete(core: "Friday", body: dict) -> dict:
    return {"ok": notes(core).delete(str(body.get("id") or ""))}


@post("/api/voicenote/preset")
def preset(core: "Friday", body: dict) -> dict:
    name = str(body.get("name") or "")
    if body.get("delete"):
        return {"ok": notes(core).delete_preset(name)}
    return _wrap(lambda: {"preset": notes(core).save_preset(name, dict(body.get("opts") or {}))})
