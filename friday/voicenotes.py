"""Phase 40: voice notes. Text -> Kokoro (built-in voices only) -> optional effect -> OGG Opus file.

Notes live in FridayData/voice-notes with an index.json next to them and are deleted after 7 days unless starred.
There is no voice cloning: a note can only use a voice id from the Kokoro voices file, plus the user's presets
(a preset is just voice + blend + speed + pitch + effect).
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from friday import tts
from friday import voicefx as fx

if TYPE_CHECKING:
    from friday.core import Friday

KEEP_DAYS = 7
MAX_TEXT = 600
OPUS_RATE = 48000
BUILTIN = {"Friday": {}, "formal": {"voice": "bm_george", "speed": 0.92, "pitch": -1.0},
           "fun": {"voice": "af_bella", "speed": 1.08, "pitch": 2.0}}
PRESET_NAME = re.compile(r"^\w[\w \-]{0,23}$")
MAX_PRESETS = 20


class VoiceNoteError(Exception):
    pass


def encode_opus(pcm: np.ndarray, sr: int = tts.SR, bitrate: int = 32000) -> bytes:
    """Mono float audio -> OGG Opus bytes (what Telegram and WhatsApp use for voice messages). Uses PyAV, which is
    already installed for Whisper; no ffmpeg program is needed."""
    import av
    buf = io.BytesIO()
    with av.open(buf, "w", format="ogg") as c:
        st = c.add_stream("libopus", rate=OPUS_RATE)
        st.bit_rate, st.layout = bitrate, "mono"
        rs = av.AudioResampler(format="s16", layout="mono", rate=OPUS_RATE)
        frame = av.AudioFrame.from_ndarray(np.asarray(pcm, dtype=np.float32).reshape(1, -1), format="flt",
                                           layout="mono")
        frame.sample_rate = sr
        for f in list(rs.resample(frame)) + list(rs.resample(None)):
            for p in st.encode(f):
                c.mux(p)
        for p in st.encode(None):
            c.mux(p)
    return buf.getvalue()


def encode_wav(pcm: np.ndarray, sr: int = tts.SR) -> bytes:
    """The fallback when Opus encoding fails: 16-bit mono WAV."""
    import wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(np.asarray(pcm, dtype=np.float32), -1, 1) * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def decode(data: bytes, sr: int = tts.SR) -> np.ndarray:
    import av
    out: list[np.ndarray] = []
    with av.open(io.BytesIO(data)) as c:
        rs = av.AudioResampler(format="flt", layout="mono", rate=sr)
        for frame in c.decode(audio=0):
            out += [f.to_ndarray().reshape(-1) for f in rs.resample(frame)]
    return np.concatenate(out).astype(np.float32) if out else np.zeros(0, dtype=np.float32)


class VoiceNotes:
    def __init__(self, core: "Friday", engine=None):
        self.core = core
        self.folder: Path = core.paths.fridaydata / "voice-notes"
        self._engine = engine
        self._lock = threading.RLock()
        self._cleaned = 0.0
        core.on("tick", lambda **_: self.cleanup())

    # ---- voices and presets ------------------------------------------------------------------
    def engine(self):
        if self._engine is None:
            sp = getattr(self.core.services.get("voice"), "speaker", None)
            self._engine = sp.engine if sp else tts.Engine(self.core.paths.runtime / "models" / "kokoro")
        return self._engine

    def clean_opts(self, opts: dict | None) -> dict:
        """Only known keys, only Kokoro's own voice ids, numbers inside their ranges. Raises VoiceNoteError."""
        o, out = dict(opts or {}), {}
        known = {v["id"] for v in self.engine().voices()}
        for k in ("voice", "mix"):
            v = str(o.get(k) or "")
            if v and v not in known:
                raise VoiceNoteError(f"'{v}' is not one of the built-in voices")
            if v:
                out[k] = v
        try:
            if o.get("mix_percent"):
                out["mix_percent"] = min(100.0, max(0.0, float(o["mix_percent"])))
            if o.get("speed"):
                out["speed"] = round(min(2.0, max(0.5, float(o["speed"]))), 2)
            if o.get("pitch"):
                out["pitch"] = round(min(12.0, max(-12.0, float(o["pitch"]))), 1)
        except (TypeError, ValueError):
            raise VoiceNoteError("speed, pitch and blend must be numbers") from None
        effect = str(o.get("effect") or "none").lower().replace("whisper-soft", "whisper")
        if effect not in fx.EFFECTS:
            raise VoiceNoteError(f"effect must be one of: {', '.join(fx.EFFECTS)}")
        if effect != "none":
            out["effect"] = effect
        return out

    def presets(self) -> dict[str, dict]:
        user = self.core.state.get("voice_presets") or {}
        return {**BUILTIN, **{k: v for k, v in user.items() if isinstance(v, dict)}}

    def save_preset(self, name: str, opts: dict) -> dict:
        name = str(name or "").strip()
        if not PRESET_NAME.match(name):
            raise VoiceNoteError("a preset name is 1 to 24 letters, digits, spaces or dashes")
        user = dict(self.core.state.get("voice_presets") or {})
        if name not in user and len(user) >= MAX_PRESETS:
            raise VoiceNoteError(f"at most {MAX_PRESETS} saved presets")
        user[name] = self.clean_opts(opts)
        self.core.state.set("voice_presets", user)
        return user[name]

    def delete_preset(self, name: str) -> bool:
        user = dict(self.core.state.get("voice_presets") or {})
        found = user.pop(name, None) is not None
        self.core.state.set("voice_presets", user)
        return found

    def resolve(self, preset: str = "", over: dict | None = None) -> tuple[str, dict]:
        """(preset name, options) for a preset name (case-insensitive) with per-note overrides on top."""
        name, base = "Friday", {}
        if preset:
            match = [k for k in self.presets() if k.lower() == str(preset).strip().lower()]
            if not match:
                raise VoiceNoteError(f"no preset called '{preset}'. Presets: {', '.join(self.presets())}")
            name, base = match[0], self.presets()[match[0]]
        return name, self.clean_opts({**base, **{k: v for k, v in (over or {}).items() if v not in (None, "")}})

    # ---- text -> audio -----------------------------------------------------------------------
    def synth(self, text: str, opts: dict) -> np.ndarray:
        from friday.speech import speakable, voice_args
        eng = self.engine()
        if not eng.available():
            raise VoiceNoteError("the natural voice isn't installed yet (Settings > Speech > Download natural voice)")
        speed = float(opts.get("speed") or self.core.settings.get("voice.speed") or 1.0)
        effect = opts.get("effect", "none")
        kokoro_speed, ratio = fx.plan(float(opts.get("pitch") or 0), speed, effect)
        gap, parts = np.zeros(int(tts.SR * 0.12), dtype=np.float32), []
        for piece in tts.split_sentences(speakable(text)):
            parts += [eng.synth(piece, **voice_args(self.core, piece, {**opts, "speed": kokoro_speed})), gap]
        if not parts:
            raise VoiceNoteError("there is nothing to say")
        return fx.apply(np.concatenate(parts), tts.SR, effect, ratio)

    def make(self, text: str, preset: str = "", over: dict | None = None) -> dict:
        """Create (or reuse) the note for this text and voice. Returns its record."""
        text = " ".join(str(text or "").split())
        if not text:
            raise VoiceNoteError("the voice note has no text")
        if len(text) > MAX_TEXT:
            raise VoiceNoteError(f"voice notes are at most {MAX_TEXT} characters")
        name, opts = self.resolve(preset, over)
        g = self.core.settings.get
        key = [text, opts, g("voice.kokoro_voice"), g("voice.kokoro_voice_hi"), g("voice.kokoro_mix"),
               g("voice.kokoro_mix_percent"), g("voice.speed")]
        nid = hashlib.sha1(json.dumps(key, sort_keys=True, default=str).encode()).hexdigest()[:12]
        with self._lock:
            rec = self.get(nid)
            if rec and (self.folder / rec["file"]).is_file():
                return rec
            pcm = self.synth(text, opts)
            self.folder.mkdir(parents=True, exist_ok=True)
            try:
                blob, ext = encode_opus(pcm), "ogg"
            except Exception:   # noqa: BLE001  Opus encoder missing or broken: a plain WAV still plays everywhere
                blob, ext = encode_wav(pcm), "wav"
            fname = time.strftime("%Y%m%d-%H%M%S-") + nid + "." + ext
            (self.folder / fname).write_bytes(blob)
            rec = {"id": nid, "file": fname, "text": text, "preset": name, "opts": opts, "created": time.time(),
                   "seconds": round(len(pcm) / tts.SR, 1), "starred": False, "sent": []}
            self._save([r for r in self.all() if r["id"] != nid] + [rec])
        return rec

    # ---- the index ---------------------------------------------------------------------------
    def all(self) -> list[dict]:
        try:
            items = json.loads((self.folder / "index.json").read_text(encoding="utf-8"))
            return [r for r in items if isinstance(r, dict) and re.fullmatch(r"[0-9a-f]{12}", str(r.get("id")))
                    and re.fullmatch(r"[\w\-]+\.(?:ogg|wav)", str(r.get("file")))]
        except (OSError, ValueError):
            return []

    def _save(self, items: list[dict]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.folder / "index.json.tmp"
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.folder / "index.json")

    def get(self, nid: str) -> dict | None:
        return next((r for r in self.all() if r["id"] == nid), None)

    def data(self, nid: str) -> bytes:
        rec = self.get(nid)
        if not rec or not (self.folder / rec["file"]).is_file():
            raise VoiceNoteError("that voice note no longer exists")
        return (self.folder / rec["file"]).read_bytes()

    def update(self, nid: str, **changes) -> bool:
        with self._lock:
            items = self.all()
            hit = [r for r in items if r["id"] == nid]
            for r in hit:
                r.update(changes)
            if hit:
                self._save(items)
            return bool(hit)

    def mark_sent(self, nid: str, to: str, channel: str) -> None:
        rec = self.get(nid)
        if rec:
            self.update(nid, sent=(rec.get("sent") or []) + [{"to": to, "channel": channel, "t": time.time()}])

    def delete(self, nid: str) -> bool:
        with self._lock:
            items = self.all()
            hit = [r for r in items if r["id"] == nid]
            for r in hit:
                (self.folder / r["file"]).unlink(missing_ok=True)
            if hit:
                self._save([r for r in items if r["id"] != nid])
            return bool(hit)

    def cleanup(self, now: float | None = None, force: bool = False) -> int:
        """Delete notes older than 7 days unless starred (checked at most once an hour)."""
        now = now or time.time()
        if not force and now - self._cleaned < 3600:
            return 0
        self._cleaned = now
        limit = KEEP_DAYS * 86400
        with self._lock:
            items = self.all()
            old = [r for r in items if not r.get("starred") and now - float(r.get("created") or 0) > limit]
            for r in old:
                (self.folder / r["file"]).unlink(missing_ok=True)
            if old:
                self._save([r for r in items if r not in old])
            keep = {r["file"] for r in items if r not in old}
            if self.folder.is_dir():
                for f in list(self.folder.glob("*.ogg")) + list(self.folder.glob("*.wav")):              # files the index no longer knows about
                    if f.name not in keep and now - f.stat().st_mtime > limit:
                        f.unlink(missing_ok=True)
        return len(old)

    def play(self, nid: str) -> float:
        """Play a note on the laptop's speakers. Returns its length in seconds."""
        pcm = decode(self.data(nid))
        sp = getattr(self.core.services.get("voice"), "speaker", None)
        if sp is None:
            raise VoiceNoteError("sound isn't available in this session")
        sp.play_audio(pcm)
        return round(len(pcm) / tts.SR, 1)


def notes(core: "Friday") -> VoiceNotes:
    if "voicenotes" not in core.services:
        core.services["voicenotes"] = VoiceNotes(core)
    return core.services["voicenotes"]
