"""Round 9b section 1: the voice-note request works from the fast path (chat, voice, Telegram share core.handle),
each stage is logged and named when it fails, WhatsApp success is claimed only after the bubble is seen, and a WAV
fallback exists when Opus cannot be encoded."""
from __future__ import annotations

import threading

import pytest

from friday import fastpath, voicenotes
from friday.core import Task
from friday.fastpath_send import voice_note
from friday.stages import Stages, plain
from friday.tools import voicenote as V
from friday.tools import whatsapp_voice as wv
from friday.tools.base import ToolError
from tests.conftest import call, text, wait_pending
from tests.test_voicenotes import vn  # noqa: F401  (fixture)


# ---- fast path -----------------------------------------------------------------------------------
@pytest.mark.parametrize("said, want", [
    ("Friday, send Ansh a voice note on WhatsApp saying I'll be 10 minutes late",
     {"to": "Ansh", "text": "I'll be 10 minutes late", "channel": "whatsapp"}),
    ("send a voice note to Ansh Mehta on telegram: Call me back",
     {"to": "Ansh Mehta", "text": "Call me back", "channel": "telegram"}),
    ("send me a voice note on whatsapp in a robot voice saying testing one two",
     {"to": "me", "text": "testing one two", "channel": "whatsapp", "effect": "robot"}),
    ("Ansh ko whatsapp pe voice note bhejo ki main 10 minute late aaunga",
     {"to": "Ansh", "text": "main 10 minute late aaunga", "channel": "whatsapp"}),
    ("Ansh ko voice note bhej do telegram pe ki kal milte hain",
     {"to": "Ansh", "text": "kal milte hain", "channel": "telegram"}),
    ("अंश को व्हाट्सएप पे वॉइस नोट भेजो कि मैं लेट आऊंगा",
     {"to": "ansh", "text": "main late aaoonga", "channel": "whatsapp"}),
])
def test_voice_note_requests_are_understood(said, want):
    assert voice_note(said) == want
    intent = fastpath.match(said)
    assert intent and intent.tool == "send_voice_note" and intent.args == want


@pytest.mark.parametrize("said", ["send Ansh a voice note", "what is a voice note", "make a voice note saying hello",
                                  "open notepad", "send a voice note to a b c d e f saying hi"])
def test_other_sentences_are_left_to_the_brain(said):
    assert voice_note(said) is None


def test_chat_request_reaches_the_tool_through_the_gate(core, vn, monkeypatch):  # noqa: F811
    sent, out = [], {}
    monkeypatch.setattr(V, "_send_whatsapp", lambda core, c, data, rec, st: sent.append((c["whatsapp"], data[:4]))
                        or "Sent to Ansh M as a voice message; I can see the bubble in the chat.")
    said = "Friday, send Ansh a voice note on WhatsApp saying I'll be 10 minutes late"
    t = threading.Thread(target=lambda: out.update(r=core.handle(Task(said, channel="telegram"))), daemon=True)
    t.start()
    t.join(1.5)
    if t.is_alive() and core.broker.list():          # permission set to Ask: the card shows the text to approve
        p = wait_pending(core)
        assert p["payload"]["Message"] == "I'll be 10 minutes late"
        core.broker.resolve(p["id"], "approve")
    t.join(15)                                       # Auto: the 5-second Undo window passes first
    assert sent == [("Ansh M", b"OggS")] and "I can see the bubble" in out["r"]


def test_unknown_contact_names_the_stage_and_the_fix(core, vn):  # noqa: F811
    r = call(core, "send_voice_note", to="Zoya", text="hi", channel="whatsapp")
    msg = text(r)
    assert not r["ok"] and "failed at the 'contact' step" in msg and "isn't in your contacts" in msg
    assert "Contacts tab" in msg and "Traceback" not in msg


# ---- stages --------------------------------------------------------------------------------------
def test_stage_failures_are_plain_sentences(core):
    st = Stages(core, "voice note")
    st("contact")
    st("open chat")
    e = st.fail(RuntimeError("Locator.click: C:" + chr(92) + "Users" + chr(92) + "x.py line 3"))
    assert isinstance(e, ToolError) and "'open chat' step" in str(e) and "Users" not in str(e)
    assert "chat title" in str(e)                    # the hint for that stage
    assert [d[:2] for d in st.done] == [("contact", "ok"), ("open chat", "error")]
    assert plain(TimeoutError("x")) == "the page didn't respond in time"
    assert plain(ToolError("WhatsApp is not linked.")) == "WhatsApp is not linked."


# ---- WhatsApp Web sender against a fake page -----------------------------------------------------
class Loc:
    def __init__(self, page, sel):
        self.page, self.sel, self.first = page, sel, self

    def click(self, timeout=0):
        self.page.clicked.append(self.sel)
        if self.sel == wv.MIC:
            if self.page.mic_broken:
                raise TimeoutError("no mic button")
            self.page.recording = True
        elif self.sel in (wv.SEND, wv.ANY_SEND) and self.page.delivers:
            self.page.rows.append({"id": f"true_{len(self.page.rows)}", "voice": self.sel == wv.SEND})

    def is_visible(self):
        return False

    def or_(self, other):
        return self


class Chooser:
    def __init__(self, page):
        self.page, self.value = page, self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def set_files(self, f):
        self.page.files.append(f)


class Page:
    def __init__(self, delivers=True, mic_broken=False):
        self.rows, self.clicked, self.files, self.perms = [{"id": "false_0", "voice": False}], [], [], []
        self.delivers, self.mic_broken, self.recording, self.context = delivers, mic_broken, False, self

    def grant_permissions(self, p, origin=""):
        self.perms.append(("grant", origin))

    def clear_permissions(self):
        self.perms.append(("clear", ""))

    def evaluate(self, js, arg=None):
        if js == wv.STATE:
            return {"done": self.recording, "err": "", "asked": self.recording}
        if js == wv.LAST:
            r = self.rows[-1]
            return {"id": r["id"], "n": len(self.rows), "out": r["id"].startswith("true_"), "voice": r["voice"],
                    "audio": r["id"].startswith("true_"), "status": "Sent"}
        return None

    def locator(self, sel):
        return Loc(self, sel)

    def get_by_role(self, role, name=""):
        return Loc(self, f"role:{name}")

    def expect_file_chooser(self, timeout=0):
        return Chooser(self)

    def wait_for_timeout(self, ms):
        pass


class B:
    def __init__(self, page):
        self._p = page

    def page(self):
        return self._p


@pytest.fixture
def chat(monkeypatch):
    from friday.tools import whatsapp as wa
    monkeypatch.setattr(wa, "_open_chat",
                        lambda page, contact: "yourself" if contact.lower() in wa.SELF_CHAT else contact)


def test_whatsapp_voice_is_recorded_then_verified(chat):
    page, stages = Page(), []
    out = wv.send_voice(B(page), "Message yourself", b"OggS....", 0.0, "ogg", stages.append)
    assert stages == ["open chat", "record", "verify"] and "voice message; I can see the bubble" in out
    assert out.startswith("Sent to yourself") and page.perms == [("grant", wv.ORIGIN), ("clear", "")]


def test_whatsapp_falls_back_to_the_audio_attachment(chat):
    page, stages = Page(mic_broken=True), []
    out = wv.send_voice(B(page), "Ansh M", b"RIFF....", 0.0, "wav", stages.append)
    assert stages == ["open chat", "record", "upload", "verify"] and "audio message" in out
    assert page.files == [{"name": "voice-note.wav", "mimeType": "audio/wav", "buffer": b"RIFF...."}]
    assert page.perms[-1] == ("clear", "")           # the microphone permission never stays granted


def test_no_bubble_means_no_success(chat, monkeypatch):
    monkeypatch.setattr(wv.time, "time", iter(range(0, 1000000, 7)).__next__)   # the waits run out at once
    with pytest.raises(ToolError, match="not counting it as sent"):
        wv.send_voice(B(Page(delivers=False)), "Ansh M", b"OggS", 0.0)


# ---- WAV fallback --------------------------------------------------------------------------------
def test_wav_fallback_when_opus_fails(core, vn, monkeypatch):  # noqa: F811
    def boom(*a, **k):
        raise RuntimeError("no encoder")
    monkeypatch.setattr(voicenotes, "encode_opus", boom)
    rec = vn.make("fallback please")
    data = vn.data(rec["id"])
    assert rec["file"].endswith(".wav") and data[:4] == b"RIFF" and data[8:12] == b"WAVE"
    from friday.webapi.voicenotes import audio
    assert audio(core, {"id": rec["id"]})["mime"] == "audio/wav"
