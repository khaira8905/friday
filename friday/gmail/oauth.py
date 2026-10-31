"""Google OAuth for the user's own Gmail (installed-app flow with PKCE). Standard library only.

Secrets live only in the vault:
- `gmail_client`         the OAuth client (JSON with client_id / client_secret) the user created in Google Cloud
- `gmail_refresh_token`  from the user's sign-in
Access tokens are kept in memory only and refreshed when they expire.

Scopes: gmail.modify (read, labels, archive, mark read, Trash) + gmail.compose (drafts and send).
Never https://mail.google.com/ (the only scope that can delete mail permanently).
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday

SCOPES = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.compose"]
AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"
CLIENT_SECRET = "gmail_client"
REFRESH_SECRET = "gmail_refresh_token"


class GmailAuthError(Exception):
    pass


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def auth_url(client_id: str, redirect_uri: str, challenge: str, state: str) -> str:
    return AUTH_URI + "?" + urllib.parse.urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "scope": " ".join(SCOPES),
        "code_challenge": challenge, "code_challenge_method": "S256", "state": state,
        "access_type": "offline", "prompt": "consent"})


def parse_client(text: str) -> dict:
    """Accepts Google's downloaded client JSON ({"installed": {...}}) or {"client_id", "client_secret"}."""
    data = json.loads(text)
    data = data.get("installed") or data.get("web") or data
    if not data.get("client_id") or not data.get("client_secret"):
        raise GmailAuthError("that isn't an OAuth client file (no client_id / client_secret)")
    return {"client_id": data["client_id"], "client_secret": data["client_secret"]}


def post_form(url: str, fields: dict, timeout: float = 30) -> dict:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode(), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read().decode("utf-8", "replace"))
            msg = err.get("error_description") or err.get("error") or str(e.reason)
        except Exception:  # noqa: BLE001
            msg = str(e.reason)
        raise GmailAuthError(f"Google sign-in error: {msg}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise GmailAuthError(f"Google not reachable: {e}") from None


def exchange_code(client: dict, code: str, verifier: str, redirect_uri: str, token_uri: str = TOKEN_URI) -> dict:
    return post_form(token_uri, {"code": code, "client_id": client["client_id"],
                                 "client_secret": client["client_secret"], "redirect_uri": redirect_uri,
                                 "grant_type": "authorization_code", "code_verifier": verifier})


class TokenProvider:
    """Gives a valid access token, refreshing it from the vault's refresh token when needed."""

    def __init__(self, core: "Friday", token_uri: str = TOKEN_URI, refresh_secret: str = REFRESH_SECRET):
        self.core = core
        self.token_uri = token_uri
        self.refresh_secret = refresh_secret   # gmail_token_<label> for each connected account
        self._token = ""
        self._expires = 0.0
        self._lock = threading.Lock()

    def configured(self) -> bool:
        v = self.core.services["vault"]
        return v.has(CLIENT_SECRET) and v.has(self.refresh_secret)

    def token(self) -> str:
        with self._lock:
            if self._token and time.time() < self._expires - 60:
                return self._token
            vault = self.core.services["vault"]
            raw, refresh = vault.get(CLIENT_SECRET), vault.get(self.refresh_secret)
            if not raw or not refresh:
                raise GmailAuthError("Gmail isn't set up yet (run: python -m friday.gmail.setup)")
            client = parse_client(raw)
            data = post_form(self.token_uri, {"client_id": client["client_id"],
                                              "client_secret": client["client_secret"],
                                              "refresh_token": refresh, "grant_type": "refresh_token"})
            if not data.get("access_token"):
                raise GmailAuthError("Google didn't return an access token; run the Gmail setup again")
            self._token = data["access_token"]
            self._expires = time.time() + float(data.get("expires_in") or 3000)
            return self._token

    def forget(self) -> None:
        with self._lock:
            self._token, self._expires = "", 0.0
