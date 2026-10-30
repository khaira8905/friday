"""Secrets vault: Windows Credential Manager via `keyring` (service "Friday").

Friday refers to secrets by NAME only. Values are fetched at the moment of use inside a tool and never
put in prompts, logs or memory. data/state.json keeps the list of names (keyring can't enumerate).

You can manage secrets yourself:
    .venv\\Scripts\\python -m friday.vault list
    .venv\\Scripts\\python -m friday.vault set gemini_key        (asks for the value, hidden)
    .venv\\Scripts\\python -m friday.vault delete gemini_key
"""
from __future__ import annotations

import getpass
import re
import sys
from typing import TYPE_CHECKING

import keyring
import keyring.errors

if TYPE_CHECKING:
    from friday.state import State

SERVICE = "Friday"
NAME_RX = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
# Shapes of real keys/tokens; used to hide them from page text and to find them on a page.
KEY_RX = re.compile(r"\b(AIza[0-9A-Za-z_\-]{30,}|sk-[A-Za-z0-9_\-]{20,}|ghp_[A-Za-z0-9]{30,}|"
                    r"github_pat_[A-Za-z0-9_]{30,}|\d{8,10}:[A-Za-z0-9_\-]{30,}|ya29\.[0-9A-Za-z_\-]{20,})")


def check_name(name: str) -> str:
    if not NAME_RX.match(name or ""):
        raise ValueError("secret names are lower_case like gemini_key or amizone_password")
    return name


def mask(text: str) -> str:
    return KEY_RX.sub("[secret hidden — use vault_store_from_page to save it]", text or "")


class Vault:
    def __init__(self, state: "State"):
        self.state = state

    def names(self) -> list[str]:
        return list(self.state.get("vault_names") or [])

    def has(self, name: str) -> bool:
        return keyring.get_password(SERVICE, check_name(name)) is not None

    def get(self, name: str) -> str | None:
        """Only call this inside a tool, right where the value is used."""
        return keyring.get_password(SERVICE, check_name(name))

    def set(self, name: str, value: str) -> None:
        if not value:
            raise ValueError("empty secret")
        keyring.set_password(SERVICE, check_name(name), value)
        names = self.names()
        if name not in names:
            self.state.set("vault_names", names + [name])

    def delete(self, name: str) -> bool:
        try:
            keyring.delete_password(SERVICE, check_name(name))
            ok = True
        except keyring.errors.PasswordDeleteError:
            ok = False
        self.state.set("vault_names", [n for n in self.names() if n != name])
        return ok


def main(argv: list[str]) -> int:
    from friday.paths import Paths
    from friday.state import State
    vault = Vault(State(Paths().data / "state.json"))
    if not argv or argv[0] == "list":
        names = vault.names()
        print("\n".join(f"{n}  {'(set)' if vault.has(n) else '(missing)'}" for n in names) or "Vault is empty.")
    elif argv[0] == "set" and len(argv) == 2:
        vault.set(argv[1], getpass.getpass(f"Value for {argv[1]} (hidden): "))
        print(f"Saved {argv[1]} in Windows Credential Manager.")
    elif argv[0] == "delete" and len(argv) == 2:
        print("Deleted." if vault.delete(argv[1]) else "Not found.")
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
