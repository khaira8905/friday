"""Phase 39: Kokoro voice. Sentence streaming, barge-in, voice choice, SAPI fallback, idle unload."""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from friday import prefs, tts
from friday.paths import Paths
from friday.speech import BargeDetector, Speaker, speakable

REAL = Paths().runtime / "models" / "kokoro"


class FakeEngine:
    """Stands in for tts.Engine: 0.1 s of audio per piece, records what it was asked for."""
    def __init__(self, fail=False, installed=True):
        self.calls, self.fail, self._installed, self.load_s, self.loaded = [], fail, installed, 0.0, False
        self.unloads = 0

    def available(self):
        return self._installed

    def voices(self):
        return [{"id": i, "name": i[3:], "group": "g", "lang": tts.lang_of(i)} for i in ("af_heart", "am_adam", "hf_alpha")]

    def synth(self, text, voice="af_heart", speed=1.0, mix="", ratio=0.0):
        if self.fail:
            raise RuntimeError("model file is broken")
        self.calls.append({"text": text, "voice": voice, "speed": speed, "mix": mix, "ratio": ratio})
        return np.full(2400, 0.1, dtype=np.float32)

    def maybe_unload(self, now=None):
        self.unloads += 1

    def unload(self):
        self.loaded = False


class FakeOut:
    def __init__(self, delay=0.0):
        self.blocks, self.delay, self.closed = 0, delay, False

    def write(self, data):
        assert data.dtype == np.float32 and data.shape[1] == 1
        self.blocks += 1
        time.sleep(self.delay)

    def stop(self):
        pass

    def close(self):
        self.closed = True


def make(core, engine=None, delay=0.0):
    out, said = FakeOut(delay), []
    sp = Speaker(core, engine=engine or FakeEngine(), open_out=lambda sr: out,
                 sapi=lambda text, gen: said.append(text), mic=False)
    return sp, out, said


def wait_idle(sp, timeout=5.0):
    end = time.time() + timeout
    while sp.speaking and time.time() < end:
        time.sleep(0.01)
    assert not sp.speaking


# ---- text ------------------------------------------------------------------------------------------------------
def test_split_sentences_english_and_hindi():
    assert tts.split_sentences("Hello there. How are you? Fine!") == ["Hello there.", "How are you?", "Fine!"]
    assert tts.split_sentences("नमस्ते। आप कैसे हैं? ठीक") == ["नमस्ते।", "आप कैसे हैं?", "ठीक"]
    assert tts.split_sentences("line one\nline two") == ["line one", "line two"]
    assert tts.split_sentences("") == [] and tts.split_sentences("   ") == []


def test_long_sentences_are_cut_into_short_pieces():
    long = ", ".join(["this clause is about forty characters ok"] * 8) + "."
    pieces = tts.split_sentences(long)
    assert len(pieces) > 1 and all(len(p) <= tts.MAX_PIECE for p in pieces)
    assert "".join(pieces).replace(" ", "") == long.replace(" ", "")
    assert all(len(p) <= tts.MAX_PIECE for p in tts.split_sentences("x" * 400))


def test_complete_sentences_keeps_the_unfinished_tail():
    assert tts.complete_sentences("First one. Second o") == (["First one."], "Second o")
    assert tts.complete_sentences("No end yet") == ([], "No end yet")
    assert tts.complete_sentences("Done. ")[0] == ["Done."]


def test_speakable_keeps_line_breaks_as_sentence_ends():
    assert speakable("**Done**: see https://arxiv.org/abs/1 `now`") == "Done: see a link now"
    assert tts.split_sentences(speakable("- first item\n- second item")) == ["- first item", "- second item"]


def test_language_of_a_voice():
    assert tts.lang_of("hf_alpha") == "hi" and tts.lang_of("bm_george") == "en-gb" and tts.lang_of("af_heart") == "en-us"
    assert tts.is_hindi("नमस्ते") and not tts.is_hindi("namaste")


# ---- barge-in --------------------------------------------------------------------------------------------------
def test_barge_detector_ignores_fridays_own_voice_and_hears_the_user():
    d = BargeDetector()
    assert not any(d.feed(0.03) for _ in range(40))                 # Friday's own voice in the microphone
    assert not any(d.feed(0.2) for _ in range(3))                   # a click: too short
    assert not d.feed(0.01)
    assert [d.feed(0.2) for _ in range(4)] == [False, False, False, True]
    quiet_room = BargeDetector()
    for _ in range(12):
        quiet_room.feed(0.001)
    assert not any(quiet_room.feed(0.05) for _ in range(10))        # below the floor: keyboard, fan


def test_stop_drops_what_is_queued(core):
    sp, out, _ = make(core, delay=0.02)
    sp.say("One. Two. Three. Four. Five. Six.")
    time.sleep(0.15)
    assert sp.speaking and sp.stop("hotkey")
    wait_idle(sp, 2.0)
    assert out.blocks < 6 * 7 and sp.stats["stopped_by"] == "hotkey"
    assert sp.stop() is False
    sp.say("Again.")                                                # still works after a stop
    wait_idle(sp)
    assert sp.engine.calls[-1]["text"] == "Again."


def test_hotkey_stops_speech_before_recording(core, monkeypatch):
    from friday.voice import Voice
    v = Voice(core)
    stopped = []
    monkeypatch.setattr(v.speaker, "stop", lambda reason="": stopped.append(reason))
    import sounddevice as sd
    monkeypatch.setattr(sd, "InputStream", lambda **k: (_ for _ in ()).throw(OSError("no mic in tests")))
    v.start()
    assert stopped == ["hotkey"] and not v.recording


# ---- speaking --------------------------------------------------------------------------------------------------
def test_say_plays_each_sentence_and_reports_first_audio(core):
    states = []
    core.on("state", lambda **_: states.append(1))
    sp, out, said = make(core)
    sp.say("Hello there. Second sentence.")
    assert sp.speaking
    wait_idle(sp)
    assert [c["text"] for c in sp.engine.calls] == ["Hello there.", "Second sentence."]
    assert out.blocks >= 4 and said == [] and sp.stats["engine"] == "kokoro"
    assert sp.stats["first_audio_s"] is not None and sp.stats["first_audio_s"] < 2
    assert len(states) >= 2                                         # the orb is told when speech starts and ends


def test_voice_speed_and_blend_come_from_settings(core):
    for k, val in (("voice.kokoro_voice", "am_adam"), ("voice.kokoro_mix", "af_heart"), ("voice.kokoro_mix_percent", 30),
                   ("voice.speed", 1.3), ("voice.kokoro_voice_hi", "hf_alpha")):
        prefs.set_pref(core, k, val)
    sp, _, _ = make(core)
    sp.say("English here. नमस्ते दोस्त।")
    wait_idle(sp)
    en, hi = sp.engine.calls
    assert en == {"text": "English here.", "voice": "am_adam", "speed": 1.3, "mix": "af_heart", "ratio": 0.3}
    assert hi["voice"] == "hf_alpha" and hi["mix"] == "" and hi["ratio"] == 0
    sp.preview({"voice": "af_heart", "speed": 0.8, "mix": "", "mix_percent": 0})
    wait_idle(sp)
    assert sp.engine.calls[-1]["voice"] == "af_heart" and sp.engine.calls[-1]["speed"] == 0.8


@pytest.mark.parametrize("key,bad", [("voice.kokoro_voice", "../../evil"), ("voice.kokoro_voice", "C:\\my_clone.bin"),
                                     ("voice.engine", "cloud"), ("voice.speed", 5), ("voice.kokoro_mix_percent", 150),
                                     ("voice.kokoro_mix", "https://x/voice")])
def test_voice_prefs_reject_anything_but_built_in_ids(core, key, bad):
    with pytest.raises(ValueError):
        prefs.set_pref(core, key, bad)


def test_streaming_speaks_finished_sentences_once(core):
    sp, _, _ = make(core)
    sp.feed("t1", "Sure, the mee")
    assert sp.engine.calls == [] and not sp.speaking
    sp.feed("t1", "Sure, the meeting is at five. I'll rem")
    sp.feed("t1", "Sure, the meeting is at five. I'll remind you.")
    sp.finish("Sure, the meeting is at five. I'll remind you.")
    wait_idle(sp)
    assert [c["text"] for c in sp.engine.calls] == ["Sure, the meeting is at five.", "I'll remind you."]
    sp.finish("A reply that was never streamed.")
    wait_idle(sp)
    assert sp.engine.calls[-1]["text"] == "A reply that was never streamed."


def test_partial_events_are_spoken_only_for_the_current_voice_task(core):
    sp, _, _ = make(core)
    core.current = SimpleNamespace(id="t9", voice=False)
    core.emit("partial", task="t9", text="Typed request. Not spoken. ")
    core.current = SimpleNamespace(id="t9", voice=True)
    core.emit("partial", task="other", text="Another task. ")
    assert sp.engine.calls == [] and not sp.speaking
    core.emit("partial", task="t9", text="Spoken now. And mo")
    wait_idle(sp)
    assert [c["text"] for c in sp.engine.calls] == ["Spoken now."]
    core.current = None


def test_after_barge_in_the_rest_of_the_reply_stays_unspoken(core):
    sp, _, _ = make(core, delay=0.02)
    sp.feed("t1", "First sentence. Sec")
    time.sleep(0.05)
    sp.stop("voice")
    sp.feed("t1", "First sentence. Second sentence. ")
    sp.finish("First sentence. Second sentence. Third.")
    wait_idle(sp)
    assert [c["text"] for c in sp.engine.calls] == ["First sentence."]
    sp.finish("The next reply is spoken.")
    wait_idle(sp)
    assert sp.engine.calls[-1]["text"] == "The next reply is spoken."


# ---- fallback --------------------------------------------------------------------------------------------------
def test_falls_back_to_the_windows_voice_when_kokoro_fails(core):
    notes = []
    core.notify = lambda title, body, **k: notes.append(body)
    sp, out, said = make(core, engine=FakeEngine(fail=True))
    sp.say("One. Two.")
    wait_idle(sp)
    assert said == ["One.", "Two."] and out.blocks == 0 and sp.stats["engine"] == "sapi"
    assert "RuntimeError" in sp.broken and len(notes) == 1          # told once, not per sentence


def test_windows_voice_when_not_installed_or_chosen(core):
    sp, _, said = make(core, engine=FakeEngine(installed=False))
    sp.say("Hello.")
    wait_idle(sp)
    assert said == ["Hello."] and sp.engine.calls == []
    prefs.set_pref(core, "voice.engine", "sapi")
    sp2, _, said2 = make(core)
    sp2.say("Hello.")
    wait_idle(sp2)
    assert said2 == ["Hello."] and sp2.engine.calls == []


def test_tick_lets_the_engine_unload_and_the_budget_can_force_it(core):
    from friday import membudget
    sp, _, _ = make(core)
    core.emit("tick")
    assert sp.engine.unloads == 1
    sp.warm()                                                       # push-to-talk: the voice gets ready early
    time.sleep(0.2)
    assert [c["text"] for c in sp.engine.calls] == ["Hi."] and not sp.speaking
    core.services["voice"] = SimpleNamespace(speaker=sp, recording=False, unload=lambda: None)
    sp.engine.loaded = True
    dict(membudget.trims(core))["voice model"]()
    assert sp.engine.loaded is False


def test_engine_unloads_after_idle_without_loading_anything(tmp_path):
    e = tts.Engine(tmp_path, idle_s=180)
    assert not e.available() and e.voices() == [] and not e.loaded
    e._k, e.last_used = object(), 1000.0
    assert not e.maybe_unload(now=1100.0) and e.loaded
    assert e.maybe_unload(now=1181.0) and not e.loaded and not e.unload()


def test_download_refuses_a_file_with_the_wrong_checksum(tmp_path, monkeypatch):
    class Resp:
        headers = {"Content-Length": "4"}

        def __init__(self):
            self.data = [b"evil", b""]

        def read(self, n):
            return self.data.pop(0)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(tts.urllib.request, "urlopen", lambda url, timeout=0: Resp())
    with pytest.raises(ValueError, match="checksum"):
        tts.download(tmp_path)
    assert list(tmp_path.iterdir()) == [] and not tts.installed(tmp_path)


# ---- panel routes ----------------------------------------------------------------------------------------------
def test_panel_routes_list_preview_and_stop(core):
    from friday import webapi
    webapi.load_all()
    assert webapi.POST["/api/voice/preview"](core, {"voice": "af_heart"})["ok"] is False     # no voice service
    sp, _, _ = make(core)
    core.services["voice"] = SimpleNamespace(speaker=sp)
    got = webapi.GET["/api/voices"](core, {})
    assert [v["id"] for v in got["kokoro"]] == ["af_heart", "am_adam", "hf_alpha"] and got["installed"] is True
    assert webapi.POST["/api/voice/preview"](core, {"voice": "zz_cloned"}) == {"ok": False, "error": "unknown voice"}
    assert not webapi.POST["/api/voice/preview"](core, {"voice": "af_heart", "mix": "someone.bin"})["ok"]
    r = webapi.POST["/api/voice/preview"](core, {"voice": "hf_alpha", "speed": 9})
    assert r == {"ok": True, "engine": "kokoro"}
    wait_idle(sp)
    last = sp.engine.calls[-1]
    assert last["voice"] == "hf_alpha" and last["speed"] == 2.0 and tts.is_hindi(last["text"])
    assert webapi.POST["/api/voice/stop"](core, {}) == {"ok": True, "stopped": False}


def test_doctor_has_a_voice_line(core):
    from friday import doctor
    res = {n: (s, d) for s, n, d in doctor.run(core)}
    assert res["voice"][0] == "WARN" and "not installed" in res["voice"][1]      # the sandbox has no model files


# ---- the real model (python -m pytest -m live tests/test_tts.py) ---------------------------------------------------
@pytest.mark.live
def test_kokoro_speaks_english_and_hindi_and_gives_memory_back():
    import psutil
    if not tts.installed(REAL):
        pytest.skip("Kokoro files are not installed")
    me = psutil.Process()
    before = me.memory_info().rss
    e = tts.Engine(REAL)
    assert {"af_heart", "hf_alpha"} <= {v["id"] for v in e.voices()} and not e.loaded
    en = e.synth("Hello, this is Friday.", "af_heart")
    hi = e.synth("नमस्ते, मैं फ्राइडे हूँ।", "hf_alpha")
    mixed = e.synth("A blend of two voices.", "af_heart", 1.2, "am_adam", 0.5)
    for audio in (en, hi, mixed):
        assert audio.dtype == np.float32 and len(audio) > tts.SR * 0.5 and float(np.abs(audio).max()) > 0.05
    with pytest.raises(ValueError):
        e.synth("x", "zz_nobody")
    assert e.unload() and not e.loaded
    assert (me.memory_info().rss - before) / 2 ** 20 < 150                       # unloading gives the memory back


@pytest.mark.live
def test_first_audio_comes_before_the_reply_is_fully_synthesised(core):
    if not tts.installed(REAL):
        pytest.skip("Kokoro files are not installed")
    out = FakeOut()
    sp = Speaker(core, engine=tts.Engine(REAL), open_out=lambda sr: out, mic=False)
    done = threading.Event()
    sp.say("Short opener. " + "Then a much longer sentence follows, with several clauses in it. " * 4)
    while sp.stats["first_audio_s"] is None and not done.wait(0.02):
        pass
    assert sp.speaking and sp.stats["first_audio_s"] < 4                           # includes the model load
    sp.stop()
    wait_idle(sp, 15)
