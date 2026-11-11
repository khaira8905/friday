"""Phase 2: chat panel server endpoints and the orb image."""
from __future__ import annotations

import http.client
import json
import threading
import time
import urllib.error
import urllib.request

import pytest
from conftest import wait_pending

from friday import server
from friday.orb import draw_orb


@pytest.fixture
def live(core):
    httpd = server.start(core)
    yield core
    httpd.shutdown()


def _get(core, path, token=None):
    """Like the panel (WebView2), asks for gzip: large uncompressed responses stalled on this laptop (round 7)."""
    import gzip
    headers = {"X-Friday-Token": token} if token else {}
    headers["Accept-Encoding"] = "gzip"
    req = urllib.request.Request(f"http://127.0.0.1:{core.port}{path}", headers=headers)
    with urllib.request.urlopen(req, timeout=5) as r:
        body = r.read()
        return r.status, gzip.decompress(body) if r.headers.get("Content-Encoding") == "gzip" else body


def _post(core, path, body):
    req = urllib.request.Request(f"http://127.0.0.1:{core.port}{path}", data=json.dumps(body).encode(),
                                 headers={"X-Friday-Token": core.ui_token, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def test_panel_needs_token(live):
    with pytest.raises(urllib.error.HTTPError):
        _get(live, "/ui?k=wrong")
    with pytest.raises(urllib.error.HTTPError):
        _get(live, f"/ui?t={live.ui_token}")                        # Phase 38: the token in a URL opens nothing
    from friday import session
    status, body = _get(live, session.panel_url(live).split(str(live.port), 1)[1])
    assert status == 200 and b"/ui/js/bundle.js" in body            # Phase 31: one bundle for every script
    assert _get(live, "/ui/js/core.js")[0] == 200
    bundle = _get(live, "/ui/js/bundle.js")[1]
    raw = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{live.port}/ui/js/bundle.js",
                                                        headers={"Accept-Encoding": "gzip"}), timeout=5)
    assert raw.headers["Content-Encoding"] == "gzip" and int(raw.headers["Content-Length"]) < len(bundle) / 2
    assert b"---- core.js ----" in bundle and bundle.index(b"core.js") < bundle.index(b"settings.js")
    with pytest.raises(urllib.error.HTTPError):
        _get(live, "/ui/../config/policy.yaml")
    with pytest.raises(urllib.error.HTTPError):
        _get(live, "/api/state")              # no token


def test_host_header_checked(live):
    conn = http.client.HTTPConnection("127.0.0.1", live.port, timeout=5)
    conn.request("GET", "/api/state", headers={"Host": "evil.example", "X-Friday-Token": live.ui_token})
    assert conn.getresponse().status == 403


def test_confirmation_round_trip_over_api(live, sandbox):
    target = sandbox.friday_downloads / "ui.txt"
    out = {}
    threading.Thread(target=lambda: out.setdefault("r", live.gate.call(
        "write_file", {"path": str(target), "content": "x"}, origin="brain:claude")), daemon=True).start()
    p = wait_pending(live)
    state = json.loads(_get(live, "/api/state", live.ui_token)[1])
    assert state["pending"][0]["payload"]["Write to"] == str(target)
    assert _post(live, "/api/confirm", {"id": p["id"], "decision": "edit",
                                        "args": {"path": str(target), "content": "edited"}})["ok"]
    for _ in range(100):
        if "r" in out:
            break
        time.sleep(0.02)
    assert out["r"]["ok"] and target.read_text(encoding="utf-8") == "edited"


def test_chat_and_messages(live):
    _post(live, "/api/chat", {"text": "hello there"})
    msgs = json.loads(_get(live, "/api/messages?since=0", live.ui_token)[1])["messages"]
    assert msgs[-1]["text"] == "hello there" and msgs[-1]["role"] == "user"


def test_control_brain_switch_is_user_only(live):
    r = _post(live, "/api/control", {"cmd": "brain", "arg": "claude"})
    assert r["ok"] and "Claude" in r["reply"]
    with pytest.raises(urllib.error.HTTPError):
        _post(live, "/api/control", {"cmd": "rm -rf"})


def test_orb_image_round_and_transparent():
    img = draw_orb(112, "attention", pending=2, gemini=True)
    assert img.size == (112, 112)
    assert img.getpixel((0, 0))[3] == 0            # corners transparent
    assert img.getpixel((40, 40))[3] == 255        # core opaque
