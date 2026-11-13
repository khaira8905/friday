"""Round 9b section 4: end-to-end flows, each from the user's request to the outside service (a local fake), through
the real gate, permissions and audit log: send a message on each channel, send a voice note, Amizone from the
extension, and mode switching. Nothing real is sent."""
from __future__ import annotations

import json
import threading

import pytest

from friday import smoke_checks, smoke_live
from friday.contacts import contacts
from friday.core import Task
from friday.voicenotes import VoiceNotes
from tests.conftest import call, call_async, text, wait_pending
from tests.fake_gmail import FakeGmail
from tests.fake_telegram import TOKEN, FakeTelegram
from tests.test_voicenotes import Engine

ANSH = {"name": "Ansh Mehta", "nicknames": ["Ansh"], "whatsapp": "Mom", "telegram": "@anshm1", "email": "ansh@example.com"}


@pytest.fixture
def world(core):
    """Fake Telegram (the contact has messaged the bot once), fake Gmail, and the voice-note engine."""
    from friday.gmail import accounts
    from friday.gmail.api import GmailAPI
    from friday.gmail.oauth import TokenProvider
    from friday.telegram.api import TelegramAPI
    from friday.telegram.bot import PhoneRemote
    tg, gm = FakeTelegram(), FakeGmail()
    v = core.services["vault"]
    v.set("telegram_token", TOKEN)
    core.services["phone"] = PhoneRemote(core, TelegramAPI(TOKEN, base=tg.base))
    core.state.set("telegram_seen", {"@anshm1": 4242})
    v.set("gmail_client", json.dumps({"installed": {"client_id": "cid.apps", "client_secret": "csecret"}}))
    v.set("gmail_token_personal", "refresh-abc")
    accounts.add(core, "personal", "me@example.com", make_default=True)
    core.services["gmail:personal"] = GmailAPI(TokenProvider(core, token_uri=gm.base + "/token",
                                                             refresh_secret="gmail_token_personal"), base=gm.base)
    core.services["voicenotes"] = VoiceNotes(core, engine=Engine())
    contacts(core).save_all([ANSH])
    yield tg, gm
    tg.close()
    gm.close()


def send(core, tool, decision="approve", **args):
    """Call a tool as the brain; if it asks, answer the card. Returns (card or None, result)."""
    t, out = call_async(core, tool, **args)
    t.join(1.0)
    card = None
    if t.is_alive() and core.broker.list():
        card = wait_pending(core)
        core.broker.resolve(card["id"], decision)
    t.join(60)
    return card, out["r"]


def test_send_message_on_telegram(core, world):
    tg, _ = world
    card, r = send(core, "send_message", to="Ansh", text="Running 10 minutes late", channel="telegram")
    assert r["ok"], text(r)
    assert card is None or card["payload"]["Message"] == "Running 10 minutes late"   # the exact text if it asked
    assert [m["text"] for m in tg.sent()] == ["Running 10 minutes late"]
    assert str(tg.sent()[0]["chat_id"]) == "4242"


def test_send_message_by_email(core, world):
    _, gm = world
    card, r = send(core, "send_message", to="Ansh", text="Notes tomorrow", channel="email", subject="Notes")
    assert r["ok"], text(r)
    assert len(gm.sent) == 1 and (card is None or card["payload"]["From"])


def test_send_message_on_whatsapp_dry_run(core, world):
    assert "text sent on a local fake of WhatsApp Web" in smoke_live.whatsapp_dry_run(core)


def test_new_address_asks_and_rejecting_sends_nothing(core, world):
    tg, gm = world
    card, r = send(core, "gmail_send", decision="reject", to="someone.new@example.org", subject="Hi", body="never")
    assert card is not None and card["payload"]["To"] == "someone.new@example.org"   # a new address always asks
    assert not r["ok"] and not gm.sent and not tg.sent()


def test_voice_note_from_a_spoken_sentence_to_telegram(core, world):
    tg, _ = world
    said = "Friday, send Ansh a voice note on Telegram saying I'll be 10 minutes late"
    out: dict = {}
    th = threading.Thread(target=lambda: out.update(r=core.handle(Task(said, channel="desktop", voice=True))),
                          daemon=True)
    th.start()
    th.join(1.5)
    if th.is_alive() and core.broker.list():
        p = wait_pending(core)
        assert p["payload"]["Message"] == "I'll be 10 minutes late" and p["payload"]["Voice note"]
        core.broker.resolve(p["id"], "approve")
    th.join(20)
    assert "sent to Ansh Mehta on telegram" in out["r"], out
    assert len(tg.sent("sendVoice")) == 1


def test_voice_note_failure_names_the_stage(core, world):
    r = call(core, "send_voice_note", to="Nobody", text="hi", channel="telegram")
    assert not r["ok"] and "failed at the 'contact' step" in text(r) and "Traceback" not in text(r)


def test_amizone_from_the_extension(core):
    assert "extension host -> inbox -> database" in smoke_checks.amizone(core)


def test_mode_switching(core):
    assert "back on Claude" in smoke_checks.brain_modes(core)
    assert core.mode == "claude"
