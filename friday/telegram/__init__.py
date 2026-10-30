"""Telegram phone remote. Laptop-side commands for the user:

    .venv\\Scripts\\python -m friday.telegram.setup      set up the bot, your user ID and the PIN (wizard)
    .venv\\Scripts\\python -m friday.telegram unlock     unlock the remote after 5 wrong PINs
    .venv\\Scripts\\python -m friday.telegram status     is it set up / locked?
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday


def start_remote(core: "Friday"):
    """Starts the phone remote if the token, the user ID and the PIN are all set up. Returns it or None."""
    from friday.telegram.bot import TOKEN_SECRET, PhoneRemote
    from friday.telegram.pin import PinGuard
    vault = core.services["vault"]
    uid = core.policy.section("telegram", {}).get("allowed_user_id")
    if not uid or not vault.has(TOKEN_SECRET) or not PinGuard(core).is_set():
        return None
    remote = PhoneRemote(core)
    core.services["phone"] = remote
    remote.start()
    return remote


def main(argv: list[str]) -> int:
    import sys
    from friday.core import Friday
    from friday.telegram.bot import TOKEN_SECRET
    from friday.telegram.pin import PinGuard
    core = Friday(start_worker=False)
    pin = PinGuard(core)
    if argv[:1] == ["unlock"]:
        pin.unlock()
        print("Phone remote unlocked. (A running Friday picks this up at once.)")
    elif argv[:1] == ["status"] or not argv:
        uid = core.policy.section("telegram", {}).get("allowed_user_id")
        print(f"Bot token in vault: {'yes' if core.services['vault'].has(TOKEN_SECRET) else 'no'}")
        print(f"Allowed user ID (policy.yaml): {uid or 'not set'}")
        print(f"PIN set: {'yes' if pin.is_set() else 'no'}")
        print(f"Locked: {'YES' if pin.locked else 'no'} (wrong PINs in a row: {pin.failures})")
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0
