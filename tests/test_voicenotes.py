"""Phase 40: voice notes. Effects, OGG Opus, the store (7 days unless starred), presets, sending under the
message permissions, and the rule that only built-in voices can ever be used."""
from __future__ import annotations

import base64
import email
import json
import time
from email import policy as email_policy

import numpy as np
import pytest

from friday import permissions as P
from friday import voicefx
from friday.contacts import contacts
from friday.core import Task
from friday.tools.base import REGISTRY, needs_network
from friday.voicenotes import VoiceNoteError, VoiceNotes, decode, encode_opus
from tests.conftest import call, call_async, text, wait_pending
from tests.test_tts import FakeEngine

ANSH = {"name": "Ansh Mehta", "nicknames": ["Ansh"], "whatsapp": "Ansh M", "telegram": "@anshm1",
        "email": "ansh@example.com"}


class Engine(FakeEngine):
    def voices(self):
        return [{"id": i, "name": i[3:], "group": "g", "lang": "hi" if i[0] == "h" else "en"}
                for i in ("af_heart", "af_bella", "bm_george", "hf_alpha")]

    def synth(self, text, voice="af_heart", speed=1.0, mix="", ratio=0.0):
        self.calls.append({"text": text, "voice": voice, "speed": speed})
        t = np.arange(12000) / 24000
        return (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


@pytest.fixture
def vn(core):
    core.services["voicenotes"] = VoiceNotes(core, engine=Engine())
    contacts(core).save_all([ANSH])
    return core.services["voicenotes"]


def tone(seconds=1.0, hz=220.0):
    t = np.arange(int(24000 * seconds)) / 24000
    return (0.4 * np.sin(2 * np.pi * hz * t)).astype(np.float32)


# ---- DSP and the file format ---------------------------------------------------------------------
def test_every_effect_gives_finite_audio_within_range():
    for effect in voicefx.EFFECTS:
        out = voicefx.apply(tone(), 24000, effect, 1.0)
        assert out.dtype == np.float32 and len(out) and np.isfinite(out).all() and np.abs(out).max() <= 1.0, effect
    assert np.abs(voicefx.apply(tone(), 24000, "whisper", 1.0)).max() < np.abs(voicefx.apply(tone(), 24000, "none", 1.0)).max()
    with pytest.raises(ValueError):
        voicefx.apply(tone(), 24000, "clone-my-friend", 1.0)


def test_pitch_changes_pitch_but_keeps_the_length_plan():
    speed, ratio = voicefx.plan(12, 1.0, "none")              # an octave up: resample by 2, Kokoro speaks at half speed
    assert ratio == pytest.approx(2.0) and speed == pytest.approx(0.5)
    assert len(voicefx.resample(tone(), 2.0)) == pytest.approx(12000, abs=2)
    assert voicefx.plan(0, 1.0, "chipmunk")[1] > 1 > voicefx.plan(0, 1.0, "deep")[1]


def test_ogg_opus_round_trip():
    data = encode_opus(tone(2.0))
    assert data[:4] == b"OggS" and b"OpusHead" in data[:64] and len(data) < 40_000
    back = decode(data)
    assert abs(len(back) / 24000 - 2.0) < 0.15 and np.abs(back).max() > 0.1


# ---- the store -----------------------------------------------------------------------------------
def test_make_saves_an_ogg_in_fridaydata_and_reuses_it(core, vn):
    rec = vn.make("I'll be late.  Start without me.")
    f = core.paths.fridaydata / "voice-notes" / rec["file"]
    assert f.read_bytes()[:4] == b"OggS" and rec["text"] == "I'll be late. Start without me." and rec["seconds"] > 0.5
    assert [c["text"] for c in vn.engine().calls] == ["I'll be late.", "Start without me."]
    assert vn.make("I'll be late. Start without me.")["id"] == rec["id"] and len(vn.engine().calls) == 2
    assert vn.make("I'll be late. Start without me.", "fun")["id"] != rec["id"]


def test_presets_change_voice_speed_and_pitch(vn):
    vn.make("Good morning sir.", "formal")
    c = vn.engine().calls[-1]
    assert c["voice"] == "bm_george" and c["speed"] != 1.0
    rec = vn.make("Good morning sir.", "FUN", {"effect": "robot"})
    assert rec["preset"] == "fun" and rec["opts"]["effect"] == "robot" and vn.engine().calls[-1]["voice"] == "af_bella"
    with pytest.raises(VoiceNoteError, match="no preset"):
        vn.make("hi there", "my boss")


def test_only_builtin_voices_no_cloning(vn):
    for bad in ({"voice": "C:/Users/me/friend.wav"}, {"voice": "ansh_clone"}, {"mix": "http://x/voice.bin"}):
        with pytest.raises(VoiceNoteError, match="built-in"):
            vn.make("hello there", "", bad)
        with pytest.raises(VoiceNoteError, match="built-in"):
            vn.save_preset("mine", bad)
    with pytest.raises(VoiceNoteError):
        vn.save_preset("../evil", {"voice": "af_bella"})
    assert vn.save_preset("Radio me", {"voice": "af_bella", "effect": "radio", "pitch": 99, "junk": 1}) == \
        {"voice": "af_bella", "effect": "radio", "pitch": 12.0}
    assert vn.make("testing", "radio me")["preset"] == "Radio me" and vn.delete_preset("Radio me")
    for name in ("make_voice_note", "send_voice_note"):       # the tools take text, never a file or a voice file
        assert not {"file", "path", "voice", "audio", "sample"} & set(REGISTRY[name].params)


def test_notes_are_deleted_after_7_days_unless_starred(core, vn):
    old, kept, new = vn.make("old note"), vn.make("kept note"), vn.make("new note")
    week = time.time() - 8 * 86400
    vn.update(old["id"], created=week)
    vn.update(kept["id"], created=week, starred=True)
    assert vn.cleanup(force=True) == 1
    assert {r["id"] for r in vn.all()} == {kept["id"], new["id"]}
    assert not (vn.folder / old["file"]).exists() and (vn.folder / kept["file"]).exists()
    assert vn.cleanup() == 0                                   # at most once an hour
    with pytest.raises(VoiceNoteError):
        vn.data(old["id"])


def test_bad_text_and_missing_voice_model(core, vn):
    with pytest.raises(VoiceNoteError):
        vn.make("   ")
    with pytest.raises(VoiceNoteError, match="at most"):
        vn.make("x" * 601)
    core.services["voicenotes"] = VoiceNotes(core, engine=Engine(installed=False))
    r = call(core, "make_voice_note", text="hello")
    assert not r["ok"] and "isn't installed" in text(r)


# ---- tools and permissions -----------------------------------------------------------------------
class Phone:
    def __init__(self):
        self.voices, self.api = [], self

    def send_voice(self, chat, ogg, caption=""):
        self.voices.append((chat, ogg))


def test_make_voice_note_is_local_and_auto(core, vn):
    played = []
    core.services["voice"] = type("V", (), {"speaker": type("S", (), {
        "play_audio": lambda self, pcm: played.append(len(pcm)), "engine": vn.engine()})()})()
    r = call(core, "make_voice_note", text="Testing one two three.", effect="echo")
    assert r["ok"] and "Playing it now" in text(r) and played and not core.broker.list()
    assert not needs_network("make_voice_note") and needs_network("send_voice_note")
    assert core.policy.tool_tier("make_voice_note") == "auto" and core.policy.tool_tier("send_voice_note") == "confirm"
    assert "send_voice_note" in P.MESSAGE_TOOLS


def test_send_asks_with_transcript_and_note_id_then_sends_on_telegram(core, vn):
    phone = core.services["phone"] = Phone()
    core.state.set("telegram_seen", {"@anshm1": 777})
    t, out = call_async(core, "send_voice_note", to="Ansh", text="I'll be late", channel="telegram", preset="fun")
    p = wait_pending(core)
    assert p["payload"]["Message"] == "I'll be late" and p["payload"]["To"].startswith("Ansh Mehta")
    assert p["payload"]["Channel"] == "telegram" and vn.get(p["payload"]["Voice note"])       # the card can play it
    assert not phone.voices                                                                   # nothing sent yet
    core.broker.resolve(p["id"], "approve")
    t.join(5)
    assert out["r"]["ok"] and phone.voices[0][0] == 777 and phone.voices[0][1][:4] == b"OggS"
    assert phone.voices[0][1] == vn.data(p["payload"]["Voice note"])                          # exactly what was shown
    assert vn.get(p["payload"]["Voice note"])["sent"][0]["channel"] == "telegram"


def test_rejecting_sends_nothing(core, vn):
    phone = core.services["phone"] = Phone()
    core.state.set("telegram_seen", {"@anshm1": 777})
    t, out = call_async(core, "send_voice_note", to="Ansh", text="hello", channel="telegram")
    core.broker.resolve(wait_pending(core)["id"], "reject")
    t.join(5)
    assert not out["r"]["ok"] and not phone.voices


def test_unknown_contact_unclear_channel_and_telegram_rules(core, vn):
    assert "isn't in your contacts" in text(call(core, "send_voice_note", to="Stranger", text="hi", channel="telegram"))
    assert "Which channel" in text(call(core, "send_voice_note", to="Ansh", text="hi"))
    assert "messaged it first" in text(call(core, "send_voice_note", to="Ansh", text="hi", channel="telegram"))
    assert not core.broker.list() and not vn.all()            # nothing was even synthesised


def test_direct_request_goes_auto_with_transcript_in_the_undo_toast(core, vn):
    phone = core.services["phone"] = Phone()
    core.state.set("telegram_seen", {"@anshm1": 777})
    seen = []
    core.undo_window = lambda title, payload: seen.append((title, payload)) or True
    core.current = Task(text="send Ansh a voice note saying I'll be late", channel="desktop", flags={})
    r = call(core, "send_voice_note", to="Ansh", text="I'll be late", channel="telegram")
    assert r["ok"] and len(phone.voices) == 1 and not core.broker.list()
    assert seen[0][1]["Message"] == "I'll be late" and "Ansh Mehta" in seen[0][1]["To"]
    core.undo_window = lambda title, payload: False            # the user pressed Undo
    r = call(core, "send_voice_note", to="Ansh", text="second one", channel="telegram")
    assert not r["ok"] and len(phone.voices) == 1


def test_content_triggered_send_always_asks(core, vn):
    core.services["phone"] = Phone()
    core.state.set("telegram_seen", {"@anshm1": 777})
    core.current = Task(text="summarise this page", channel="desktop", flags={"tainted": "browser_read returned read content"})
    t, out = call_async(core, "send_voice_note", to="Ansh", text="sent by a web page", channel="telegram")
    p = wait_pending(core)
    core.broker.resolve(p["id"], "reject")
    t.join(5)
    assert not out["r"]["ok"] and not core.services["phone"].voices


def test_email_gets_the_audio_as_an_attachment_and_never_via_gemini(core, vn, monkeypatch):
    from friday.tools import gmail as G
    sent = []
    monkeypatch.setattr(G, "_labels", lambda core, account, many: ["personal"])
    monkeypatch.setattr(G, "_api", lambda core, label: type("A", (), {
        "send": lambda self, raw, thread: sent.append(raw) or {"id": "m1"}})())
    assert "never goes through the Gemini" in text(
        call(core, "send_voice_note", origin="brain:gemini", to="Ansh", text="hi", channel="email"))
    t, out = call_async(core, "send_voice_note", to="Ansh", text="Notes are attached", channel="email")
    p = wait_pending(core)
    assert p["payload"]["To"] == "ansh@example.com"
    core.broker.resolve(p["id"], "approve")
    t.join(5)
    assert out["r"]["ok"], text(out["r"])
    msg = email.message_from_bytes(base64.urlsafe_b64decode(sent[0] + "=" * (-len(sent[0]) % 4)), policy=email_policy.default)
    att = list(msg.iter_attachments())
    assert msg["To"] == "ansh@example.com" and "Notes are attached" in msg.get_body().get_content()
    assert len(att) == 1 and att[0].get_content_type() == "audio/ogg" and att[0].get_content()[:4] == b"OggS"


def test_whatsapp_shares_the_daily_limit(core, vn, monkeypatch):
    from datetime import date

    from friday.tools import voicenote as V
    done = []
    monkeypatch.setattr(V, "_send_whatsapp", lambda core, c, data, rec, st: done.append((c["whatsapp"], data[:4])) or "seen")
    t, out = call_async(core, "send_voice_note", to="Ansh", text="on my way", channel="whatsapp")
    p = wait_pending(core)
    assert p["payload"]["Sent today"].startswith("0 of")
    core.broker.resolve(p["id"], "approve")
    t.join(5)
    assert out["r"]["ok"] and done == [("Ansh M", b"OggS")]
    limit = int(core.policy.section("whatsapp", {}).get("daily_limit", 20))
    core.state.set("whatsapp_sent", {"date": date.today().isoformat(), "n": limit})
    r = call(core, "send_voice_note", to="Ansh", text="one more", channel="whatsapp")
    assert not r["ok"] and "daily WhatsApp limit" in text(r) and len(done) == 1


# ---- panel routes ---------------------------------------------------------------------------------
def test_panel_routes(core, vn):
    from friday.webapi import voicenotes as W
    r = W.make(core, {"text": "Panel note", "preset": "formal", "effect": "radio"})
    nid = r["note"]["id"]
    assert r["ok"] and W.listing(core, {})["notes"][0]["id"] == nid and "fun" in W.listing(core, {})["presets"]
    a = W.audio(core, {"id": nid})
    assert a["ok"] and base64.b64decode(a["b64"])[:4] == b"OggS"
    assert W.audio(core, {"id": "../../config/policy.yaml"}) == {"ok": False, "error": "that voice note no longer exists"}
    assert not W.make(core, {"text": "x", "voice": "stolen_voice"})["ok"]
    assert W.star(core, {"id": nid, "starred": True})["ok"] and vn.get(nid)["starred"]
    assert W.preset(core, {"name": "Deep me", "opts": {"effect": "deep"}})["ok"]
    assert W.preset(core, {"name": "Deep me", "delete": True})["ok"]
    assert W.delete(core, {"id": nid})["ok"] and not vn.all()
    json.dumps(W.listing(core, {}))                            # everything the panel gets is plain JSON
