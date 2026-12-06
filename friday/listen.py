"""Phase 51: one microphone stream for the wake word and the double-clap launcher. Both are OFF by default.

- Wake word: openWakeWord with the pre-trained "Hey Jarvis" model (ONNX, %LOCALAPPDATA%\\Friday\\models\\wake). A custom
  "Hey Friday" model needs training on a GPU with large datasets, so it isn't made here. Saying it starts push-to-talk.
- Double clap: ClapDetector below (pure numpy) on the same audio. Two sharp claps 0.2-0.8 s apart open the workspace.
- The stream is only open while one of them is on, the power profile allows it (not in Eco), Friday isn't recording
  push-to-talk, and no other app is using the microphone (a call or meeting): Windows' own record of microphone use
  (CapabilityAccessManager, readable without admin) is checked every few seconds. The orb shows a mic dot while
  listening. Audio is never stored: each 80 ms chunk is looked at and dropped. Measured: ~2.5 % of one core.
"""
from __future__ import annotations

import threading
import time
import winreg
from pathlib import Path
from typing import TYPE_CHECKING, Callable

import numpy as np

if TYPE_CHECKING:
    from friday.core import Friday

RATE, CHUNK = 16000, 1280
WAKE_MODEL = "hey_jarvis_v0.1"
WAKE_SCORE = 0.5
MIC_KEY = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"


class ClapDetector:
    """Two short, sharp, loud onsets (claps) 0.2-0.8 s apart, then a cooldown. Speech and music rarely do that: an
    onset must be far above the background level and very peaky (crest factor), and a third onset cancels the pair."""

    def __init__(self, ratio: float = 6.0, floor: float = 0.08, crest: float = 4.0, gap=(0.2, 0.8),
                 cooldown: float = 10.0):
        self.ratio, self.floor, self.crest, self.gap, self.cooldown = ratio, floor, crest, gap, cooldown
        self.bg = 0.01
        self.onsets: list[float] = []
        self.loud = False
        self.last_fire = -1e9

    def feed(self, chunk: np.ndarray, t: float) -> bool:
        x = chunk.astype(np.float32) / (32768.0 if chunk.dtype == np.int16 else 1.0)
        fired = False
        for i, f in enumerate(np.array_split(x, 4)):                       # 20 ms frames
            ft = t + i * 0.02
            rms = float(np.sqrt(np.mean(f * f)) + 1e-9)
            peak = float(np.max(np.abs(f)))
            onset = peak >= self.floor and rms > self.ratio * self.bg and peak / rms >= self.crest and not self.loud
            self.loud = rms > self.ratio * self.bg
            if not self.loud:
                self.bg = 0.95 * self.bg + 0.05 * rms                       # follow the room's background level
            if onset:
                self.onsets = [o for o in self.onsets if ft - o <= self.gap[1] + 0.3] + [ft]
            waited = ft - self.onsets[-1] if self.onsets else 0.0
            settle = max(0.3, 1.2 * (self.onsets[-1] - self.onsets[-2])) if len(self.onsets) >= 2 else self.gap[1]
            if self.onsets and waited > settle:          # a pair, then quiet for a bit longer than its own gap
                if len(self.onsets) == 2 and self.gap[0] <= self.onsets[1] - self.onsets[0] <= self.gap[1] \
                        and ft - self.last_fire >= self.cooldown:
                    fired, self.last_fire = True, ft
                self.onsets = []
        return fired


def mic_in_use_by_others(skip=("python", "pythonw")) -> bool:
    """Is another app using the microphone right now (a call, a meeting, a recorder)?"""
    def busy(key) -> bool:
        try:
            return winreg.QueryValueEx(key, "LastUsedTimeStop")[0] == 0 and \
                winreg.QueryValueEx(key, "LastUsedTimeStart")[0] > 0
        except OSError:
            return False

    def walk(path: str, nonpackaged: bool) -> bool:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
                i = 0
                while True:
                    try:
                        name = winreg.EnumKey(k, i)
                    except OSError:
                        return False
                    i += 1
                    if name == "NonPackaged":
                        continue
                    if nonpackaged and Path(name.replace("#", "\\")).stem.lower() in skip:
                        continue
                    with winreg.OpenKey(k, name) as sub:
                        if busy(sub):
                            return True
        except OSError:
            return False
    return walk(MIC_KEY, False) or walk(MIC_KEY + r"\NonPackaged", True)


def model_dir(core: "Friday") -> Path:
    return core.paths.runtime / "models" / "wake"


class Listener:
    def __init__(self, core: "Friday", on_wake: Callable[[], None], on_clap: Callable[[], None]):
        self.core, self.on_wake, self.on_clap = core, on_wake, on_clap
        self.thread: threading.Thread | None = None
        self.stop_ev = threading.Event()
        self.listening = False
        self.clap = ClapDetector()
        self.model = None
        self.last_wake = 0.0

    def wants(self) -> tuple[bool, bool]:
        from friday import profiles
        s = self.core.settings
        wake = bool(s.get("wake.enabled", False)) and profiles.allows(self.core, "wake")
        clap = bool(s.get("clap.enabled", False)) and profiles.allows(self.core, "clap")
        return wake, clap

    def blocked(self) -> bool:
        voice = self.core.services.get("voice")
        return bool(getattr(voice, "recording", False)) or self.core.paused or mic_in_use_by_others()

    def check(self) -> None:
        """Start or stop the stream to match the settings (called on state changes and the tick)."""
        on = any(self.wants())
        if on and not (self.thread and self.thread.is_alive()):
            self.stop_ev.clear()
            self.thread = threading.Thread(target=self._run, daemon=True, name="friday-wake")
            self.thread.start()
        elif not on and self.thread and self.thread.is_alive():
            self.stop_ev.set()

    def _load(self):
        if self.model is None:
            from openwakeword.model import Model
            d = model_dir(self.core)
            self.model = Model(wakeword_models=[str(d / f"{WAKE_MODEL}.onnx")], inference_framework="onnx",
                               melspec_model_path=str(d / "melspectrogram.onnx"),
                               embedding_model_path=str(d / "embedding_model.onnx"))
        return self.model

    def _set(self, on: bool) -> None:
        if on != self.listening:
            self.listening = on
            self.core.emit("mic_listening", on=on)

    def _run(self) -> None:
        from friday import audio
        try:
            while not self.stop_ev.is_set():
                if self.blocked():
                    self._set(False)
                    self.stop_ev.wait(3)
                    continue
                wake, clap = self.wants()
                model = self._load() if wake else None
                stream = audio.open_input(samplerate=RATE, channels=1, dtype="int16", blocksize=CHUNK)
                try:
                    self._set(True)
                    checked = time.monotonic()
                    while not self.stop_ev.is_set():
                        data, _ = stream.read(CHUNK)
                        x = data[:, 0]
                        now = time.monotonic()
                        if model is not None:
                            score = float(list(model.predict(x).values())[0])
                            if score >= WAKE_SCORE and now - self.last_wake > 3:
                                self.last_wake = now
                                threading.Thread(target=self.on_wake, daemon=True).start()
                                break                                    # free the mic for push-to-talk
                        if clap and self.clap.feed(x, now):
                            threading.Thread(target=self.on_clap, daemon=True).start()
                        if now - checked > 4:
                            checked = now
                            if self.blocked() or self.wants() != (wake, clap):
                                break
                finally:
                    audio.close(stream)
                self._set(False)
                self.stop_ev.wait(1.5)
        except Exception as e:  # noqa: BLE001 — no microphone, a driver hiccup: stop quietly, log it
            self.core.audit.log("listen", {}, "-", "error", f"{type(e).__name__}: {e}"[:200], origin="system")
        finally:
            self._set(False)


def install(core: "Friday", on_wake: Callable[[], None], on_clap: Callable[[], None]) -> Listener:
    listener = Listener(core, on_wake, on_clap)
    core.services["listener"] = listener
    for ev in ("state", "profile", "tick"):
        core.on(ev, lambda **_: listener.check())
    listener.check()
    return listener
