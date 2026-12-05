"""Phase 51: demo mode, a narrated tour under two minutes ("Friday, demo mode", or Settings > Demo).

It opens an app, reads attendance from the local Amizone copy, shows the bunk counter in the panel, and makes a voice
note. The note is sent only to the user's own WhatsApp chat ("Message yourself", contact "Me") and only when the user
started the demo with "send the voice note to myself"; otherwise (the default, and always in tests) it is a dry run:
the note is made and played, nothing is sent. Nothing in the demo ever involves another person.
"""
from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from friday.core import Friday

MAX_S = 115
NOTE = "Hi, this is Friday. This voice note was made on your laptop for the demo."


def steps(core: "Friday", send: bool, open_panel: Callable[[str], None] | None) -> list[tuple[str, Callable[[], str]]]:
    def attendance() -> str:
        from friday.amizone import bunk
        from friday.amizone.sync import get
        cs = get(core).store.courses()
        if not cs:
            return "Amizone isn't synced yet, so I'll skip attendance."
        c = min(cs, key=lambda c: bunk.pct(c["attended"], c["total"]))
        return "Your lowest attendance: " + bunk.advice(c["code"], c["attended"], c["total"], c.get("threshold") or 0.75)

    def bunk_counter() -> str:
        if open_panel:
            open_panel("amizone")
        return "Here's the bunk counter for every course, in the Amizone tab."

    def voice_note() -> str:
        r = core.gate.call("make_voice_note", {"text": NOTE}, origin="user")
        if not r["ok"]:
            return "I couldn't make the voice note on this laptop right now."
        if not send:
            return "That was the voice note. This is a dry run, so I didn't send it anywhere."
        r = core.gate.call("send_voice_note", {"to": "Me", "text": NOTE, "channel": "whatsapp"}, origin="user")
        return "Sent it to your own WhatsApp chat." if r["ok"] else "It wasn't sent; the voice note stays on this laptop."

    return [("hello", lambda: "Hi, I'm Friday, your desktop assistant. Here's a two minute tour."),
            ("apps", lambda: "I open apps for you." + ("" if core.gate.call("open_app", {"name": "notepad"},
                                                                          origin="user")["ok"] else " (Notepad didn't open.)")),
            ("attendance", attendance), ("bunk", bunk_counter), ("voice note", voice_note),
            ("bye", lambda: "That's the tour. Press Control Alt F, or say Hey Jarvis if the wake word is on, any time.")]


def run(core: "Friday", send: bool = False, open_panel=None, say=None, pause: float = 1.5) -> list[str]:
    say = say or (lambda text: core.services["voice"].say(text) if hasattr(core.services.get("voice"), "say")
                  else core.say(text))
    t0, said = time.time(), []
    core.audit.log("demo", {"send": send}, "-", "user", "demo started", origin="user")
    for name, fn in steps(core, send, open_panel):
        if time.time() - t0 > MAX_S:
            break
        try:
            line = fn()
        except Exception as e:  # noqa: BLE001 — one failing step never stops the tour
            line = f"(skipped {name}: {e})"
        said.append(line)
        core.say(line)
        say(line)
        time.sleep(pause)
    return said


def start(core: "Friday", send: bool = False, open_panel=None) -> str:
    threading.Thread(target=run, args=(core, send, open_panel), daemon=True, name="friday-demo").start()
    return "Starting the demo" + (" (the voice note goes to your own WhatsApp)." if send else " (dry run: nothing is sent).")
