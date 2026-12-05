"""Phase 39: speaking. Text goes in sentence by sentence; Kokoro (friday/tts.py) turns each into audio while the
previous one is still playing, so Friday starts talking before the whole reply exists.

  say(text)            speak a whole text
  feed(task, text)     streaming: the reply so far (from the brain's `partial` event); finished sentences are spoken
  finish(text)         the final reply: speaks whatever feed() has not spoken yet
  stop()               barge-in: the hotkey, or the user's voice picked up by the microphone while Friday talks
  preview(opts)        Settings: hear a voice / speed / blend before choosing it

Windows SAPI (pyttsx3) is the fallback when Kokoro is not installed, fails, or `voice.engine` is "sapi".
Nothing is written to disk and the barge-in microphone audio is only measured for loudness, never kept.
"""
from __future__ import annotations

import queue
import re
import threading
import time
from typing import TYPE_CHECKING

import numpy as np

from friday import tts

if TYPE_CHECKING:
    from friday.core import Friday

BLOCK = 1200                         # 50 ms at 24 kHz: how quickly stop() takes effect
GAP_S = 0.12                         # pause between sentences
SAMPLE = {"en": "Hi, I'm Friday. This is how I sound.", "hi": "नमस्ते, मैं फ्राइडे हूँ। मेरी आवाज़ ऐसी है।"}


def speakable(text: str) -> str:
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"[`*_#>\[\]|]", "", text)
    return re.sub(r"[ \t]+", " ", re.sub(r"\s*\n\s*", "\n", text)).strip()[:700]


class BargeDetector:
    """Is the user talking over Friday? Fed the microphone loudness of each 50 ms chunk.

    The first chunks measure how loud Friday's own voice arrives at the microphone; after that, a sound clearly
    louder than that for 200 ms in a row counts as the user speaking."""
    CALIBRATE, NEED, FLOOR, FACTOR = 12, 4, 0.08, 3.0

    def __init__(self):
        self.n, self.peak, self.run = 0, 0.0, 0

    def feed(self, rms: float) -> bool:
        self.n += 1
        if self.n <= self.CALIBRATE:
            self.peak = max(self.peak, rms)
            return False
        self.run = self.run + 1 if rms > max(self.FLOOR, self.peak * self.FACTOR) else 0
        if self.run >= self.NEED:
            self.run = 0
            return True
        return False


def _sd_out(sr: int):
    import sounddevice as sd
    out = sd.OutputStream(samplerate=sr, channels=1, dtype="float32")
    out.start()
    return out


def voice_args(core: "Friday", text: str, opts: dict | None = None) -> dict:
    """Kokoro arguments for a text: the user's chosen voice, speed and blend; Devanagari gets the Hindi voice."""
    g, o = core.settings.get, opts or {}
    voice = o.get("voice") or g("voice.kokoro_voice") or tts.DEFAULT_EN
    mix = o.get("mix", g("voice.kokoro_mix") or "")
    percent = float(o.get("mix_percent", g("voice.kokoro_mix_percent") or 0) or 0)
    if tts.is_hindi(text) and tts.lang_of(voice) != "hi":          # Devanagari needs a Hindi voice
        voice, mix, percent = g("voice.kokoro_voice_hi") or tts.DEFAULT_HI, "", 0
    return {"voice": voice, "speed": float(o.get("speed") or g("voice.speed") or 1.0), "mix": mix,
            "ratio": percent / 100}


class Speaker:
    def __init__(self, core: "Friday", engine: tts.Engine | None = None, open_out=None, sapi=None, mic: bool = True):
        self.core = core
        self.engine = engine or tts.Engine(core.paths.runtime / "models" / "kokoro")
        self._open_out, self._sapi, self._mic = open_out or _sd_out, sapi or self._sapi_say, mic
        self._text_q: queue.Queue = queue.Queue()
        self._audio_q: queue.Queue = queue.Queue(maxsize=3)
        self._lock = threading.Lock()
        self._gen = self._pending = 0
        self._t0 = 0.0
        self._stream = {"task": None, "spoken": [], "muted": False}
        self._monitor = None
        self.broken = ""                                  # why Kokoro is not being used
        self.stats = {"engine": "", "first_audio_s": None, "load_s": None, "stopped_by": ""}
        threading.Thread(target=self._synth_loop, daemon=True, name="friday-tts-synth").start()
        threading.Thread(target=self._play_loop, daemon=True, name="friday-tts-play").start()
        core.on("partial", self._on_partial)
        core.on("tick", lambda **_: self.engine.maybe_unload())

    # ---- what to say -------------------------------------------------------------------------
    @property
    def speaking(self) -> bool:
        return self._pending > 0

    def _put(self, pieces: list[str], opts: dict | None = None) -> None:
        if not pieces:
            return
        with self._lock:
            if self._pending == 0:
                self._t0, self.stats["first_audio_s"] = time.time(), None
            self._pending += len(pieces)
            gen = self._gen
        for p in pieces:
            self._text_q.put((gen, p, opts))
        self.core.emit("state")

    def _done(self) -> None:
        with self._lock:
            self._pending = max(0, self._pending - 1)
            idle = self._pending == 0
        if idle:
            self.core.emit("state")

    def say(self, text: str, opts: dict | None = None) -> None:
        self._put(tts.split_sentences(speakable(text)), opts)

    def _on_partial(self, task: str = "", text: str = "", **_) -> None:
        from friday import quiet
        cur = self.core.current
        if cur is not None and cur.id == task and cur.voice and not quiet.silences_voice(self.core) \
                and self.core.settings.get("voice.speak_replies", True) is not False:
            self.feed(task, text)

    def feed(self, task: str, text: str) -> None:
        st = self._stream
        if st["task"] != task:
            st = self._stream = {"task": task, "spoken": [], "muted": False}
        if st["muted"]:
            return
        done, _rest = tts.complete_sentences(speakable(text))
        new = [s for s in done if s not in st["spoken"]]
        st["spoken"] += new
        self._put(new)

    def finish(self, text: str) -> None:
        st, self._stream = self._stream, {"task": None, "spoken": [], "muted": False}
        if not st["muted"]:                               # after a barge-in the rest of that reply stays unspoken
            self._put([s for s in tts.split_sentences(speakable(text)) if s not in st["spoken"]])

    def stop(self, reason: str = "") -> bool:
        """Stop talking now. Queued sentences are dropped; the one playing ends within 50 ms."""
        with self._lock:
            was = self._pending > 0
            self._gen += 1
        if self._stream["task"] is not None:
            self._stream["muted"] = True
        if was:
            self.stats["stopped_by"] = reason
        return was

    def warm(self) -> None:
        """Push-to-talk just started: get the voice ready while the user is still talking (saves about 3 s)."""
        def run() -> None:
            try:
                if self.kokoro_ok() and not self.engine.loaded:
                    self.engine.synth("Hi.", **self.voice_for("Hi."))
            except Exception as e:  # noqa: BLE001 - say() will fall back to the Windows voice
                self.broken = f"{type(e).__name__}: {e}"[:200]
        if self.core.settings.get("voice.speak_replies", True) is not False:
            threading.Thread(target=run, daemon=True, name="friday-tts-warm").start()

    def preview(self, opts: dict, text: str = "") -> None:
        self.stop("preview")
        self.broken = ""
        hindi = tts.lang_of(str(opts.get("voice") or "")) == "hi"
        self.say(text or SAMPLE["hi" if hindi else "en"], opts)

    # ---- text -> audio -----------------------------------------------------------------------
    def kokoro_ok(self) -> bool:
        from friday import profiles                   # Phase 48: Eco uses the Windows voice (no model in RAM)
        return not self.broken and profiles.voice_engine(self.core) != "sapi" and self.engine.available()

    def voice_for(self, text: str, opts: dict | None = None) -> dict:
        return voice_args(self.core, text, opts)

    def play_audio(self, data: np.ndarray) -> None:
        """Play ready-made 24 kHz audio (a voice note). stop() and the hotkey silence it like speech."""
        self.stop("play")
        with self._lock:
            self._pending += 1
            gen, self._t0, self.stats["first_audio_s"] = self._gen, time.time(), None
        self.core.emit("state")
        self._audio_q.put((gen, ("pcm", np.asarray(data, dtype=np.float32))))

    def _synth_loop(self) -> None:
        while True:
            gen, text, opts = self._text_q.get()
            if gen != self._gen:
                self._done()
                continue
            item = ("sapi", text)
            if self.kokoro_ok():
                try:
                    item = ("pcm", self.engine.synth(text, **self.voice_for(text, opts)))
                    self.stats["load_s"] = round(self.engine.load_s, 2)
                except Exception as e:  # noqa: BLE001 — any Kokoro failure: say it with the Windows voice instead
                    self.broken = f"{type(e).__name__}: {e}"[:200]
                    self.core.notify("Friday", "The natural voice failed; using the Windows voice instead.")
            self._audio_q.put((gen, item))

    # ---- audio -> speakers -------------------------------------------------------------------
    def _play_loop(self) -> None:
        out = None
        while True:
            try:
                gen, (kind, data) = self._audio_q.get(timeout=1.0)
            except queue.Empty:
                if out is not None and not self.speaking:              # a second of silence: free the devices
                    out = self._close(out)
                continue
            try:
                if gen != self._gen:
                    continue
                self.stats["engine"] = "kokoro" if kind == "pcm" else "sapi"
                if kind == "sapi":
                    self._first_audio()
                    self._sapi(data, gen)
                else:
                    if out is None:
                        out = self._open_out(tts.SR)
                        self._start_monitor()
                    self._play(out, data, gen)
            except Exception:  # noqa: BLE001 — speech is best-effort (no audio device, device unplugged)
                out = self._close(out)
            finally:
                self._done()

    def _first_audio(self) -> None:
        if self.stats["first_audio_s"] is None:
            self.stats["first_audio_s"] = round(time.time() - self._t0, 2)

    def _play(self, out, data: np.ndarray, gen: int) -> None:
        data = np.concatenate([data, np.zeros(int(tts.SR * GAP_S), dtype=np.float32)])
        for i in range(0, len(data), BLOCK):
            if gen != self._gen:
                return
            if i == 0:
                self._first_audio()
            out.write(data[i:i + BLOCK].reshape(-1, 1))
            self.level = float(min(1.0, np.sqrt(np.mean(data[i:i + BLOCK] ** 2)) * 6))   # the panel's live waveform
            if (i // BLOCK) % 5 == 0:
                self.core.emit("speech_word")                          # the orb pulses while Friday talks

    def _close(self, out) -> None:
        for s in (out, self._monitor):
            try:
                if s is not None:
                    s.stop()
                    s.close()
            except Exception:  # noqa: BLE001
                pass
        self._monitor = None
        return None

    def _start_monitor(self) -> None:
        if not self._mic or self._monitor is not None or self.core.settings.get("voice.barge_in", True) is False:
            return
        det = BargeDetector()

        def on_audio(indata, frames, t, status) -> None:
            if self.speaking and det.feed(float(np.sqrt(np.mean(indata[:, 0] ** 2)))):
                threading.Thread(target=self.stop, args=("voice",), daemon=True).start()
        try:
            import sounddevice as sd
            self._monitor = sd.InputStream(samplerate=16000, channels=1, dtype="float32", blocksize=800,
                                           callback=on_audio)
            self._monitor.start()
        except Exception:  # noqa: BLE001 — no microphone: the hotkey still stops speech
            self._monitor = None

    def _sapi_say(self, text: str, gen: int) -> None:
        import pythoncom
        import pyttsx3
        pythoncom.CoInitialize()
        engine = pyttsx3.init()
        wanted = "hindi" if tts.is_hindi(text) else str(self.core.settings.get("voice.tts_voice", "") or "").lower()
        for v in engine.getProperty("voices") if wanted else ():
            if wanted in (v.name or "").lower() or (wanted == "hindi" and "hi-in" in (v.id or "").lower()):
                engine.setProperty("voice", v.id)
                break
        engine.setProperty("rate", int(self.core.settings.get("voice.rate", 185) or 185))

        def on_word(*a, **k) -> None:
            self.core.emit("speech_word")
            if gen != self._gen:
                engine.stop()
        engine.connect("started-word", on_word)
        engine.say(text)
        engine.runAndWait()
        engine.stop()
