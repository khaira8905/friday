"""Phase 39: Kokoro-82M text to speech through ONNX Runtime on the CPU. No audio device in here (see speech.py).

Files (guardian-installed or downloaded by the user's click in Settings, both checked against the SHA-256 below):
  %LOCALAPPDATA%/Friday/models/kokoro/kokoro-v1.0.int8.onnx   92 MB
  %LOCALAPPDATA%/Friday/models/kokoro/voices-v1.0.bin          28 MB  (54 built-in voices; no other voices, no cloning)
The model loads on first use (about 1 s) and is dropped after IDLE_S without speech; unloading gives all of its
memory back. Text is synthesised one short piece at a time: memory grows with the length of a piece, not of a reply.
"""
from __future__ import annotations

import gc
import hashlib
import re
import threading
import time
import urllib.request
from pathlib import Path

import numpy as np

SR = 24000
IDLE_S = 180
MAX_PIECE = 170                      # characters per synthesis call
LOW_RAM_MB = 1500                    # less free memory than this at load: no arena (half the speed, 60 MB less)
URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
FILES = {"kokoro-v1.0.int8.onnx": "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb",
         "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"}
GROUPS = {"af": ("English (US), female", "en-us"), "am": ("English (US), male", "en-us"),
          "bf": ("English (UK), female", "en-gb"), "bm": ("English (UK), male", "en-gb"),
          "hf": ("Hindi, female", "hi"), "hm": ("Hindi, male", "hi")}
DEFAULT_EN, DEFAULT_HI = "af_heart", "hf_alpha"
DEVANAGARI = re.compile("[ऀ-ॿ]")
_END = re.compile("(?<=[.!?।…])[\"')\\]]*\\s+|\\n+")
_CLAUSE = re.compile("(?<=[,;:—])\\s+")


def is_hindi(text: str) -> bool:
    return bool(DEVANAGARI.search(text))


def lang_of(voice: str) -> str:
    return GROUPS.get(voice[:2], ("", "en-us"))[1]


def split_sentences(text: str, max_len: int = MAX_PIECE) -> list[str]:
    """Sentences, with long ones cut at commas and then at spaces, so every piece is at most max_len long."""
    out: list[str] = []
    for sent in (s.strip() for s in _END.split(text or "")):
        if not sent:
            continue
        parts, cur = [], ""
        for clause in (_CLAUSE.split(sent) if len(sent) > max_len else [sent]):
            while len(clause) > max_len:                         # no comma to cut at: cut at a space
                cut = clause.rfind(" ", 0, max_len)
                cut = cut if cut > max_len // 3 else max_len
                parts.append(clause[:cut].strip())
                clause = clause[cut:].strip()
            if cur and len(cur) + 1 + len(clause) > max_len:
                parts.append(cur)
                cur = clause
            else:
                cur = f"{cur} {clause}".strip()
        out.extend(p for p in parts + [cur] if p)
    return out


def complete_sentences(text: str) -> tuple[list[str], str]:
    """For streaming: the sentences that are certainly finished, and the unfinished rest."""
    m = None
    for m in _END.finditer(text):
        pass
    if m is None:
        return [], text
    return split_sentences(text[:m.end()]), text[m.end():]


def installed(folder: Path) -> bool:
    return all((Path(folder) / name).is_file() for name in FILES)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def download(folder: Path, progress=None) -> None:
    """Fetch the two files from the fixed URL; a file whose SHA-256 is wrong is deleted, never loaded."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name, want in FILES.items():
        dest = folder / name
        if dest.is_file() and sha256(dest) == want:
            continue
        part = dest.with_suffix(dest.suffix + ".part")
        with urllib.request.urlopen(URL + name, timeout=60) as r, open(part, "wb") as f:   # noqa: S310 — fixed https URL
            total, got = int(r.headers.get("Content-Length") or 0), 0
            for block in iter(lambda: r.read(1 << 18), b""):
                f.write(block)
                got += len(block)
                if progress:
                    progress(name, got, total)
        if sha256(part) != want:
            part.unlink(missing_ok=True)
            raise ValueError(f"{name}: the download does not match the expected checksum; nothing was installed")
        part.replace(dest)


class Engine:
    def __init__(self, folder: Path, idle_s: float = IDLE_S):
        self.folder, self.idle_s = Path(folder), idle_s
        self._k = None
        self._lock = threading.RLock()
        self._names: list[str] | None = None
        self.last_used = 0.0
        self.load_s = 0.0             # how long the last load took
        self.error = ""               # why the last load failed (the caller falls back to SAPI)

    @property
    def loaded(self) -> bool:
        return self._k is not None

    def available(self) -> bool:
        return installed(self.folder)

    def voices(self) -> list[dict]:
        """English and Hindi voices from the voices file, without loading the model."""
        if self._names is None:
            try:
                with np.load(self.folder / "voices-v1.0.bin") as z:
                    self._names = sorted(z.files)
            except (OSError, ValueError):
                return []
        return [{"id": n, "name": n[3:].title(), "group": GROUPS[n[:2]][0], "lang": GROUPS[n[:2]][1]}
                for n in self._names if n[:2] in GROUPS]

    def load(self):
        with self._lock:
            if self._k is None:
                import onnxruntime as ort
                import psutil
                from kokoro_onnx import Kokoro
                t = time.time()
                roomy = psutil.virtual_memory().available / 2 ** 20 >= LOW_RAM_MB
                so = ort.SessionOptions()
                so.enable_cpu_mem_arena = so.enable_mem_pattern = roomy
                so.intra_op_num_threads, so.inter_op_num_threads = 4, 1
                so.log_severity_level = 3
                sess = ort.InferenceSession(str(self.folder / "kokoro-v1.0.int8.onnx"), so,
                                            providers=["CPUExecutionProvider"])
                self._k = Kokoro.from_session(sess, str(self.folder / "voices-v1.0.bin"))
                self.load_s = time.time() - t
            self.last_used = time.time()
            return self._k

    def unload(self) -> bool:
        with self._lock:
            if self._k is None:
                return False
            self._k = None
        gc.collect()
        return True

    def maybe_unload(self, now: float | None = None) -> bool:
        if self._k is not None and (now or time.time()) - self.last_used > self.idle_s:
            return self.unload()
        return False

    def _known(self, voice: str) -> bool:
        return any(v["id"] == voice for v in self.voices())

    def style(self, voice: str, mix: str = "", ratio: float = 0.0):
        """A built-in voice, or a blend of two built-in voices (ratio = share of the second one, 0..1)."""
        k = self.load()
        if not self._known(voice):
            raise ValueError(f"unknown voice {voice!r}")
        ratio = min(1.0, max(0.0, float(ratio or 0)))
        if not mix or mix == voice or ratio == 0 or not self._known(mix):
            return voice
        return (k.get_voice_style(voice) * (1 - ratio) + k.get_voice_style(mix) * ratio).astype(np.float32)

    def synth(self, text: str, voice: str = DEFAULT_EN, speed: float = 1.0, mix: str = "", ratio: float = 0.0):
        """One short piece of text -> float32 mono samples at SR."""
        with self._lock:
            k = self.load()
            samples, _sr = k.create(text, voice=self.style(voice, mix, ratio), speed=min(2.0, max(0.5, float(speed))),
                                    lang=lang_of(voice))
            self.last_used = time.time()
        return np.asarray(samples, dtype=np.float32).reshape(-1)


if __name__ == "__main__":
    import sys

    from friday.paths import Paths
    target = Paths().runtime / "models" / "kokoro"
    if "--download" in sys.argv:
        download(target, lambda n, got, total: print(f"\r{n} {got >> 20}/{total >> 20} MB", end=""))
        print()
    print(f"{target}: {'installed' if installed(target) else 'not installed (run with --download)'}")
