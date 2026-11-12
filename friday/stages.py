"""Named stages for multi-step sends (Round 9b): each stage is written to the audit log, and when one fails the
chat reply names that stage and says what to do next, instead of a vague error or a raw exception.

    st = Stages(core, "voice note")
    st("contact"); ...; st("voice"); ...
    except Exception as e: raise st.fail(e)
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from friday.policy import PolicyDenied
from friday.tools.base import ToolError

if TYPE_CHECKING:
    from friday.core import Friday

HINTS = {  # stage -> what the user can do, used when the error itself doesn't say
    "contact": "Check the name in the panel's Contacts tab.",
    "voice": "Open Settings > Speech and check the natural voice is downloaded.",
    "encode": "Try again; if it keeps failing run python -m friday.doctor.",
    "open WhatsApp": "Open web.whatsapp.com in Friday's Chrome and check it is linked, then ask again.",
    "open chat": "Check the contact's WhatsApp chat name matches the chat title exactly.",
    "record": "Ask again; if it repeats, WhatsApp Web's layout may have changed.",
    "upload": "Ask again; if it repeats, WhatsApp Web's layout may have changed.",
    "verify": "Look at the chat in WhatsApp before asking again, so it isn't sent twice.",
    "send": "Check your internet connection and ask again.",
}
_NETWORK = ("ConnectionError", "ConnectTimeout", "ReadTimeout", "URLError", "gaierror")


def plain(e: BaseException) -> str:
    """One readable line for any exception; never a traceback, a path or a class name."""
    name = type(e).__name__
    if isinstance(e, (ToolError, PolicyDenied)) or name == "VoiceNoteError":
        return str(e).strip()
    if "Timeout" in name:
        return "the page didn't respond in time"
    if name in _NETWORK:
        return "the network request didn't go through"
    first = (str(e).strip().splitlines() or [""])[0][:160]
    risky = (not first) or "Traceback" in first or chr(92) in first or "/" in first
    return "an internal error" if risky else first


class Stages:
    def __init__(self, core: "Friday", what: str):
        self.core, self.what = core, what
        self.name, self.t, self.done = "", time.time(), []

    def _close(self, decision: str, note: str = "") -> None:
        if self.name:
            ms = int((time.time() - self.t) * 1000)
            self.done.append((self.name, decision, ms))
            try:
                self.core.audit.log(f"stage:{self.what}", {"stage": self.name, "ms": ms}, "-", decision, note[:300],
                                    origin="system")
            except Exception:   # noqa: BLE001  logging must never break the send
                pass

    def __call__(self, name: str) -> None:
        self._close("ok")
        self.name, self.t = name, time.time()

    def finish(self) -> None:
        self._close("ok")
        self.name = ""

    def fail(self, e: BaseException) -> Exception:
        """The exception to raise: policy denials pass through unchanged, everything else names the stage."""
        why = plain(e)
        self._close("error", why)
        if isinstance(e, PolicyDenied):
            return e
        msg = f"The {self.what} was not sent. It failed at the '{self.name}' step: {why}"
        if not msg.rstrip().endswith((".", "?", "!")):
            msg += "."
        hint = HINTS.get(self.name, "")
        if hint and "." not in why and "?" not in why:   # the error has no advice of its own
            msg += " " + hint
        return ToolError(msg)
