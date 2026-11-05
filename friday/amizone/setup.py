"""Amizone login setup (Phase 27):  .venv\\Scripts\\python -m friday.amizone.setup  [--window]

Asks for the Amizone username and password in hidden prompts (or, with --window, a small masked window where Ctrl+V
works) and stores them only in Windows Credential Manager (amizone_username / amizone_password). Nothing is printed,
logged or sent anywhere. Friday fills them only on s.amizone.net (policy.yaml: vault_passwords); the Cloudflare
check, CAPTCHAs and OTPs are always left to you.
"""
from __future__ import annotations

import getpass
import sys


def _ask(prompt: str, window: bool) -> str:
    if window:
        from friday.gmail.setup import _ask_masked
        return _ask_masked(prompt, "Friday: Amizone login", "paste with Ctrl+V or type; it shows as dots")
    return getpass.getpass(prompt + " (hidden): ")


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    window = "--window" in argv
    from friday.core import Friday
    core = Friday(start_worker=False)
    vault = core.services["vault"]
    if "--forget" in argv:     # Phase 36, extension-only mode: no saved Amizone password at all
        for name in ("amizone_username", "amizone_password"):
            if vault.has(name):
                vault.delete(name)
        core.audit.log("amizone_setup", {}, "-", "user", "removed the saved Amizone login", origin="user")
        print("Removed the saved Amizone login. Data now comes only from the Friday for Amizone extension.")
        return 0
    user = _ask("Amizone username (enrolment number)", window).strip()
    pw = _ask("Amizone password", window)
    if not user or not pw:
        print("Nothing saved: both the username and the password are needed.")
        core.audit.log("amizone_setup", {}, "-", "error", "empty username or password", origin="user")
        return 1
    vault.set("amizone_username", user)
    vault.set("amizone_password", pw)
    core.audit.log("amizone_setup", {}, "-", "user", "saved username and password to the vault", origin="user")
    site = core.policy.section("vault_passwords", {})
    hosts = [s.get("host") for s in site.get("sites") or ()]
    if not site.get("enabled") or not any(h and "amizone.net" in h for h in hosts):
        print("Saved. Note: policy.yaml doesn't list s.amizone.net under vault_passwords yet, so Friday won't fill it.")
    else:
        print("Saved to Windows Credential Manager. Say 'check Amizone' (the first login may need you for the "
              "Cloudflare check).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
