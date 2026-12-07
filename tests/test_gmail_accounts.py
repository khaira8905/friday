"""Phase 20: several Gmail accounts — right token per account, tagged results, replies from the receiving account,
From shown on the approval, contact's preferred account, disconnect removes only that account."""
from __future__ import annotations

import json

import pytest

from friday.contacts import contacts
from friday.gmail import accounts
from friday.gmail.api import GmailAPI
from friday.gmail.oauth import TokenProvider
from tests.conftest import call, call_async, text, wait_pending
from tests.fake_gmail import FakeGmail


@pytest.fixture
def two(core):
    personal = FakeGmail(refresh="refresh-personal", address="personal@example.com")
    academic = FakeGmail(refresh="refresh-academic", address="academic@example.com")
    vault = core.services["vault"]
    vault.set("gmail_client", json.dumps({"client_id": "cid", "client_secret": "cs"}))
    for label, fake in (("personal", personal), ("academic", academic)):
        vault.set(accounts.secret_name(label), fake.refresh)
        accounts.add(core, label, fake.address)
        core.services[f"gmail:{label}"] = GmailAPI(TokenProvider(core, token_uri=fake.base + "/token",
                                                                 refresh_secret=accounts.secret_name(label)),
                                                   base=fake.base)
    core.state.set("gmail_default", "personal")
    personal.add("p1", "Mom <mom@example.com>", "Dinner", "Come home by 8")
    academic.add("a1", "IEEE <noreply@ieee.org>", "IEEE Access: review invitation", "Please review", thread="ta1")
    academic.add("a2", "Prof Rao <rao@uni.example>", "Thesis draft", "Send the draft")
    yield personal, academic
    personal.close()
    academic.close()


def decide(core, tool, decision="approve", **args):
    t, out = call_async(core, tool, **args)
    p = wait_pending(core)
    core.broker.resolve(p["id"], decision)
    t.join(5)
    return p, out["r"]


def test_each_account_uses_its_own_token(core, two):
    personal, academic = two
    call(core, "gmail_search", query="dinner")
    assert personal.token_calls == 1 and academic.token_calls == 1          # both searched by default
    assert all(h.startswith("Bearer access-") for h in personal.auth_seen + academic.auth_seen)
    log = (core.paths.logs / "actions.jsonl").read_text(encoding="utf-8")
    assert "refresh-personal" not in log and "refresh-academic" not in log


def test_search_both_tags_results_and_ids(core, two):
    out = text(call(core, "gmail_search", query="ieee"))
    assert "[academic] id academic/a1" in out and "personal/" not in out
    out = text(call(core, "gmail_search", query="e", account="both"))
    assert "[personal]" in out and "[academic]" in out


def test_named_account_only(core, two):
    personal, academic = two
    out = text(call(core, "gmail_summary", account="academic"))
    assert out.startswith("[academic] academic@example.com") and "[personal]" not in out
    assert personal.token_calls == 0
    assert "personal@example.com" in text(call(core, "gmail_summary", account="personal@example.com"))   # by address


def test_reply_goes_out_from_the_receiving_account(core, two):
    personal, academic = two
    p, r = decide(core, "gmail_send", reply_to_message_id="academic/a2", body="Attached, thanks.")
    assert p["payload"]["From"].startswith("academic@example.com") and r["ok"]
    assert len(academic.sent) == 1 and not personal.sent
    assert academic.sent[0]["msg"]["Subject"] == "Re: Thesis draft"


def test_new_mail_defaults_to_personal_unless_named(core, two):
    personal, academic = two
    p, _ = decide(core, "gmail_send", to="rao@uni.example", subject="Hi", body="x")
    assert p["payload"]["From"] == "personal@example.com  (personal)" and len(personal.sent) == 1
    p, _ = decide(core, "gmail_send", account="academic", to="rao@uni.example", subject="Hi", body="x")
    assert p["payload"]["From"].startswith("academic@example.com") and len(academic.sent) == 1


def test_conflicting_account_for_a_reply_is_refused(core, two):
    r = call(core, "gmail_send", account="personal", reply_to_message_id="academic/a2", body="x")
    assert not r["ok"] and "belongs to the academic account" in text(r) and not core.broker.list()


def test_bulk_actions_split_per_account(core, two):
    personal, academic = two
    assert call(core, "gmail_archive", message_ids=["personal/p1", "academic/a1"])["ok"]
    assert "INBOX" not in personal.messages["p1"]["labelIds"] and "INBOX" not in academic.messages["a1"]["labelIds"]


def test_contact_preferred_account_used_for_email(core, two):
    personal, academic = two
    contacts(core).save_all([{"name": "Prof Rao", "nicknames": ["professor"], "email": "rao@uni.example",
                              "email_account": "academic"}])
    p, r = decide(core, "send_message", to="professor", text="Draft attached")
    assert p["payload"]["From"].startswith("academic@example.com") and len(academic.sent) == 1


def test_disconnect_removes_only_that_account(core, two):
    vault = core.services["vault"]
    assert accounts.remove(core, "academic")
    assert not vault.has("gmail_token_academic") and vault.has("gmail_token_personal")
    assert accounts.labels(core) == ["personal"]
    out = text(call(core, "gmail_search", query="dinner"))
    assert "[personal]" in out
    assert not call(core, "gmail_summary", account="academic")["ok"]


def test_old_single_token_becomes_personal(core):
    vault = core.services["vault"]
    vault.set("gmail_refresh_token", "old-token")
    assert accounts.labels(core) == ["personal"]
    assert vault.get("gmail_token_personal") == "old-token" and not vault.has("gmail_refresh_token")


def test_panel_accounts_api(core, two):
    from friday.webapi import GET, POST, load_all
    load_all()
    r = GET["/api/gmail/accounts"](core, {"unread": "1"})
    assert {(a["label"], a["unread"]) for a in r["accounts"]} == {("personal", 1), ("academic", 2)}
    assert POST["/api/gmail/default"](core, {"label": "academic"})["ok"] and accounts.default(core) == "academic"
    assert POST["/api/gmail/disconnect"](core, {"label": "personal"})["ok"]
    assert accounts.labels(core) == ["academic"]
    assert not POST["/api/gmail/add"](core, {"label": "Bad Label!"})["ok"]
