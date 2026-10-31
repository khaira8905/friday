"""Phase 7: secrets vault and handoff."""
from __future__ import annotations

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from conftest import call, call_async, text, wait_pending

from friday import vault as vault_mod

KEY = "AIzaSyA1b2C3d4E5f6G7h8I9j0KlMnOpQrStUvW"
PAGES = {
    "/key": f"<html><head><title>API keys</title></head><body><h1>Your new key</h1><code id=k>{KEY}</code></body></html>",
    "/login": "<html><head><title>Login</title></head><body><label for=u>User</label><input id=u name=u>"
              "<label for=p>Password</label><input id=p type=password name=p></body></html>",
}


class _Site(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        body = PAGES.get(self.path, "nope").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def site(core, monkeypatch):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setenv("FRIDAY_HEADLESS", "1")
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    if core.services.get("browser"):
        core.services["browser"].close()
    httpd.shutdown()


def test_keys_on_pages_are_hidden_and_stored_safely(core, site):
    call(core, "browser_open", url=site + "/key")
    page = text(call(core, "browser_read"))
    assert KEY not in page and "secret hidden" in page
    t, out = call_async(core, "vault_store_from_page", name="gemini_key")
    p = wait_pending(core)
    assert p["payload"]["Value"] == KEY[:4] + "…" + KEY[-2:] and p["payload"]["Save as"] == "gemini_key"
    core.broker.resolve(p["id"], "approve")
    t.join(20)
    assert out["r"]["ok"] and KEY not in text(out["r"])
    assert core.services["vault"].get("gemini_key") == KEY
    assert core.services["vault"].names() == ["gemini_key"]
    assert KEY not in core.audit.file.read_text(encoding="utf-8")
    assert "gemini_key" in text(call(core, "vault_list"))


def test_no_screenshot_while_a_key_is_visible(core, site):
    call(core, "browser_open", url=site + "/key")
    r = call(core, "browser_screenshot")
    assert not r["ok"] and "API key" in text(r)


def test_fill_secret_only_on_allowed_sites(core, site, sandbox):
    core.services["vault"].set("site_password", "s3cret-value")
    t, out = call_async(core, "browser_open", url=site + "/login")   # login page -> handoff first
    for _ in range(300):
        if core.handoff_info:
            break
        time.sleep(0.05)
    core.continue_handoff()
    t.join(20)
    b = core.services["browser"]
    pw = next(e["ref"] for e in b.run(lambda: b.js("snapshot")) if e.get("type") == "password")
    r = call(core, "browser_fill_secret", ref=pw, secret="site_password")
    assert not r["ok"] and "not enabled" in text(r)

    pol = sandbox.policy_file
    text_ = pol.read_text(encoding="utf-8")
    assert "s.amizone.net" in text_                         # only Amizone is on the real list (Phase 27)
    pol.write_text(text_.replace('  sites:\n    - { host: "s.amizone.net"',
                                 '  sites:\n    - { host: "127.0.0.1", secret: "site_password" }\n    - { host: "s.amizone.net"'),
                   encoding="utf-8")
    core.policy.reload()
    assert not call(core, "browser_fill_secret", ref=pw, secret="other")["ok"]
    r = call(core, "browser_fill_secret", ref=pw, secret="site_password")
    assert r["ok"] and "s3cret" not in text(r)
    assert b.run(lambda: b.page().input_value("#p")) == "s3cret-value"
    assert "s3cret" not in core.audit.file.read_text(encoding="utf-8")


def test_request_handoff_waits_for_continue(core):
    t, out = call_async(core, "request_handoff", instruction="Log in to AI Studio with your Google account")
    for _ in range(100):
        if core.handoff_info:
            break
        time.sleep(0.02)
    assert core.handoff_info["instruction"].startswith("Log in to AI Studio")
    assert t.is_alive()
    core.continue_handoff()
    t.join(3)
    assert out["r"]["ok"] and "pressed Continue" in text(out["r"])
    assert any("Your turn" in m["text"] for m in core.messages)


def test_vault_cli(monkeypatch, capsys, sandbox):
    monkeypatch.setattr(vault_mod.getpass, "getpass", lambda prompt: "tok-123")
    monkeypatch.setattr("friday.paths.Paths", lambda: sandbox)
    assert vault_mod.main(["set", "telegram_token"]) == 0
    assert vault_mod.main(["list"]) == 0
    assert "telegram_token  (set)" in capsys.readouterr().out
    with pytest.raises(ValueError):
        vault_mod.check_name("Bad Name!")
