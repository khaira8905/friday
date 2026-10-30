"""Phase 5: voice."""
from __future__ import annotations

import time
import wave

import numpy as np
import pytest

from friday.voice import RATE, Voice, speakable


@pytest.fixture
def voice(core):
    return Voice(core)


def test_speakable_strips_links_and_markdown():
    assert speakable("**Done**: see https://arxiv.org/abs/1 `now`") == "Done: see a link now"


def test_push_to_talk_hotkey_registered(core, voice):
    bindings: dict = {}
    core.emit("hotkeys", bindings=bindings)
    assert bindings["ctrl+alt+f"] == voice.toggle


def test_model_unloads_when_idle(voice):
    voice.model = object()
    voice.last_used = time.time() - 600
    voice.maybe_unload()
    assert voice.model is None


def test_transcript_becomes_a_voice_task(core, voice, monkeypatch):
    monkeypatch.setattr(voice, "transcribe", lambda audio: ("kitne baje hain", "hi"))
    sent = []
    monkeypatch.setattr(core, "submit", lambda text, channel, voice=False: sent.append((text, channel, voice)))
    voice._finish(np.zeros(RATE, dtype=np.float32))
    assert sent == [("kitne baje hain", "desktop", True)]


def test_short_noise_is_ignored(core, voice, monkeypatch):
    monkeypatch.setattr(core, "submit", lambda *a, **k: pytest.fail("should not submit"))
    voice._finish(np.zeros(RATE // 10, dtype=np.float32))


def test_replies_to_voice_requests_are_spoken(core, voice, monkeypatch):
    spoken = []
    monkeypatch.setattr(voice, "say", spoken.append)
    core.say("typed reply", voice=False)
    core.say("spoken reply", voice=True)
    assert spoken == ["spoken reply"]


@pytest.mark.live
def test_whisper_round_trip(core, tmp_path):
    import pyttsx3
    wav = tmp_path / "speech.wav"
    engine = pyttsx3.init()
    engine.save_to_file("What is the weather like today", str(wav))
    engine.runAndWait()
    with wave.open(str(wav)) as w:
        rate, data = w.getframerate(), w.readframes(w.getnframes())
        channels = w.getnchannels()
    audio = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    audio = np.interp(np.arange(0, len(audio), rate / RATE), np.arange(len(audio)), audio).astype(np.float32)
    v = Voice(core)
    v.model_size = "tiny"
    text, lang = v.transcribe(audio)
    assert lang == "en" and "weather" in text.lower()
