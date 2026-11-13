"""Phase 41: dictation. Hold Right Ctrl (pref `dictation.key`), speak English, Hindi or Hinglish, release: Friday
transcribes locally with faster-whisper and types the words into the focused app.

- It is the user's own typing, done by voice: no brain decides anything, there is no tool for it, and nothing is
  sent anywhere (Whisper runs on the laptop). Only the cleanup option "brain" sends the words to the active brain,
  and never to Gemini.
- Never in password fields (UI Automation IsPassword, checked when the key goes down AND again before typing), never
  in apps or windows on the policy's `desktop.never_apps` / `never_title_patterns` lists, never if the focus moved to
  another window while the user was talking. Refusals are a notification in plain words.
- Devanagari is written in Roman Hinglish by default (`dictation.script`: roman | devanagari), like Friday's replies.
- The audit log gets the app and the number of characters, never the words.
"""
from __future__ import annotations

import re
import secrets
import threading
import time
from typing import TYPE_CHECKING

import numpy as np

from friday import focuswin

if TYPE_CHECKING:
    from friday.core import Friday

RATE = 16000
# Windows' own secure surfaces: never typed into, whatever the policy lists say
SECURE_APPS = {"lockapp.exe", "logonui.exe", "consent.exe", "credentialuibroker.exe", "securityhealthsystray.exe"}
MAX_S = 60
FILLERS = re.compile(r"\b(?:um+|uh+|erm|hmm+|you know|i mean|matlab)\b[,]?\s*", re.I)
CLEAN_PROMPT = ("Clean up this dictated text: fix punctuation and capitals, remove filler words and false starts, keep "
                "the words and the language exactly (English, Hinglish in Roman script). Reply with the cleaned text "
                "only, nothing else.\n\n")


def tidy(text: str) -> str:
    """Rule-based cleanup: filler words out, spaces fixed, first letter capital, a full stop at the end."""
    t = FILLERS.sub("", text)
    t = re.sub(r"\s+([,.?!])", r"\1", re.sub(r"\s{2,}", " ", t)).strip(" ,")
    if not t:
        return t
    t = t[0].upper() + t[1:]
    return t if t[-1] in ".?!…" else t + "."


class Dictation:
    def __init__(self, core: "Friday", voice=None, focus=focuswin, recorder=None):
        self.core, self.voice, self.focus = core, voice, focus
        self._recorder = recorder              # tests pass a fake; None = the microphone via sounddevice
        self.active = False
        self.target: int | None = None         # hwnd the words go to
        self._chunks: list[np.ndarray] = []
        self._stream = None
        self._lock = threading.Lock()
        core.on("key_hold_start", lambda **_: self.begin())
        core.on("key_hold_end", lambda **_: self.end())
        core.on("key_hold_cancel", lambda **_: self.cancel())

    # ---- checks ------------------------------------------------------------------------------
    def refusal(self, w, ctl: dict) -> str:
        """Why dictation may not type here ("" = it may)."""
        if ctl.get("password"):
            return "Dictation is off in password fields."
        if w is None:
            return "There's no window to type into. Click where the text should go, then hold the key again."
        if w.app in SECURE_APPS:
            return "Dictation never types on the lock screen or a Windows sign-in or security prompt."
        from friday.tools.desktop import protected_reason
        why = protected_reason(w, self.core)
        if why and "Friday's own" not in why:
            return "Dictation doesn't type in this window: it is on the never list in your policy."
        return ""

    def enabled(self) -> bool:
        return self.core.settings.get("dictation.enabled", True) is not False and not self.core.paused

    # ---- the key -----------------------------------------------------------------------------
    def begin(self) -> None:
        if not self.enabled() or self.active or getattr(self.voice, "recording", False):
            return
        w, ctl = self.focus.foreground(), self.focus.focused_control()
        why = self.refusal(w, ctl)
        if why:
            self._log(w, 0, "refused", why)
            self.core.notify("Dictation", why)
            return
        self.target, self._chunks, self.active = w.hwnd, [], True
        if getattr(self.voice, "speaker", None):
            self.voice.speaker.stop("dictation")
        try:
            self._open()
        except Exception as e:  # noqa: BLE001 — no microphone, or it is busy
            from friday import errors
            self.active = False
            self.core.notify("Dictation", "The microphone isn't available. " + errors.explain(e))
            return
        self.core.emit("state")
        if self.voice is not None and hasattr(self.voice, "load"):
            threading.Thread(target=self.voice.load, daemon=True).start()     # warm Whisper while the user talks
        threading.Thread(target=self._limit, daemon=True).start()

    def _open(self) -> None:
        if self._recorder is not None:
            self._recorder.start(self._chunks.append)
            return
        import sounddevice as sd
        self._stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32",
                                      callback=lambda indata, *_: self._chunks.append(indata[:, 0].copy()))
        self._stream.start()

    def _close(self) -> np.ndarray:
        with self._lock:
            self.active = False
            if self._recorder is not None:
                self._recorder.stop()
            elif self._stream is not None:
                try:
                    self._stream.stop()
                    self._stream.close()
                except Exception:  # noqa: BLE001
                    pass
                self._stream = None
            audio = np.concatenate(self._chunks) if self._chunks else np.zeros(0, dtype=np.float32)
            self._chunks = []
        self.core.emit("state")
        return audio

    def _limit(self) -> None:
        t0 = time.time()
        while self.active and time.time() - t0 < MAX_S:
            time.sleep(0.2)
        if self.active:
            self.end()

    def cancel(self) -> None:
        if self.active:
            self._close()

    def end(self, wait: bool = False) -> None:
        if not self.active:
            return
        audio = self._close()
        t = threading.Thread(target=self._finish, args=(audio,), daemon=True, name="friday-dictation")
        t.start()
        if wait:
            t.join(60)

    # ---- words -> the app ----------------------------------------------------------------------
    def _finish(self, audio: np.ndarray) -> str:
        if len(audio) < RATE * 0.3:
            return ""
        try:
            words, _lang = self.voice.transcribe(audio)
        except Exception as e:  # noqa: BLE001
            from friday import errors
            self.core.notify("Dictation", "Couldn't turn the speech into text. " + errors.explain(e))
            return ""
        words = self.polish(words)
        return self.deliver(words) if words else ""

    def polish(self, words: str) -> str:
        from friday import language
        words = words.strip()
        if self.core.settings.get("dictation.script", "roman") != "devanagari":
            words = language.roman(words)
        mode = str(self.core.settings.get("dictation.cleanup", "off"))
        if mode in ("rules", "brain"):
            words = tidy(words)
        if mode == "brain" and words:
            words = self.brain_cleanup(words)
        return words

    def brain_cleanup(self, words: str) -> str:
        """One short call to the active brain (Claude Haiku or the local model); never Gemini, never offline."""
        from friday.core import Task
        if self.core.mode in ("gemini", "offline"):
            return words
        brain = self.core.brains.get(self.core.brain_name)
        if brain is None:
            return words
        task = Task(CLEAN_PROMPT + words, channel=f"dictation-{secrets.token_hex(3)}", model="haiku",
                    flags={"no_tools": True})
        try:
            res = brain.run(task)
        except Exception:  # noqa: BLE001 — cleanup is optional: type what was heard
            return words
        finally:
            getattr(brain, "sessions", {}).pop(task.channel, None)            # no memory of earlier dictations
        out = (res.text or "").strip() if res.ok else ""
        return out if out and len(out) <= 2 * len(words) + 40 else words

    def deliver(self, words: str) -> str:
        w, ctl = self.focus.foreground(), self.focus.focused_control()
        why = self.refusal(w, ctl)
        if not why and (w is None or w.hwnd != self.target):
            why = "The focus moved to another window while you were talking, so nothing was typed. It's in your notes."
            try:
                from friday.features import store
                store.store(self.core).add_note(words)
            except Exception:  # noqa: BLE001
                pass
        if why:
            self._log(w, len(words), "refused", why)
            self.core.notify("Dictation", why)
            return ""
        n = self.focus.type_text(words)
        self._log(w, n, "typed" if n else "failed", "")
        if not n:
            self.core.notify("Dictation", "Windows didn't accept the typing (the app may be running as administrator).")
        return words if n else ""

    def _log(self, w, chars: int, decision: str, why: str) -> None:
        self.core.audit.log("dictation", {"app": getattr(w, "app", "?"), "chars": chars}, "-", decision, why,
                            origin="user")


def start(core: "Friday", voice) -> Dictation:
    """Daemon start-up: the key watcher plus dictation (dictation itself checks `dictation.enabled` each time)."""
    from friday.keywatch import KeyWatch
    d = Dictation(core, voice)
    core.services["dictation"] = d
    core.services["keywatch"] = KeyWatch(core, str(core.settings.get("dictation.key", "right ctrl"))).start()
    return d
