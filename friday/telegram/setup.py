"""Phone remote setup wizard. YOU run this in a terminal; Friday never runs it.

    cd C:\\Users\\GURJASHAN\\Friday
    .venv\\Scripts\\python -m friday.telegram.setup

Steps: create the bot with BotFather -> paste its token (hidden; stored in Windows Credential Manager) ->
send the bot one message from your phone so the wizard learns your numeric user ID -> confirm it is you ->
the ID is written to config/policy.yaml (telegram.allowed_user_id) -> choose a 4-digit PIN (stored as a
salted hash) -> a test message. Then restart Friday.
"""
from __future__ import annotations

import getpass
import re
import sys
import time

from friday.paths import Paths
from friday.telegram.api import TelegramAPI, TelegramError
from friday.telegram.bot import TOKEN_SECRET
from friday.telegram.pin import PIN_RX, SECRET, make_hash

TOKEN_RX = re.compile(r"^\d{6,12}:[A-Za-z0-9_\-]{30,}$")


def ask(prompt: str) -> str:
    return input(prompt).strip()


def set_allowed_id(policy_file, uid: int) -> None:
    """Changes only the telegram.allowed_user_id line; the rest of your policy file stays as it is."""
    text = policy_file.read_text(encoding="utf-8")
    new, n = re.subn(r"(?m)^(telegram:\s*\n(?:[ \t]+#.*\n)*[ \t]+allowed_user_id:)[ \t]*[^\n#]*",
                     lambda m: f"{m.group(1)} {uid}", text, count=1)
    if n != 1:
        raise RuntimeError("couldn't find telegram.allowed_user_id in policy.yaml; add it by hand:\n"
                           f"telegram:\n  allowed_user_id: {uid}")
    policy_file.write_text(new, encoding="utf-8")


def wait_for_first_message(api: TelegramAPI, minutes: int = 5) -> dict | None:
    end = time.time() + minutes * 60
    offset = None
    while time.time() < end:
        for u in api.get_updates(offset, timeout=20):
            offset = u["update_id"] + 1
            msg = u.get("message") or {}
            if msg.get("chat", {}).get("type") == "private" and msg.get("from"):
                api.get_updates(offset, timeout=0)          # mark it read so Friday doesn't act on it
                return msg["from"]
    return None


def main() -> int:
    from friday.state import State
    from friday.vault import Vault
    paths = Paths()
    vault = Vault(State(paths.data / "state.json"))
    print(__doc__)
    print("Step 1 — create the bot (on your phone or at https://web.telegram.org):")
    print("  1. Open a chat with @BotFather (the one with the blue tick).")
    print("  2. Send /newbot, give it a name (e.g. 'Friday') and a username ending in 'bot'.")
    print("  3. BotFather replies with a token like 123456789:AA...  Keep it secret.\n")
    token = getpass.getpass("Paste the bot token here (hidden), then Enter: ").strip()
    if not TOKEN_RX.match(token):
        print("That doesn't look like a bot token. Nothing was saved.")
        return 1
    api = TelegramAPI(token)
    try:
        me = api.get_me()
    except TelegramError as e:
        print(f"Telegram didn't accept it: {e}. Nothing was saved.")
        return 1
    vault.set(TOKEN_SECRET, token)
    print(f"OK: bot @{me.get('username')} — token saved in Windows Credential Manager.\n")

    print("Step 2 — your user ID.")
    print(f"  On your phone, open https://t.me/{me.get('username')} , press Start (or send 'hi').")
    print("  Waiting up to 5 minutes...")
    user = wait_for_first_message(api)
    if not user:
        print("No message arrived. Run the wizard again when ready (the token is already saved).")
        return 1
    name = " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x)
    print(f"  Message from: {name} (@{user.get('username', '-')}), user ID {user['id']}")
    if ask("Is that you? Only this account will be able to control Friday. [y/N] ").lower() != "y":
        print("Not saved. Run the wizard again.")
        return 1
    set_allowed_id(paths.policy_file, int(user["id"]))
    print(f"OK: config/policy.yaml now allows only user ID {user['id']}.\n")

    print("Step 3 — a 4-digit PIN for /screen and /get (5 wrong tries lock the remote).")
    while True:
        p1 = getpass.getpass("New PIN (hidden): ").strip()
        p2 = getpass.getpass("Same PIN again: ").strip()
        if p1 == p2 and PIN_RX.match(p1):
            break
        print("They didn't match or weren't 4 digits. Try again.")
    vault.set(SECRET, make_hash(p1))
    state = State(paths.data / "state.json")
    state.set("telegram_locked", False)
    state.set("telegram_pin_failures", 0)
    print("OK: PIN saved (only a salted hash is stored).\n")

    try:
        api.send(int(user["id"]), "Friday's phone remote is set up. Restart Friday on the laptop, then send /help.")
        print("A test message was sent to your phone.")
    except TelegramError as e:
        print(f"(Couldn't send the test message: {e})")
    print("Done. Restart Friday (tray → Quit, then start it again) to switch the phone remote on.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
