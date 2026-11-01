"""Voice: push-to-talk speech-to-text (faster-whisper, CPU int8) and replies via Windows SAPI (pyttsx3).

- Ctrl+Alt+F or the panel's mic button toggles recording; recording also stops after ~1.5 s of silence
  once speech has started, or after voice.max_record_seconds.
- The Whisper model loads on first use and unloads after voice.unload_after_minutes idle (default 2).
- English, Hindi and Hinglish: Whisper detects the language; the brain answers in the same one.
- Audio is never written to disk.
"""
from __future__ import annotations

import gc
import queue
import re
import threading
import time
import winsound
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from friday.core import Friday

RATE = 16000
SILENCE_RMS = 0.012
SILENCE_STOP_S = 1.5
HINDI_LOOKALIKES = {"ur", "pa", "sd", "ne", "mr"}


def speakable(text: str) -> str:
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"[`*_#>\[\]|]", "", text)
    return re.sub(r"\s+", " ", text).strip()[:700]


class Voice:
    def __init__(self, core: "Friday"):
        self.core = core
        self.model = None
        self.model_size = str(core.settings.get("voice.whisper_model", "base"))
        self.last_used = 0.0
        self.recording = False
        self.speaking = False
        self._chunks: list[np.ndarray] = []
        self._stream = None
        self._lock = threading.Lock()
        self._heard_speech_at = 0.0
        self._quiet_since = 0.0
        self._started = 0.0
        self._tts_q: queue.Queue[str] = queue.Queue()
        threading.Thread(target=self._tts_loop, daemon=True, name="friday-tts").start()
        core.on("hotkeys", lambda bindings: bindings.__setitem__(
            core.settings.get("hotkeys.push_to_talk", "ctrl+alt+f"), self.toggle))
        core.on("message", self._on_message)
        core.on("tick", lambda **_: self.maybe_unload())

    # ---- speech to text ----------------------------------------------------------------------
    def load(self):
        with self._lock:
            if self.model is None:
                from faster_whisper import WhisperModel
                root = self.core.paths.runtime / "models"
                root.mkdir(parents=True, exist_ok=True)
                self.model = WhisperModel(self.model_size, device="cpu", compute_type="int8",
                                          download_root=str(root), cpu_threads=4)
            self.last_used = time.time()
            return self.model

    def unload(self) -> None:
        """Drop the Whisper model now (memory budget, Phase 35); it reloads on the next push-to-talk."""
        with self._lock:
            if self.model is not None and not self.recording:
                self.model = None
                gc.collect()

    def maybe_unload(self) -> None:
        minutes = float(self.core.settings.get("voice.unload_after_minutes", 2))
        with self._lock:
            if self.model is not None and not self.recording and time.time() - self.last_used > minutes * 60:
                self.model = None
                gc.collect()

    def transcribe(self, audio: np.ndarray) -> tuple[str, str]:
        model = self.load()
        segments, info = model.transcribe(audio, beam_size=1, vad_filter=True, condition_on_previous_text=False)
        text = " ".join(s.text.strip() for s in segments).strip()
        lang = info.language
        if lang in HINDI_LOOKALIKES:
            # Whisper often labels spoken Hindi/Hinglish as Urdu (Arabic script) or Punjabi; the user speaks
            # Hindi, English or Hinglish, so decode again as Hindi to get Devanagari the fast path understands.
            segments, _ = model.transcribe(audio, beam_size=1, vad_filter=True, condition_on_previous_text=False,
                                           language="hi")
            text, lang = " ".join(s.text.strip() for s in segments).strip(), "hi"
        self.last_used = time.time()
        return text, lang

    # ---- recording ---------------------------------------------------------------------------
    def toggle(self) -> None:
        if self.recording:
            self.stop()
        else:
            self.start()

    def start(self) -> None:
        import sounddevice as sd
        if self.recording:
            return
        self._chunks = []
        self._started = time.time()
        self._heard_speech_at = 0.0
        self._quiet_since = 0.0
        try:
            self._stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", callback=self._on_audio)
            self._stream.start()
        except Exception as e:  # noqa: BLE001 — no microphone, or it is busy
            self.core.notify("Friday", f"Microphone not available: {e}")
            return
        self.recording = True
        winsound.MessageBeep(winsound.MB_OK)
        self.core.emit("state")
        threading.Thread(target=self.load, daemon=True).start()   # warm the model while the user talks
        threading.Thread(target=self._watchdog, daemon=True).start()

    def _on_audio(self, indata, frames, t, status) -> None:
        chunk = indata[:, 0].copy()
        self._chunks.append(chunk)
        rms = float(np.sqrt(np.mean(chunk ** 2))) if len(chunk) else 0.0
        self.core.emit("voice_level", level=min(1.0, rms * 12))   # the orb's live waveform ring
        now = time.time()
        if rms > SILENCE_RMS:
            self._heard_speech_at = now
            self._quiet_since = 0.0
        elif self._heard_speech_at and not self._quiet_since:
            self._quiet_since = now

    def _watchdog(self) -> None:
        limit = float(self.core.settings.get("voice.max_record_seconds", 20))
        while self.recording:
            time.sleep(0.1)
            now = time.time()
            if now - self._started > limit or (self._quiet_since and now - self._quiet_since > SILENCE_STOP_S):
                self.stop()

    def stop(self) -> None:
        if not self.recording:
            return
        self.recording = False
        try:
            self._stream.stop()
            self._stream.close()
        except Exception:  # noqa: BLE001
            pass
        self._stream = None
        self.core.emit("state")
        audio = np.concatenate(self._chunks) if self._chunks else np.zeros(0, dtype=np.float32)
        self._chunks = []
        threading.Thread(target=self._finish, args=(audio,), daemon=True).start()

    def _finish(self, audio: np.ndarray) -> None:
        if len(audio) < RATE * 0.4:
            return
        try:
            text, _lang = self.transcribe(audio)
        except Exception as e:  # noqa: BLE001
            self.core.notify("Friday", f"Couldn't transcribe: {e}")
            return
        if text:
            self.core.submit(text, "desktop", voice=True)

    # ---- text to speech ----------------------------------------------------------------------
    def speak(self, text: str) -> None:
        """Speak without posting a chat message (used for the daily briefing). Quiet modes stay silent."""
        from friday import quiet
        if not quiet.silences_voice(self.core) and self.core.settings.get("voice.speak_replies", True) is not False:
            self.say(text)

    def _on_message(self, msg: dict, voice: bool = False) -> None:
        if voice and msg.get("role") == "friday" and self.core.settings.get("voice.speak_replies", True) is not False:
            self.say(msg["text"])

    def say(self, text: str) -> None:
        text = speakable(text)
        if text:
            self._tts_q.put(text)

    def _tts_loop(self) -> None:
        import pythoncom
        pythoncom.CoInitialize()
        while True:
            text = self._tts_q.get()
            try:
                import pyttsx3
                engine = pyttsx3.init()
                wanted = str(self.core.settings.get("voice.tts_voice", "") or "").lower()   # Phase 30: panel choice
                if wanted and not re.search(r"[ऀ-ॿ]", text):
                    for v in engine.getProperty("voices"):
                        if wanted in (v.name or "").lower():
                            engine.setProperty("voice", v.id)
                            break
                if re.search(r"[ऀ-ॿ]", text):
                    for v in engine.getProperty("voices"):
                        if "hindi" in (v.name or "").lower() or "hi-in" in (v.id or "").lower():
                            engine.setProperty("voice", v.id)
                            break
                engine.setProperty("rate", int(self.core.settings.get("voice.rate", 185) or 185))
                engine.connect("started-word", lambda *a, **k: self.core.emit("speech_word"))  # orb pulses per word
                self.speaking = True
                self.core.emit("state")
                engine.say(text)
                engine.runAndWait()
                engine.stop()
            except Exception:  # noqa: BLE001 — speech is best-effort
                pass
            finally:
                self.speaking = False
                self.core.emit("state")
