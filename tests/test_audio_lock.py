"""Fix of 2026-12-06: the daemon crashed inside PortAudio. Streams now open and close one at a time (friday/audio.py),
close() is safe twice, and push-to-talk's stop() is atomic, so the silence timer and the hotkey can't both close the
same stream. A fake sounddevice records any overlap."""
from __future__ import annotations

import sys
import threading
import time
import types

import pytest

from friday import audio


class FakeStream:
    active = 0
    overlaps = 0
    _lock = threading.Lock()

    def __init__(self, **kw):
        self.kw, self.calls = kw, []
        self._enter("init")

    @classmethod
    def _enter(cls, what):
        with cls._lock:
            cls.active += 1
            if cls.active > 1:
                cls.overlaps += 1
        time.sleep(0.01)                                 # long enough for a second thread to collide
        with cls._lock:
            cls.active -= 1

    def start(self):
        self.calls.append("start")
        self._enter("start")

    def stop(self):
        self.calls.append("stop")
        self._enter("stop")

    def close(self):
        self.calls.append("close")
        self._enter("close")


@pytest.fixture
def fake_sd(monkeypatch):
    mod = types.ModuleType("sounddevice")
    mod.InputStream = lambda **kw: FakeStream(**kw)
    mod.OutputStream = lambda **kw: FakeStream(**kw)
    monkeypatch.setitem(sys.modules, "sounddevice", mod)
    FakeStream.active = FakeStream.overlaps = 0
    return mod


def test_streams_never_open_or_close_at_the_same_time(fake_sd):
    streams = []

    def work():
        s = audio.open_input(samplerate=16000)
        streams.append(s)
        audio.close(s)
    ts = [threading.Thread(target=work) for _ in range(8)] + \
         [threading.Thread(target=lambda: audio.close(audio.open_output(24000))) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(10)
    assert FakeStream.overlaps == 0 and len(streams) == 8


def test_close_twice_is_harmless(fake_sd):
    s = audio.open_input(samplerate=16000)
    ts = [threading.Thread(target=audio.close, args=(s,)) for _ in range(6)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(5)
    assert s.calls == ["start", "stop", "close"]
    audio.close(None)


def test_push_to_talk_stop_from_two_threads_closes_once(core, fake_sd, monkeypatch):
    from friday import voice as voice_mod
    v = voice_mod.Voice(core)
    monkeypatch.setattr(v, "transcribe", lambda audio_: ("", "en"))
    monkeypatch.setattr(voice_mod.winsound, "MessageBeep", lambda *a: None)
    monkeypatch.setattr(v.speaker, "warm", lambda: None)
    monkeypatch.setattr(v, "load", lambda: None)
    v.start()
    stream = v._stream
    assert v.recording and stream.calls == ["start"]
    ts = [threading.Thread(target=v.stop) for _ in range(5)]          # silence timer + hotkey + ... at once
    for t in ts:
        t.start()
    for t in ts:
        t.join(5)
    assert not v.recording and stream.calls == ["start", "stop", "close"]
