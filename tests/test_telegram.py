"""Phone remote against a fake Telegram API: allowlist, commands, PIN + lockout, approvals, file/screen sending."""
from __future__ import annotations

import io
import re
import time

import pytest
from PIL import Image

from friday import desktop, screen
from friday.state import State
from friday.telegram import pin as pinmod
from friday.telegram.api import TelegramAPI
from friday.telegram.bot import PhoneRemote
from friday.telegram.setup import set_allowed_id
from tests.conftest import call, text
from tests.fake_telegram import TOKEN, FakeTelegram

OWNER = 42


@pytest.fixture
def tg(core, sandbox):
    pol = sandbox.policy_file
    set_allowed_id(pol, OWNER)
    core.policy.reload()
    fake = FakeTelegram()
    core.services["vault"].set("telegram_token", TOKEN)
    pinmod.PinGuard(core).set_pin("2468")
    remote = PhoneRemote(core, TelegramAPI(TOKEN, base=fake.base))
    core.services["phone"] = remote
    yield fake, remote
    fake.close()


def pump(remote, fake, until, timeout=5.0):
    """Process queued updates, then wait until `until()` is true (commands run on threads)."""
    remote.poll_once(timeout=0)
    end = time.time() + timeout
    while time.time() < end:
        if until():
            return
        time.sleep(0.03)
    raise AssertionError(f"timed out; bot sent: {fake.texts()}")


def png() -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (64, 48), (10, 120, 200)).save(b, "PNG")
    return b.getvalue()


def test_strangers_and_groups_are_ignored_and_logged(core, tg):
    fake, remote = tg
    fake.push_text("/status", user_id=7)
    fake.push_text("/status", user_id=OWNER, chat_type="group", chat_id=-100)
    fake.push_button("a:c1", user_id=7)
    remote.poll_once(timeout=0)
    time.sleep(0.2)
    assert fake.texts() == []
    log = (core.paths.logs / "actions.jsonl").read_text(encoding="utf-8")
    assert log.count('"telegram_ignored"') == 3


def test_status_and_usage_and_logging(core, tg):
    fake, remote = tg
    fake.push_text("/status")
    fake.push_text("/usage")
    pump(remote, fake, lambda: len(fake.texts()) >= 2)
    assert any("Laptop on" in t for t in fake.texts()) and any("brain" in t.lower() for t in fake.texts())
    log = (core.paths.logs / "actions.jsonl").read_text(encoding="utf-8")
    assert log.count('"telegram_command"') == 2 and TOKEN not in log


def test_plain_text_becomes_a_phone_task_and_replies_go_back(core, tg):
    fake, remote = tg
    fake.push_text("what's on my calendar")
    remote.poll_once(timeout=0)
    task = core._queue.get_nowait()
    assert task.channel == "phone" and task.text == "what's on my calendar"
    core.say("Nothing today.", "phone")
    core.say("desktop only", "desktop")
    assert fake.texts() == ["Nothing today."]


def test_pin_lockout_after_five_and_unlock_on_laptop(core, tg, monkeypatch):
    fake, remote = tg
    monkeypatch.setattr(screen, "grab_full", png)
    for i in range(5):
        fake.push_text(f"/screen 000{i}")
    pump(remote, fake, lambda: any("now locked" in t for t in fake.texts()))
    assert not fake.sent("sendPhoto")
    assert len([c for c in fake.calls if c[0] == "deleteMessage"]) == 5        # PIN messages removed
    fake.push_text("/status")
    pump(remote, fake, lambda: any("locked after wrong PINs" in t for t in fake.texts()))
    fake.push_text("/screen 2468")                                            # even the right PIN
    pump(remote, fake, lambda: sum("locked" in t for t in fake.texts()) >= 3)
    assert not fake.uploads
    log = (core.paths.logs / "actions.jsonl").read_text(encoding="utf-8")
    assert log.count('"telegram_pin_failed"') == 5 and '"telegram_locked"' in log and "2468" not in log
    # Unlock from the laptop (as the CLI does, via another State object on the same file).
    other = State(core.paths.data / "state.json")
    other.set("telegram_locked", False)
    other.set("telegram_pin_failures", 0)
    fake.push_text("/screen 2468")
    pump(remote, fake, lambda: bool(fake.uploads))
    assert fake.uploads[0][0] == "sendPhoto" and fake.uploads[0][2].startswith(b"\x89PNG")


def test_get_needs_pin_and_approval_and_read_zone(core, tg, sandbox):
    fake, remote = tg
    f = sandbox.folders["Documents"] / "Notes.txt"
    f.write_text("hello phone", encoding="utf-8")
    fake.push_text(f"/get 2468 {f}")
    pump(remote, fake, lambda: any("Approve?" in t for t in fake.texts()))
    card = next(p for p in fake.sent() if "Approve?" in p.get("text", ""))
    assert str(f) in card["text"] and "Size" in card["text"]
    pid = re.search(r"a:(c\d+)", str(card["reply_markup"])).group(1)
    fake.push_button(f"a:{pid}")
    pump(remote, fake, lambda: bool(fake.uploads))
    method, fields, blob = fake.uploads[0]
    assert method == "sendDocument" and blob == b"hello phone" and fields["_filename"] == "Notes.txt"
    # Deny zones and places outside the read zones are refused before any approval.
    for bad in (sandbox.root / "config" / "policy.yaml", sandbox.folders["Home"] / "AppData" / "x.txt"):
        fake.push_text(f"/get 2468 {bad}")
    pump(remote, fake, lambda: sum("Denied" in t for t in fake.texts()) >= 2)
    assert len(fake.uploads) == 1


def test_get_rejected_on_phone_sends_nothing(core, tg, sandbox):
    fake, remote = tg
    f = sandbox.folders["Downloads"] / "a.pdf"
    f.write_bytes(b"%PDF-1.4 x")
    fake.push_text(f"/get 2468 {f}")
    pump(remote, fake, lambda: any("Approve?" in t for t in fake.texts()))
    pid = re.search(r"r:(c\d+)", str(fake.sent()[-1]["reply_markup"])).group(1)
    fake.push_button(f"r:{pid}")
    pump(remote, fake, lambda: any("rejected" in t.lower() for t in fake.texts()))
    assert not fake.uploads


def test_close_is_confirm_tier_and_open_apps_lock(core, tg, monkeypatch):
    fake, remote = tg
    closed, locked = [], []

    class FB:
        def windows(self):
            return [desktop.Win(5, "Untitled - Notepad", "notepad.exe", 1)]

        def close(self, w):
            closed.append(w.hwnd)
    monkeypatch.setattr(desktop, "backend", FB())
    from friday import winshell
    monkeypatch.setattr(winshell, "lock_workstation", lambda: locked.append(1))
    fake.push_text("/apps")
    fake.push_text("/lock")
    pump(remote, fake, lambda: len(fake.texts()) >= 2)
    assert any("Untitled - Notepad" in t and "untrusted" not in t for t in fake.texts()) and locked == [1]
    fake.push_text("/close notepad")
    pump(remote, fake, lambda: any("Approve?" in t for t in fake.texts()))
    assert closed == []
    pid = re.search(r"a:(c\d+)", str(fake.sent()[-1]["reply_markup"])).group(1)
    fake.push_button(f"a:{pid}")
    pump(remote, fake, lambda: closed == [5])


def test_files_lists_read_zones_only(core, tg, sandbox):
    fake, remote = tg
    (sandbox.folders["Downloads"] / "report.pdf").write_bytes(b"x")
    fake.push_text("/files downloads")
    fake.push_text("/files C:\\Windows")
    pump(remote, fake, lambda: len(fake.texts()) >= 2)
    assert any("report.pdf" in t for t in fake.texts()) and any("Denied" in t for t in fake.texts())


def test_kill_pause_resume_brain_from_phone(core, tg):
    fake, remote = tg
    for c in ("/pause", "/resume", "/stop", "/brain gemini"):
        fake.push_text(c)
    pump(remote, fake, lambda: len(fake.texts()) >= 4)
    assert not core.paused and core.brain_name == "claude"     # no Gemini key yet
    assert any("API key" in t for t in fake.texts()) and any("Stopped" in t for t in fake.texts())


def test_brains_cannot_call_phone_tools_even_with_a_ticket(core, tg):
    fake, remote = tg
    remote._tickets["t1"] = ("screen", time.time() + 60)
    for origin in ("brain:claude", "brain:gemini"):
        r = call(core, "send_screen_to_phone", origin=origin, ticket="t1")
        assert not r["ok"] and "not available to the brain" in text(r)
        r = call(core, "send_file_to_phone", origin=origin, path="x", ticket="t1")
        assert not r["ok"]
    from friday.server import tool_list
    for b in ("claude", "gemini"):
        assert not {"send_screen_to_phone", "send_file_to_phone"} & {t["name"] for t in tool_list(core, brain=b)}


def test_tickets_are_one_time_and_kind_bound(core, tg, monkeypatch):
    fake, remote = tg
    monkeypatch.setattr(screen, "grab_full", png)
    remote._tickets["t2"] = ("get", time.time() + 60)
    assert not call(core, "send_screen_to_phone", origin="phone", ticket="t2")["ok"]   # wrong kind
    remote._tickets["t3"] = ("screen", time.time() + 60)
    assert call(core, "send_screen_to_phone", origin="phone", ticket="t3")["ok"]
    assert not call(core, "send_screen_to_phone", origin="phone", ticket="t3")["ok"]   # used up
    remote._tickets["t4"] = ("screen", time.time() - 1)
    assert not call(core, "send_screen_to_phone", origin="phone", ticket="t4")["ok"]   # expired


def test_pin_hash_is_salted_and_never_plain(core, tg):
    stored = core.services["vault"].get(pinmod.SECRET)
    assert "2468" not in stored and stored.startswith("pbkdf2_sha256$")
    assert pinmod.make_hash("2468") != pinmod.make_hash("2468")
    assert pinmod.check_hash("2468", stored) and not pinmod.check_hash("2469", stored)
    with pytest.raises(ValueError):
        pinmod.make_hash("12345")


def test_set_allowed_id_changes_only_that_line(sandbox):
    before = sandbox.policy_file.read_text(encoding="utf-8")
    set_allowed_id(sandbox.policy_file, 987654321)
    after = sandbox.policy_file.read_text(encoding="utf-8")
    assert "allowed_user_id: 987654321" in after
    assert [l for l in before.splitlines() if "allowed_user_id" not in l] == \
           [l for l in after.splitlines() if "allowed_user_id" not in l]


def test_remote_not_started_without_setup(core):
    from friday.telegram import start_remote
    assert start_remote(core) is None and "phone" not in core.services


def test_wizard_learns_user_id_from_first_private_message():
    from friday.telegram.setup import wait_for_first_message
    fake = FakeTelegram()
    try:
        fake.push_text("hi from a group", user_id=9, chat_type="group", chat_id=-5)
        fake.push_text("hi", user_id=555)
        user = wait_for_first_message(TelegramAPI(TOKEN, base=fake.base), minutes=1)
        assert user["id"] == 555
    finally:
        fake.close()
