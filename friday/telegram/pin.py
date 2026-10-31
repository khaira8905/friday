"""Phone-remote PIN: 4 digits, stored in the vault only as a salted PBKDF2-SHA256 hash (`telegram_pin_hash`).

After MAX_FAILURES wrong PINs in a row, every remote command is locked until the user unlocks it on the
laptop (tray "Unlock phone remote", or `python -m friday.telegram unlock`). The lock lives in
data/state.json, so restarting Friday does not clear it.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday

SECRET = "telegram_pin_hash"
ITERATIONS = 300_000
MAX_FAILURES = 5
PIN_RX = re.compile(r"^\d{4}$")


def make_hash(pin: str) -> str:
    if not PIN_RX.match(pin or ""):
        raise ValueError("the PIN must be exactly 4 digits")
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${dk.hex()}"


def check_hash(pin: str, stored: str) -> bool:
    try:
        algo, iters, salt, want = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", (pin or "").encode(), bytes.fromhex(salt), int(iters))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(dk.hex(), want)


class PinGuard:
    def __init__(self, core: "Friday"):
        self.core = core

    @property
    def vault(self):
        return self.core.services["vault"]

    def is_set(self) -> bool:
        return self.vault.has(SECRET)

    def set_pin(self, pin: str) -> None:
        self.vault.set(SECRET, make_hash(pin))
        self.unlock("pin changed")

    @property
    def locked(self) -> bool:
        return bool(self.core.state.get("telegram_locked"))

    @property
    def failures(self) -> int:
        return int(self.core.state.get("telegram_pin_failures") or 0)

    def check(self, pin: str) -> tuple[bool, str]:
        """(ok, message). Every failure is logged; the fifth locks the remote."""
        if self.locked:
            return False, "The phone remote is locked. Unlock it on the laptop (tray menu → Unlock phone remote)."
        stored = self.vault.get(SECRET)
        if not stored:
            return False, "No PIN is set yet. Run the setup wizard on the laptop."
        if PIN_RX.match(pin or "") and check_hash(pin, stored):
            self.core.state.set("telegram_pin_failures", 0)
            return True, ""
        n = self.failures + 1
        self.core.state.set("telegram_pin_failures", n)
        self.core.audit.log("telegram_pin_failed", {"attempt": n}, "-", "denied", "wrong PIN", origin="phone",
                            channel="phone")
        if n >= MAX_FAILURES:
            self.core.state.set("telegram_locked", True)
            self.core.emit("state")
            self.core.audit.log("telegram_locked", {"failures": n}, "-", "denied", "remote locked after wrong PINs",
                                origin="phone", channel="phone")
            self.core.notify("Friday", f"Phone remote locked after {n} wrong PINs. Unlock it from the tray menu.")
            self.core.say(f"Phone remote locked after {n} wrong PINs. Unlock it from the tray menu if it was you.")
            return False, "Wrong PIN. The phone remote is now locked; unlock it on the laptop."
        return False, f"Wrong PIN ({MAX_FAILURES - n} tries left before the remote locks)."

    def unlock(self, why: str = "unlocked on the laptop") -> None:
        self.core.state.set("telegram_locked", False)
        self.core.state.set("telegram_pin_failures", 0)
        self.core.audit.log("telegram_unlocked", {}, "-", "user", why, origin="user")
        self.core.emit("state")


def main(argv: list[str]) -> int:
    """`python -m friday.telegram.pin set`: set (or change) your 4-digit PIN without the Telegram wizard.
    The PIN guards /screen and /get on the phone and edits to policy.yaml in the panel."""
    import getpass

    from friday.paths import Paths
    from friday.state import State
    from friday.vault import Vault
    if argv[:1] != ["set"]:
        print(main.__doc__)
        return 2
    if "--window" in argv:
        got = _ask_window()
        if got is None:
            return 1
        p1, p2 = got
    else:
        p1 = getpass.getpass("New 4-digit PIN (hidden): ").strip()
        p2 = getpass.getpass("Same PIN again: ").strip()
    if p1 != p2 or not PIN_RX.match(p1):
        print("They didn't match or weren't 4 digits. Nothing changed.")
        return 1
    state = State(Paths().data / "state.json")
    Vault(state).set(SECRET, make_hash(p1))
    state.set("telegram_locked", False)
    state.set("telegram_pin_failures", 0)
    print("PIN saved (only a salted hash is stored).")
    return 0


def _ask_window() -> tuple[str, str] | None:
    """A small window with two masked boxes, for when typing into a console prompt doesn't work."""
    import tkinter as tk
    result: dict = {}
    root = tk.Tk()
    root.title("Friday PIN")
    root.attributes("-topmost", True)
    root.resizable(False, False)
    tk.Label(root, text="New 4-digit PIN").grid(row=0, column=0, padx=10, pady=6, sticky="w")
    tk.Label(root, text="Same PIN again").grid(row=1, column=0, padx=10, pady=6, sticky="w")
    e1, e2 = tk.Entry(root, show="•", width=10), tk.Entry(root, show="•", width=10)
    e1.grid(row=0, column=1, padx=10)
    e2.grid(row=1, column=1, padx=10)

    def save(_e=None):
        result["pins"] = (e1.get().strip(), e2.get().strip())
        root.destroy()
    tk.Button(root, text="Save", width=10, command=save).grid(row=2, column=0, columnspan=2, pady=10)
    root.bind("<Return>", save)
    root.after(100, lambda: (root.focus_force(), e1.focus_set()))
    root.mainloop()
    return result.get("pins")


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
