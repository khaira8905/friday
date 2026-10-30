"""Phase 6: WhatsApp, against a local stand-in for WhatsApp Web (headless)."""
from __future__ import annotations

import threading
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from conftest import call, call_async, text, wait_pending

FAKE = """<html><body>
<div id="qr" style="display:QRDISPLAY"><canvas aria-label="Scan this QR code to link a device!"></canvas>
  <button id="link" onclick="login()">linked</button></div>
<div id="app" style="display:APPDISPLAY">
  <div role="textbox" contenteditable="true" aria-label="Search input textbox" id="search"></div>
  <div id="pane-side"></div>
  <div id="main"><div id="msgs"></div>
    <footer><div contenteditable="true" role="textbox" aria-label="Type a message" id="box"></div></footer></div>
</div>
<script>
const chats = ["Mom", "Rahul", "Rahul Sharma"];
function render(f) {
  const p = document.getElementById("pane-side"); p.innerHTML = "";
  for (const c of chats.filter(c => c.toLowerCase().includes(f.toLowerCase()))) {
    const s = document.createElement("span"); s.title = c; s.textContent = c;
    s.onclick = () => { window.openChat = c; }; p.appendChild(s); p.appendChild(document.createElement("br"));
  }
}
document.getElementById("search").addEventListener("input", e => render(e.target.innerText));
document.getElementById("box").addEventListener("keydown", e => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    const d = document.createElement("div"); d.className = "sent";
    d.textContent = window.openChat + ": " + e.target.innerText; document.getElementById("msgs").appendChild(d);
    e.target.innerText = "";
  }
});
function login() { document.getElementById("qr").style.display = "none"; document.getElementById("app").style.display = "block"; }
render("");
</script></body></html>"""


class _WA(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        qr = self.server.need_qr
        body = FAKE.replace("QRDISPLAY", "block" if qr else "none").replace("APPDISPLAY", "none" if qr else "block")
        body = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def wa(core, monkeypatch):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _WA)
    httpd.need_qr = False
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    monkeypatch.setenv("FRIDAY_HEADLESS", "1")
    real_get = core.settings.get
    monkeypatch.setattr(core.settings, "get", lambda k, d=None: url if k == "whatsapp.url" else real_get(k, d))
    yield core, httpd
    if core.services.get("browser"):
        core.services["browser"].close()
    httpd.shutdown()


def _sent(core) -> list[str]:
    b = core.services["browser"]
    return b.run(lambda: b.page().locator(".sent").all_inner_texts())


def test_send_shows_draft_then_sends(wa):
    core, _ = wa
    t, out = call_async(core, "send_whatsapp", contact="Mom", text="Reaching home by 7")
    p = wait_pending(core)
    assert p["payload"]["To"] == "Mom" and p["payload"]["Message"] == "Reaching home by 7"
    core.broker.resolve(p["id"], "approve")
    t.join(60)
    assert out["r"]["ok"], text(out["r"])
    assert _sent(core) == ["Mom: Reaching home by 7"]
    assert core.state.get("whatsapp_sent")["n"] == 1


def test_ambiguous_contact_refused(wa):
    core, _ = wa
    t, out = call_async(core, "send_whatsapp", contact="Rahul S", text="hi")
    core.broker.resolve(wait_pending(core)["id"], "approve")
    t.join(60)
    assert not out["r"]["ok"] and "no single chat" in text(out["r"])


def test_one_recipient_only(wa):
    core, _ = wa
    for contact in ("Mom, Rahul", "Mom and Rahul", "Mom; Rahul"):
        r = call(core, "send_whatsapp", contact=contact, text="hi")
        assert not r["ok"] and "one recipient" in text(r)
    assert not core.broker.list()


def test_daily_limit(wa):
    core, _ = wa
    core.state.set("whatsapp_sent", {"date": date.today().isoformat(), "n": 20})
    r = call(core, "send_whatsapp", contact="Mom", text="hi")
    assert not r["ok"] and "daily WhatsApp limit" in text(r)


def test_qr_login_is_a_handoff(wa):
    core, httpd = wa
    httpd.need_qr = True
    t, out = call_async(core, "send_whatsapp", contact="Mom", text="after login")
    core.broker.resolve(wait_pending(core)["id"], "approve")
    for _ in range(400):
        if core.handoff_info:
            break
        time.sleep(0.05)
    assert "QR code" in core.handoff_info["instruction"]
    b = core.services["browser"]
    b.run(lambda: b.page().click("#link"))      # the user "scans" the QR code
    core.continue_handoff()
    t.join(60)
    assert out["r"]["ok"], text(out["r"])
    assert _sent(core) == ["Mom: after login"]
