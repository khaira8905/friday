"""Phase 40: voice notes as tools.

  make_voice_note   text -> audio in FridayData/voice-notes, played on the laptop. Nothing leaves the PC.
  send_voice_note   the same audio sent to ONE saved contact on Telegram (sendVoice), WhatsApp Web (audio attachment)
                    or email (attachment). Follows the message permissions (Phase 26): the approval card shows the
                    transcript and a play button; an Auto send shows the transcript in the 5-second Undo toast.

The tools take text, never a file path: the only audio that can be sent is what Friday itself synthesised from the
transcript the user sees (the narrow exception to "no tool sends files", CLAUDE.md rule 8). Voices are Kokoro's
built-in ones and the user's presets; there is no way to clone or load another voice.
"""
from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from friday.policy import PolicyDenied
from friday.stages import Stages
from friday.tools.base import B, S, Assessment, ToolError, call_origin, tool
from friday.tools.messages import _channel, _contact
from friday.voicenotes import VoiceNoteError, notes

if TYPE_CHECKING:
    from friday.core import Friday

N = {"type": "number"}
VOICE_PARAMS = {"preset": S, "effect": S, "pitch": N, "speed": N}
HELP = ("preset: Friday, formal, fun or one the user saved. effect: none, robot, radio, deep, chipmunk, echo, whisper. "
        "pitch in semitones (-12 to 12), speed 0.5 to 2.")


def _note(core: "Friday", args: dict) -> dict:
    over = {k: args.get(k) for k in ("effect", "pitch", "speed")}
    try:
        return notes(core).make(str(args.get("text") or ""), str(args.get("preset") or ""), over)
    except VoiceNoteError as e:
        raise ToolError(str(e)) from None


def _attach(core: "Friday", rec: dict) -> None:
    """The chat reply for this task shows the note as a playable bubble (the panel fetches the audio by id)."""
    if core.current is not None:
        core.current.flags["voice_note"] = {"id": rec["id"], "seconds": rec["seconds"], "voice": _voice_label(rec)}


def _voice_label(rec: dict) -> str:
    extra = [f"{k} {v}" for k, v in rec["opts"].items() if k in ("effect", "pitch", "speed")]
    return rec["preset"] + (f" ({', '.join(extra)})" if extra else "")


@tool("make_voice_note", "Turn text into a voice note file (kept 7 days in FridayData/voice-notes) and play it on the "
      "laptop. Nothing is sent. " + HELP, {"text": S, "play": B, **VOICE_PARAMS}, ["text"])
def make_voice_note(args: dict, core: "Friday"):
    from friday import quiet
    rec = _note(core, args)
    played = ""
    if args.get("play", True) is not False and not quiet.silences_voice(core):
        try:
            notes(core).play(rec["id"])
            played = " Playing it now."
        except VoiceNoteError:
            pass
    _attach(core, rec)
    return f"Voice note saved ({rec['seconds']} s, voice: {_voice_label(rec)}, id {rec['id']}).{played}"


def _wa_left(core: "Friday") -> tuple[int, int]:
    from friday.tools.whatsapp import _sent_today
    return _sent_today(core), int(core.policy.section("whatsapp", {}).get("daily_limit", 20))


def _target(core: "Friday", args: dict) -> tuple[dict, str]:
    """(contact, channel) with every precondition of that channel checked before the user is asked."""
    c = _contact(core, args.get("to") or "")
    ch = _channel(core, c, args.get("channel") or "")
    if ch == "email" and (call_origin.get() or "").startswith("brain:gemini"):
        raise ToolError("Email never goes through the Gemini brain. Switch to Claude or Local for email.")
    if ch == "telegram":
        if not (core.state.get("telegram_seen") or {}).get(c["telegram"].lower()):
            raise ToolError(f"Telegram only lets the bot write to people who messaged it first. Ask {c['name']} to "
                            "send your Friday bot any message once, then try again.")
        if "phone" not in core.services:
            raise ToolError("the Telegram bot isn't set up (run: python -m friday.telegram.setup)")
    if ch == "whatsapp":
        sent, limit = _wa_left(core)
        if sent >= limit:
            raise PolicyDenied(f"the daily WhatsApp limit ({limit}) is reached")
    return c, ch


def _assess_send(args: dict, core: "Friday") -> Assessment:
    st = Stages(core, "voice note")
    try:
        st("contact")
        c, ch = _target(core, args)
        st("voice")
        rec = _note(core, args)                               # made now so the user can play exactly what is sent
        st.finish()
    except Exception as e:   # noqa: BLE001
        raise st.fail(e) from None
    to = {"telegram": f"{c['name']} ({c.get('telegram')})", "whatsapp": f"{c['name']} ({c.get('whatsapp')})",
          "email": c.get("email") or ""}[ch]
    payload = {"To": to, "Channel": ch, "Message": rec["text"], "Voice": _voice_label(rec),
               "Length": f"{rec['seconds']} s", "Voice note": rec["id"]}
    if ch == "whatsapp":
        sent, limit = _wa_left(core)
        payload["Sent today"] = f"{sent} of {limit}"
    return Assessment(tier="confirm", title=f"Send a voice note to {c['name']} on {ch}", payload=payload,
                      trust_key=c["name"], submit=True)


def _send_email(core: "Friday", c: dict, args: dict, rec: dict, data: bytes) -> None:
    from friday.gmail.api import build_raw
    from friday.tools.gmail import _api, _call, _labels
    label = _labels(core, args.get("account") or c.get("email_account") or None, False)[0]
    body = f"Voice note attached ({rec['seconds']} s).\n\nTranscript: {rec['text']}\n"
    raw = build_raw(c["email"], (args.get("subject") or "").strip() or "Voice note", body,
                    attach=(("voice-note.wav", data, "audio/wav") if rec["file"].endswith(".wav")
                            else ("voice-note.ogg", data, "audio/ogg")))
    _call(_api(core, label).send, raw, None)


def _send_whatsapp(core: "Friday", c: dict, data: bytes, rec: dict, st: Stages) -> str:
    from friday.tools import whatsapp as wa
    from friday.tools import whatsapp_voice as wv
    from friday.tools.browser import browser
    st("open WhatsApp")
    b = browser(core)
    url = str(core.settings.get("whatsapp.url", wa.WA_URL))
    for _ in range(3):
        state = b.run(lambda: wa._open(b, url), timeout=90)
        if state == "ready":
            break
        if state == "login":
            core.handoff("whatsapp login", "scan the WhatsApp QR code in the Friday Chrome window "
                                           "(phone: WhatsApp > Linked devices > Link a device)")
            if core.cancel_event.is_set():
                raise ToolError("stopped by the kill switch")
    else:
        raise ToolError("WhatsApp Web did not load. Check the internet connection and that WhatsApp is linked in "
                        "Friday's Chrome, then ask again.")
    secs, fmt = float(rec.get("seconds") or 0), rec["file"].rsplit(".", 1)[-1]
    out = b.run(lambda: wv.send_voice(b, c["whatsapp"].strip(), data, secs, fmt, st), timeout=int(secs) + 150)
    core.state.set("whatsapp_sent", {"date": date.today().isoformat(), "n": wa._sent_today(core) + 1})
    return out


@tool("send_voice_note", "Send a spoken voice note to ONE saved contact: Friday speaks `text` in its own voice and "
      "sends the audio. channel: telegram, whatsapp or email (the one the user named; if the contact has several and "
      "none was named, ask). The user approves the transcript and can play it first. " + HELP,
      {"to": S, "text": S, "channel": S, "subject": S, "account": S, **VOICE_PARAMS}, ["to", "text"],
      assess=_assess_send)
def send_voice_note(args: dict, core: "Friday"):
    st, seen = Stages(core, "voice note"), ""
    try:
        st("contact")
        c, ch = _target(core, args)
        st("voice")
        rec = _note(core, args)
        st("encode")
        data = notes(core).data(rec["id"])
        wav = rec["file"].endswith(".wav")                    # Opus failed when the note was made: WAV fallback
        if ch == "telegram":
            st("send")
            chat = (core.state.get("telegram_seen") or {})[c["telegram"].lower()]
            api = core.services["phone"].api
            if wav:                                           # Telegram voice bubbles need Opus; WAV goes as a file
                api.send_document(int(chat), "voice-note.wav", data)
            else:
                api.send_voice(int(chat), data)
        elif ch == "whatsapp":
            seen = " " + _send_whatsapp(core, c, data, rec, st)
        else:
            st("send")
            _send_email(core, c, args, rec, data)
        st.finish()
    except Exception as e:   # noqa: BLE001  the reply names the stage; no raw exception reaches the chat
        raise st.fail(e) from None
    notes(core).mark_sent(rec["id"], c["name"], ch)
    _attach(core, rec)
    return f"Voice note ({rec['seconds']} s) sent to {c['name']} on {ch}.{seen}"
