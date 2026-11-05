"""Gmail setup wizard. YOU run this in a terminal; Friday never runs it.

    .venv\\Scripts\\python -m friday.gmail.setup --label personal             first account (asks for the client JSON)
    .venv\\Scripts\\python -m friday.gmail.setup --label academic             another account (reuses the client)
    .venv\\Scripts\\python -m friday.gmail.setup --label personal --reauth    sign in again (e.g. after 7 days in Testing)

1. You create a Google Cloud project + OAuth client (Desktop app) and download its JSON (steps printed below).
2. The client is stored in Windows Credential Manager (vault name gmail_client); delete the JSON afterwards.
3. Google's sign-in opens in your browser. The answer comes back to a one-time listener on 127.0.0.1 (this laptop
   only). The account's refresh token goes into the vault only, as gmail_token_<label>.
Scopes: gmail.modify + gmail.compose. Never the full-access scope that can delete mail permanently.
"""
from __future__ import annotations

import json
import secrets
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from friday.gmail.oauth import CLIENT_SECRET, SCOPES, GmailAuthError, auth_url, exchange_code, parse_client, pkce

STEPS = """Step 1 — create your own OAuth client (about 5 minutes, free):
  1. Open https://console.cloud.google.com/ and sign in.
  2. Create a project (e.g. "Friday"), then APIs & Services → Library → "Gmail API" → Enable.
  3. Google Auth Platform → Branding/Audience: External, app name "Friday", your addresses as test users.
  4. Clients → Create client → "Desktop app" → Create → Download JSON.
"""


def wait_for_code(port_holder: dict, state: str, timeout: float = 600) -> str:
    result: dict = {}
    done = threading.Event()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            q = parse_qs(urlparse(self.path).query)
            ok = q.get("state", [""])[0] == state and "code" in q
            if ok:
                result["code"] = q["code"][0]
            else:
                result["error"] = q.get("error", ["state mismatch"])[0]
            msg = b"Friday: Gmail is connected. You can close this tab." if ok else b"Friday: sign-in failed."
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)
            done.set()

    httpd = HTTPServer(("127.0.0.1", 0), H)
    port_holder["port"] = httpd.server_address[1]
    port_holder["ready"].set()
    httpd.timeout = 1
    end = time.time() + timeout
    while not done.is_set() and time.time() < end:
        httpd.handle_request()
    httpd.server_close()
    if "code" not in result:
        raise GmailAuthError(f"sign-in didn't finish ({result.get('error', 'timed out')})")
    return result["code"]


def sign_in(client: dict, hint: str = "", open_url=webbrowser.open, timeout: float = 600) -> tuple[str, str]:
    """Runs the browser sign-in; returns (refresh token, signed-in address)."""
    verifier, challenge = pkce()
    state = secrets.token_urlsafe(16)
    holder: dict = {"ready": threading.Event()}
    box: dict = {}

    def listen():
        try:
            box["code"] = wait_for_code(holder, state, timeout)
        except GmailAuthError as e:
            box["error"] = e
    t = threading.Thread(target=listen, daemon=True)
    t.start()
    holder["ready"].wait(5)
    redirect = f"http://127.0.0.1:{holder['port']}"
    url = auth_url(client["client_id"], redirect, challenge, state) + (f"&login_hint={hint}" if hint else "")
    open_url(url)
    print(f"(If the browser didn't open, paste this link into it:)\n{url}\n")
    t.join(timeout + 10)
    if "code" not in box:
        raise box.get("error") or GmailAuthError("sign-in didn't finish")
    tokens = exchange_code(client, box["code"], verifier, redirect)
    if not tokens.get("refresh_token"):
        raise GmailAuthError("Google didn't send a refresh token; remove Friday at "
                             "https://myaccount.google.com/permissions and try again")
    req = urllib.request.Request("https://gmail.googleapis.com/gmail/v1/users/me/profile",
                                 headers={"Authorization": "Bearer " + tokens["access_token"]})
    email = json.loads(urllib.request.urlopen(req, timeout=30).read())["emailAddress"].lower()
    return tokens["refresh_token"], email


def main(argv: list[str]) -> int:
    from friday.gmail import accounts
    from friday.paths import Paths
    from friday.state import State
    from friday.vault import Vault
    label = argv[argv.index("--label") + 1] if "--label" in argv else "personal"
    if not accounts.LABEL_RX.match(label):
        print("Labels are short lower-case words, like personal or academic.")
        return 2
    state = State(Paths().data / "state.json")
    vault = Vault(state)
    print(__doc__)
    if "--imap" in argv:
        email = argv[argv.index("--email") + 1].strip().lower() if "--email" in argv else ""
        return imap_setup(label, state, vault, email)
    raw = vault.get(CLIENT_SECRET)
    if not raw:
        print(STEPS)
        path = input("Drag the downloaded client JSON here (or paste its path), then Enter: ").strip().strip('"')
        try:
            client = parse_client(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError, GmailAuthError) as e:
            print(f"Couldn't read that file: {e}. Nothing was saved.")
            return 1
        vault.set(CLIENT_SECRET, json.dumps(client))
        print("OAuth client saved in Windows Credential Manager. You can delete the downloaded JSON now.\n")
    else:
        client = parse_client(raw)
    known = {a["label"]: a.get("email", "") for a in state.get("gmail_accounts") or []}
    hint = known.get(label, "")
    print(f"Signing in the '{label}' account{' (' + hint + ')' if hint else ''}. Pick that account in the browser; "
          "Google may say the app isn't verified (it's your own): Advanced → Go to Friday, then Allow.")
    for s in SCOPES:
        print("   ", s)
    try:
        refresh, email = sign_in(client, hint)
    except GmailAuthError as e:
        print(f"Sign-in failed: {e}")
        return 1
    if hint and email != hint.lower():
        print(f"You signed in as {email}, but '{label}' is {hint}. Nothing was saved; run it again.")
        return 1
    vault.set(accounts.secret_name(label), refresh)
    accounts.add(_Core(state, vault), label, email, backend="oauth")
    signed = dict(state.get("gmail_signed_in") or {})
    signed[label] = time.time()          # the day-6 re-sign-in reminder counts from here
    state.set("gmail_signed_in", signed)
    print(f"Done: '{label}' = {email}. Restart Friday, then try 'summarise my {label} mail'.")
    return 0


_WINDOW = "--window" in sys.argv


def _ask_masked(title: str, window_title: str = "Friday: Gmail app password",
                hint: str = "16 letters; paste with Ctrl+V. It shows as dots.") -> str:
    """A small window with one masked box: Ctrl+V paste works there (a console password prompt can't paste)."""
    import tkinter as tk
    out = {"v": ""}
    root = tk.Tk()
    root.title(window_title)
    root.attributes("-topmost", True)
    root.resizable(False, False)
    tk.Label(root, text=title + "\n(" + hint + ")").pack(padx=12, pady=(10, 4))
    e = tk.Entry(root, show="•", width=28)
    e.pack(padx=12)

    def save(_e=None):
        out["v"] = e.get()
        root.destroy()
    tk.Button(root, text="Save", width=12, command=save).pack(pady=10)
    root.bind("<Return>", save)
    root.after(100, lambda: (root.focus_force(), e.focus_set()))
    root.mainloop()
    return out["v"]


class _Core:   # enough of Friday for the registry helpers
    def __init__(self, state, vault):
        self.state, self.services = state, {"vault": vault}


def imap_setup(label: str, state, vault, email: str = "") -> int:
    """Switch an account to IMAP/SMTP with a Google app password (entered hidden; stored only in the vault)."""
    import getpass

    from friday.gmail import accounts
    from friday.gmail.api import GmailError
    from friday.gmail.imap import ImapGmail
    known = {a["label"]: a.get("email", "") for a in state.get("gmail_accounts") or []}
    address = email or known.get(label) or input(f"Gmail ADDRESS (not the password) for '{label}': ").strip().lower()
    if "@" not in address:
        print("That isn't an email address. Nothing was saved. (Run again with --email you@example.com)")
        return 1
    print(f"IMAP/SMTP for '{label}' ({address}). Create an app password at https://myaccount.google.com/apppasswords "
          "(2-Step Verification must be on). Type it below; nothing will show while you type.")
    from friday.audit import Audit
    from friday.paths import Paths
    audit = Audit(Paths().logs)

    def outcome(ok: bool, why: str) -> int:   # the reason only, never the password
        audit.log("gmail_imap_setup", {"account": label, "address": address}, "-", "user" if ok else "error", why,
                  origin="user")
        print(why)
        return 0 if ok else 1
    pw = "".join((_ask_masked(f"Google app password for {address}") if _WINDOW
                  else getpass.getpass("App password (hidden): ")).split())
    if len(pw) != 16 or not pw.isalpha():
        return outcome(False, f"Google app passwords are 16 letters (got {len(pw)} characters"
                              f"{'' if pw.isalpha() or not pw else ', not all letters'}). Nothing was saved.")
    try:
        ImapGmail(address, lambda: pw).label_info("INBOX")
    except GmailError as e:
        return outcome(False, f"Couldn't sign in to Gmail IMAP: {e}. Nothing was saved.")
    vault.set(accounts.app_password_name(label), pw)
    accounts.add(_Core(state, vault), label, address, backend="imap")
    return outcome(True, f"Done: '{label}' now uses IMAP/SMTP (no weekly re-sign-in). Restart Friday.")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
