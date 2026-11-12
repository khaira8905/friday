"""Phase 40: light voice modulation with numpy only (no ffmpeg, no scipy).

Pitch is changed without changing the pace by a simple trick: Kokoro is asked to speak slower (or faster) by the
pitch ratio, and the audio is then resampled by the same ratio, which restores the pace and shifts the pitch.
Effects are small filters on the finished audio. Everything works on mono float32 in -1..1.
"""
from __future__ import annotations

import numpy as np

EFFECTS = ("none", "robot", "radio", "deep", "chipmunk", "echo", "whisper")
EFFECT_LABELS = {"none": "No effect", "robot": "Robot", "radio": "Radio", "deep": "Deep", "chipmunk": "Chipmunk",
                 "echo": "Echo", "whisper": "Whisper-soft"}
EFFECT_PITCH = {"deep": -4.0, "chipmunk": 7.0}          # these two effects are pitch shifts
MIN_SPEED, MAX_SPEED = 0.5, 2.0                           # what Kokoro accepts


def plan(pitch: float = 0.0, speed: float = 1.0, effect: str = "none") -> tuple[float, float]:
    """(speed to ask Kokoro for, resample ratio afterwards) for a pitch shift in semitones at a speaking speed."""
    semis = max(-12.0, min(12.0, float(pitch) + EFFECT_PITCH.get(effect, 0.0)))
    ratio = 2.0 ** (semis / 12.0)
    return max(MIN_SPEED, min(MAX_SPEED, float(speed) / ratio)), ratio


def resample(x: np.ndarray, ratio: float) -> np.ndarray:
    """Play `ratio` times faster (shorter and higher). Linear interpolation is enough for speech."""
    if abs(ratio - 1.0) < 1e-3 or len(x) < 2:
        return x.astype(np.float32)
    n = max(1, int(len(x) / ratio))
    return np.interp(np.arange(n) * ratio, np.arange(len(x)), x).astype(np.float32)


def _band(x: np.ndarray, sr: int, lo: float, hi: float) -> np.ndarray:
    spec = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1.0 / sr)
    spec[(f < lo) | (f > hi)] = 0
    return np.fft.irfft(spec, len(x)).astype(np.float32)


def _envelope(x: np.ndarray, sr: int, ms: float = 12.0) -> np.ndarray:
    k = max(1, int(sr * ms / 1000))
    return np.convolve(np.abs(x), np.ones(k, dtype=np.float32) / k, mode="same")


def _robot(x: np.ndarray, sr: int) -> np.ndarray:
    t = np.arange(len(x)) / sr
    return (0.75 * x * np.sign(np.sin(2 * np.pi * 55 * t)) * np.abs(np.sin(2 * np.pi * 55 * t)) ** 0.3 + 0.25 * x)


def _radio(x: np.ndarray, sr: int) -> np.ndarray:
    y = np.tanh(_band(x, sr, 400, 3000) * 4.0)
    return y + np.random.default_rng(7).normal(0, 0.004, len(y))


def _echo(x: np.ndarray, sr: int) -> np.ndarray:
    d = int(sr * 0.24)
    y = np.concatenate([x, np.zeros(2 * d + sr // 4, dtype=np.float32)])
    y[d:d + len(x)] += 0.45 * x
    y[2 * d:2 * d + len(x)] += 0.2 * x
    return y


def _whisper(x: np.ndarray, sr: int) -> np.ndarray:
    noise = _band(np.random.default_rng(11).normal(0, 1, len(x)).astype(np.float32), sr, 800, 7000)
    return 2.2 * noise * _envelope(x, sr) + 0.12 * _band(x, sr, 1500, 8000)


_FX = {"robot": _robot, "radio": _radio, "echo": _echo, "whisper": _whisper}


def apply(x: np.ndarray, sr: int, effect: str = "none", ratio: float = 1.0) -> np.ndarray:
    """Resample by `ratio` (from plan()), run the effect, and level the result."""
    if effect not in EFFECTS:
        raise ValueError(f"unknown effect: {effect}")
    y = resample(np.asarray(x, dtype=np.float32), ratio)
    if effect in _FX and len(y):
        y = np.asarray(_FX[effect](y, sr), dtype=np.float32)
    peak = float(np.max(np.abs(y))) if len(y) else 0.0
    if peak > 0:
        y = y * ((0.45 if effect == "whisper" else 0.9) / peak)
    return y.astype(np.float32)
