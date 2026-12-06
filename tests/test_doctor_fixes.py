"""Fixes from 2026-12-06: Friday's saved secrets vanished from Windows Credential Manager (removed outside Friday), and
the doctor only said "Gmail FAILED (no app password stored for this account (run the setup with )". Now the vault
check names every missing secret with the command that puts it back, Gmail keeps its whole reason, and in
extension-only Amizone mode (the Friday button) the doctor doesn't ask for a saved Amizone login."""
from __future__ import annotations

from friday import doctor, prefs
from friday.vault import restore_hint


def results(core) -> dict:
    return {name: (status, detail) for status, name, detail in doctor.run(core)}


def test_missing_secrets_are_named_with_the_command_that_restores_them(core, fake_keyring):
    v = core.services["vault"]
    for name in ("telegram_pin_hash", "gmail_app_password_academic", "amizone_password", "gemini_key"):
        v.set(name, "value-not-shown")
    assert v.missing() == []
    for key in [k for k in fake_keyring.store if k[1] != "gemini_key"]:
        del fake_keyring.store[key]                 # removed outside Friday (a cleanup tool)
    assert v.missing() == ["telegram_pin_hash", "gmail_app_password_academic", "amizone_password"]
    status, detail = results(core)["vault"]
    assert status == "WARN" and "3 saved secret(s) are gone" in detail
    assert "python -m friday.telegram.pin set" in detail
    assert "python -m friday.gmail.setup --label academic --imap" in detail
    assert "value-not-shown" not in detail


def test_restore_hints():
    assert restore_hint("gmail_app_password_personal") == "python -m friday.gmail.setup --label personal --imap"
    assert restore_hint("telegram_pin_hash") == "python -m friday.telegram.pin set"
    assert restore_hint("some_key") == "python -m friday.vault set some_key"


def test_gmail_failure_keeps_its_whole_reason(core):
    from friday.gmail import accounts
    accounts.add(core, "academic", "someone@example.com", backend="imap")       # no app password saved
    status, detail = results(core)["gmail"]
    assert status == "FAIL" and "run the setup with --imap" in detail


def test_extension_only_amizone_needs_no_saved_login(core):
    prefs.set_pref(core, "amizone.mode", "extension")
    status, detail = results(core)["amizone"]
    assert status == "WARN" and "no saved login needed" in detail and "Friday button" in detail
    from friday.amizone import bridge
    bridge.get(core).on_event("shared", "5 pages, 5 saved")
    status, detail = results(core)["amizone"]
    assert status == "PASS" and "last shared 0 h ago" in detail
