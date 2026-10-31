"""Gmail setup wizard. YOU run this in a terminal; Friday never runs it.

    cd C:\\Users\\GURJASHAN\\Friday
    .venv\\Scripts\\python -m friday.gmail.setup

1. You create a Google Cloud project + OAuth client (Desktop app) and download its JSON (steps printed below).
2. The wizard stores that client in Windows Credential Manager (vault name gmail_client).
3. It opens Google's sign-in page in your browser. The answer comes back to a one-time listener on
   127.0.0.1 (this laptop only), which closes right after. The refresh token goes into the vault only.
Scopes: gmail.modify + gmail.compose. Never the full-access scope that can delete mail permanently.
"""
from __future__ import annotations

import secrets
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from friday.gmail.oauth import (CLIENT_SECRET, REFRESH_SECRET, SCOPES, GmailAuthError, auth_url, exchange_code,
                                parse_client, pkce)

STEPS = """Step 1 — create your own OAuth client (about 5 minutes, free):
  1. Open https://console.cloud.google.com/ and sign in with the Gmail account Friday should use.
  2. Create a project (top bar → project picker → New project, e.g. "Friday").
  3. APIs & Services → Library → search "Gmail API" → Enable.
  4. APIs & Services → OAuth consent screen (Google Auth Platform): User type External, app name "Friday",
     your email as support and developer contact. Under Audience, add your own address as a test user.
     Tip: set Publishing status to "In production" so sign-in doesn't expire every 7 days. Google will show an
     "unverified app" warning when you sign in; that's expected for your own personal app.
  5. Clients (Credentials) → Create client → Application type "Desktop app" → Create → Download JSON.
"""


def wait_for_code(port_holder: dict, state: str, timeout: float = 300) -> str:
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


def main() -> int:
    from friday.gmail.api import GmailAPI
    from friday.gmail.oauth import TokenProvider
    from friday.paths import Paths
    from friday.state import State
    from friday.vault import Vault
    paths = Paths()
    vault = Vault(State(paths.data / "state.json"))
    print(__doc__)
    print(STEPS)
    path = input("Step 2 — drag the downloaded JSON file here (or paste its full path), then Enter: ").strip().strip('"')
    try:
        client = parse_client(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, GmailAuthError) as e:
        print(f"Couldn't read that file: {e}. Nothing was saved.")
        return 1
    import json
    vault.set(CLIENT_SECRET, json.dumps(client))
    print("OK: OAuth client saved in Windows Credential Manager. You can delete the downloaded JSON file now.\n")

    print("Step 3 — sign in. Your browser will open Google's page. Choose your account and allow access:")
    for s in SCOPES:
        print("   ", s)
    verifier, challenge = pkce()
    state = secrets.token_urlsafe(16)
    holder = {"ready": threading.Event()}
    box: dict = {}
    t = threading.Thread(target=lambda: box.setdefault("code", _safe(wait_for_code, holder, state)), daemon=True)
    t.start()
    holder["ready"].wait(5)
    redirect = f"http://127.0.0.1:{holder['port']}"
    url = auth_url(client["client_id"], redirect, challenge, state)
    webbrowser.open(url)
    print(f"(If the browser didn't open, paste this link into it:)\n{url}\n")
    t.join(310)
    code = box.get("code")
    if not isinstance(code, str):
        print(f"Sign-in failed: {code}. Run the wizard again.")
        return 1
    try:
        tokens = exchange_code(client, code, verifier, redirect)
    except GmailAuthError as e:
        print(f"{e}. Run the wizard again.")
        return 1
    if not tokens.get("refresh_token"):
        print("Google didn't send a refresh token. Remove Friday's access at https://myaccount.google.com/permissions "
              "and run the wizard again.")
        return 1
    vault.set(REFRESH_SECRET, tokens["refresh_token"])

    class _Core:   # just enough of Friday for a test call
        services = {"vault": vault}
    try:
        email = GmailAPI(TokenProvider(_Core())).profile().get("emailAddress", "?")
    except Exception as e:  # noqa: BLE001
        print(f"Saved, but the test call failed: {e}")
        return 1
    print(f"Done: Friday can use Gmail for {email}. Restart Friday, then try 'summarise my inbox'.")
    return 0


def _safe(fn, *a):
    try:
        return fn(*a)
    except GmailAuthError as e:
        return e


if __name__ == "__main__":
    sys.exit(main())
