"""Phase 18: one send_message across WhatsApp / Telegram / Gmail, contacts, approvals, limits, privacy."""
from __future__ import annotations

import json

import pytest

from friday.contacts import contacts
from friday.tools.base import REGISTRY, Assessment
from tests.conftest import call, call_async, text, wait_pending

ANSH = {"name": "Ansh Mehta", "nicknames": ["Ansh", "AM"], "whatsapp": "Ansh M", "telegram": "@anshm1",
        "email": "ansh@example.com"}
PROF = {"name": "Prof Rao", "nicknames": ["professor"], "email": "rao@uni.example"}


@pytest.fixture
def book(core):
    contacts(core).save_all([ANSH, PROF])


@pytest.fixture
def fake_sends(monkeypatch):
    sent = []
    monkeypatch.setattr(REGISTRY["send_whatsapp"], "run",
                        lambda a, c: (sent.append(("whatsapp", a["contact"], a["text"])), "Sent on WhatsApp.")[1])
    monkeypatch.setattr(REGISTRY["gmail_send"], "run",
                        lambda a, c: (sent.append(("email", a["to"], a["body"])), "Sent by email.")[1])
    monkeypatch.setattr(REGISTRY["gmail_send"], "assess", lambda a, c: Assessment(
        tier="confirm", title="Send an email", payload={"To": a["to"], "Cc": "", "Subject": a["subject"],
                                                        "Body": a["body"]}))
    return sent


def decide(core, decision, **args):
    t, out = call_async(core, "send_message", **args)
    p = wait_pending(core)
    core.broker.resolve(p["id"], decision)
    t.join(5)
    return p, out["r"]


def test_named_channel_whatsapp_shows_exact_text(core, book, fake_sends):
    p, r = decide(core, "approve", to="Ansh", text="I'm late, 10 min", channel="whatsapp")
    assert p["tool"] == "send_whatsapp" and p["payload"]["To"] == "Ansh M" and p["payload"]["Message"] == "I'm late, 10 min"
    assert r["ok"] and fake_sends == [("whatsapp", "Ansh M", "I'm late, 10 min")]


def test_email_to_professor_uses_gmail_send_with_subject(core, book, fake_sends):
    p, r = decide(core, "approve", to="professor", text="Dear Prof, I submitted assignment 3 today.")
    assert p["tool"] == "gmail_send" and p["payload"]["To"] == "rao@uni.example"
    assert p["payload"]["Subject"].startswith("Dear Prof") and r["ok"]


def test_unclear_channel_asks_instead_of_guessing(core, book, fake_sends):
    r = call(core, "send_message", to="Ansh", text="hi")
    assert not r["ok"] and "Which channel" in text(r) and not core.broker.list() and not fake_sends


def test_rejection_sends_nothing(core, book, fake_sends):
    _, r = decide(core, "reject", to="AM", text="hello", channel="wa")
    assert not r["ok"] and not fake_sends


def test_unknown_contact_suggests_and_offers_add(core, book):
    r = call(core, "send_message", to="Anshh", text="hi", channel="whatsapp")
    assert not r["ok"] and "Ansh Mehta" in text(r) and "Contacts tab" in text(r)


def test_missing_channel_for_contact(core, book):
    r = call(core, "send_message", to="Prof Rao", text="hi", channel="telegram")
    assert not r["ok"] and "no telegram saved" in text(r)


def test_whatsapp_daily_limit_still_applies(core, book):
    from datetime import date
    core.state.set("whatsapp_sent", {"date": date.today().isoformat(), "n": 20})
    r = call(core, "send_message", to="Ansh", text="hi", channel="whatsapp")
    assert not r["ok"] and "daily WhatsApp limit" in text(r) and not core.broker.list()


def test_telegram_needs_the_contact_to_have_messaged_the_bot(core, book):
    r = call(core, "send_message", to="Ansh", text="hi", channel="telegram")
    assert not r["ok"] and "messaged it first" in text(r)


def test_telegram_send_after_contact_wrote_to_bot(core, book, sandbox):
    from friday.telegram import pin as pinmod
    from friday.telegram.api import TelegramAPI
    from friday.telegram.bot import PhoneRemote
    from friday.telegram.setup import set_allowed_id
    from tests.fake_telegram import TOKEN, FakeTelegram
    set_allowed_id(sandbox.policy_file, 42)
    core.policy.reload()
    pinmod.PinGuard(core).set_pin("1357")
    fake = FakeTelegram()
    try:
        remote = PhoneRemote(core, TelegramAPI(TOKEN, base=fake.base))
        core.services["phone"] = remote
        fake.push_text("hey friday bot", user_id=777)
        fake.updates[-1]["message"]["from"]["username"] = "AnshM1"
        remote.poll_once(timeout=0)
        assert core.state.get("telegram_seen") == {"@anshm1": 777} and not core._queue.qsize()   # still ignored
        p, r = decide(core, "approve", to="Ansh", text="Running late", channel="telegram")
        assert p["tool"] == "telegram_send" and p["payload"]["Message"] == "Running late" and r["ok"]
        assert any(c[1].get("chat_id") == 777 and c[1].get("text") == "Running late" for c in fake.calls)
    finally:
        fake.close()


def test_add_contact_always_asks(core):
    t, out = call_async(core, "add_contact", name="Riya Sen", nicknames="Riya", email="riya@example.com")
    p = wait_pending(core)
    assert p["payload"]["email"] == "riya@example.com"
    core.broker.resolve(p["id"], "reject")
    t.join(5)
    assert contacts(core).all() == []
    t, out = call_async(core, "add_contact", name="Riya Sen", email="riya@example.com")
    core.broker.resolve(wait_pending(core)["id"], "approve")
    t.join(5)
    assert contacts(core).find("riya")[0]["email"] == "riya@example.com"


def test_contact_validation(core):
    with pytest.raises(ValueError):
        contacts(core).save_all([{"name": "X", "email": "nope"}])
    with pytest.raises(ValueError):
        contacts(core).save_all([{"name": "X"}, {"name": "x"}])


def test_gemini_privacy(core, book, fake_sends):
    r = call(core, "send_message", origin="brain:gemini", to="professor", text="hello")
    assert not r["ok"] and "Gemini" in text(r) and not fake_sends
    assert not call(core, "list_contacts", origin="brain:gemini")["ok"]


def test_offline_blocks_sending(core, book):
    core.state.set("mode", "offline")
    assert "Offline mode" in text(call(core, "send_message", to="Ansh", text="hi", channel="whatsapp"))


def test_panel_contacts_and_recent_sends(core, book, fake_sends):
    from friday.webapi import GET, POST, load_all
    load_all()
    assert len(GET["/api/contacts"](core, {})["contacts"]) == 2
    assert not POST["/api/contacts"](core, {"contacts": [{"name": ""}]})["ok"]
    assert POST["/api/contacts"](core, {"contacts": [ANSH]})["ok"] and len(contacts(core).all()) == 1
    decide(core, "approve", to="Ansh", text="yo", channel="whatsapp")
    sends = GET["/api/messages/recent"](core, {})["sends"]
    assert sends[0]["tool"] == "send_whatsapp" and sends[0]["decision"] == "approved"
    assert json.dumps(sends)
