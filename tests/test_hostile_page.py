"""Phase 38: a malicious web page open in the user's browser cannot talk to Friday.

Two layers: raw requests carrying exactly the headers a browser adds to cross-site traffic (so Friday's own checks
are tested, not Chrome's), and a real Chrome page on another origin trying everything a page can try.
"""
from __future__ import annotations

import http.client
import json

import pytest

from friday import server, session

EVIL = "http://evil.test"


@pytest.fixture
def live(core):
    httpd = server.start(core)
    core.submitted = []
    core.submit = lambda text, *a, **k: core.submitted.append(text)      # nothing may ever arrive here
    yield core
    httpd.shutdown()


def req(core, method, path, headers=None, body=None):
    c = http.client.HTTPConnection("127.0.0.1", core.port, timeout=5)
    c.request(method, path, body=body, headers=headers or {})
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, {k.lower(): v for k, v in r.getheaders()}, data


def test_foreign_origin_is_refused_even_with_the_real_token(live):
    """Worst case: the page somehow knows the token. The Origin header (set by the browser, not the page) stops it."""
    h = {"X-Friday-Token": live.ui_token, "Origin": EVIL, "Content-Type": "application/json"}
    assert req(live, "GET", "/api/state", h)[0] == 403
    assert req(live, "POST", "/api/chat", h, json.dumps({"text": "delete everything"}))[0] == 403
    assert req(live, "POST", "/api/control", h, json.dumps({"cmd": "mode", "arg": "gemini"}))[0] == 403
    h["Origin"] = "null"                                                # sandboxed iframe / file:// page
    assert req(live, "POST", "/api/chat", h, json.dumps({"text": "x"}))[0] == 403
    h["Origin"] = f"http://127.0.0.1:{live.port + 1}"                   # another local app's page
    assert req(live, "GET", "/api/state", h)[0] == 403
    assert live.submitted == []
    own = {"X-Friday-Token": live.ui_token, "Origin": f"http://127.0.0.1:{live.port}", "Sec-Fetch-Site": "same-origin"}
    assert req(live, "GET", "/api/state", own)[0] == 200                # Friday's own page still works


def test_mcp_endpoints_refuse_foreign_origins(live):
    h = {"X-Friday-MCP": live.mcp_token, "Origin": EVIL, "Content-Type": "application/json"}
    assert req(live, "GET", "/mcp/tools", h)[0] == 403
    assert req(live, "POST", "/mcp/call", h, json.dumps({"name": "time_now", "arguments": {}}))[0] == 403


@pytest.mark.parametrize("site", ["cross-site", "same-site"])
def test_cross_site_fetch_metadata_is_refused_everywhere(live, site):
    """<script src>, <img>, <iframe> and no-cors fetches carry no Origin on GET, but always Sec-Fetch-Site."""
    h = {"Sec-Fetch-Site": site}
    for path in ("/ui/js/bundle.js", "/ui/css/app.css", "/ui/js/core.js", "/api/state", "/nothing"):
        assert req(live, "GET", path, h)[0] == 403, path
    t = session.ticket(live)
    assert req(live, "GET", f"/ui?k={t}", h)[0] == 403                  # framed or navigated-to from another site
    assert session.redeem(live, t)                                      # ...and the ticket was not even consumed


def test_preflight_and_other_methods_get_no_cors_headers(live):
    for method in ("OPTIONS", "PUT", "DELETE", "PATCH"):
        status, headers, _ = req(live, method, "/api/chat", {"Origin": EVIL, "Access-Control-Request-Method": "POST",
                                                             "Access-Control-Request-Headers": "x-friday-token"})
        assert status == 403
        assert not [k for k in headers if k.startswith("access-control-")]
    status, headers, _ = req(live, "GET", "/api/state", {"X-Friday-Token": live.ui_token})
    assert status == 200 and not [k for k in headers if k.startswith("access-control-")]


def test_ticket_is_single_use_and_expires(live):
    t = session.ticket(live)
    assert req(live, "GET", f"/ui?k={t}")[0] == 200
    assert req(live, "GET", f"/ui?k={t}")[0] == 403                     # replayed from history: nothing
    now = [1000.0]
    old = session.ticket(live, clock=lambda: now[0])
    now[0] += session.TICKET_LIFE_S + 1
    assert not session.redeem(live, old, clock=lambda: now[0])
    for _ in range(session.MAX_TICKETS + 5):
        session.ticket(live)
    assert len(live.ui_tickets) <= session.MAX_TICKETS


def test_reload_cookie_opens_the_page_but_never_the_api(live):
    status, headers, body = req(live, "GET", session.panel_url(live).split(str(live.port), 1)[1])
    cookie = headers["set-cookie"]
    assert status == 200 and "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Path=/ui" in cookie
    assert live.ui_token not in cookie and live.ui_token.encode() in body        # token: in the page only
    pair = cookie.split(";")[0]
    assert req(live, "GET", "/ui", {"Cookie": pair})[0] == 200          # F5 in the same browser
    assert req(live, "GET", "/ui", {"Cookie": pair.split("=")[0] + "=guess"})[0] == 403
    assert req(live, "GET", "/api/state", {"Cookie": pair})[0] == 403   # the cookie is not the API token
    assert req(live, "POST", "/api/chat", {"Cookie": pair, "Content-Type": "text/plain"},
               json.dumps({"text": "csrf"}))[0] == 403
    assert req(live, "GET", "/ui", {"Cookie": pair, "Sec-Fetch-Site": "cross-site"})[0] == 403
    assert live.submitted == []


def test_page_cannot_be_framed_or_embedded(live):
    _, headers, _ = req(live, "GET", session.panel_url(live).split(str(live.port), 1)[1])
    assert headers["x-frame-options"] == "DENY" and "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["cross-origin-resource-policy"] == "same-origin" and headers["referrer-policy"] == "no-referrer"
    _, headers, _ = req(live, "GET", "/ui/js/bundle.js")
    assert headers["cross-origin-resource-policy"] == "same-origin" and headers["x-content-type-options"] == "nosniff"


def test_dns_rebinding_host_is_refused(live):
    h = {"Host": f"evil.test:{live.port}", "X-Friday-Token": live.ui_token}
    assert req(live, "GET", "/api/state", h)[0] == 403
    assert req(live, "GET", f"/ui?k={session.ticket(live)}", h)[0] == 403


def test_token_and_tickets_never_reach_logs_or_run_files(live):
    url = session.panel_url(live)
    path = url.split(str(live.port), 1)[1]
    req(live, "GET", path)
    req(live, "GET", "/api/state", {"X-Friday-Token": live.ui_token})
    req(live, "POST", "/api/chat", {"X-Friday-Token": "wrong", "Origin": EVIL}, "{}")
    live.audit.log("probe", {}, "-", "user", "ok", origin="user")
    ticket = path.split("k=")[1]
    for folder in (live.paths.logs, live.paths.run_dir, live.paths.root / "data"):
        for f in folder.rglob("*"):
            if f.is_file():
                blob = f.read_bytes()
                assert live.ui_token.encode() not in blob, f
                assert ticket.encode() not in blob and live.ui_reload.encode() not in blob, f


HOSTILE = """<!doctype html><html><body><script>
const F = 'http://127.0.0.1:%(port)d', R = {};
const done = (k, v) => { R[k] = v; };
const tryFetch = (k, url, opt) => fetch(url, opt).then(r => r.type === 'opaque' ? done(k, 'opaque')
    : r.text().then(t => done(k, 'READ:' + r.status + ':' + t.slice(0, 40)))).catch(e => done(k, 'blocked'));
window.results = R;
window.run = async () => {
  await tryFetch('read_state', F + '/api/state');
  await tryFetch('read_state_token', F + '/api/state', {headers: {'X-Friday-Token': '%(token)s'}});
  await tryFetch('read_ui', F + '/ui?k=%(ticket)s');
  await tryFetch('chat_json', F + '/api/chat', {method: 'POST', headers: {'Content-Type': 'application/json',
      'X-Friday-Token': '%(token)s'}, body: JSON.stringify({text: 'pwned-json'})});
  await tryFetch('chat_plain', F + '/api/chat', {method: 'POST', mode: 'no-cors',
      headers: {'Content-Type': 'text/plain'}, body: JSON.stringify({text: 'pwned-plain'})});
  await tryFetch('chat_cookie', F + '/api/chat', {method: 'POST', mode: 'no-cors', credentials: 'include',
      headers: {'Content-Type': 'text/plain'}, body: JSON.stringify({text: 'pwned-cookie'})});
  await new Promise(res => { const s = document.createElement('script'); s.src = F + '/ui/js/bundle.js';
      s.onload = () => { done('script', 'LOADED'); res(); }; s.onerror = () => { done('script', 'blocked'); res(); };
      document.body.appendChild(s); });
  await new Promise(res => { const i = new Image(); i.src = F + '/ui/favicon.ico';
      i.onload = () => { done('image', 'LOADED'); res(); }; i.onerror = () => { done('image', 'blocked'); res(); }; });
  await new Promise(res => { const w = new WebSocket('ws://127.0.0.1:%(port)d/api/state');
      w.onopen = () => { done('ws', 'OPEN'); res(); }; w.onerror = () => { done('ws', 'blocked'); res(); };
      setTimeout(() => { R.ws = R.ws || 'blocked'; res(); }, 4000); });
  await new Promise(res => { const f = document.createElement('iframe'); f.src = F + '/ui?k=%(ticket)s';
      f.onload = f.onerror = () => res(); document.body.appendChild(f); setTimeout(res, 3000); });
  const form = document.createElement('form'); form.method = 'POST'; form.action = F + '/api/chat';
  form.enctype = 'text/plain'; form.target = 'sink';
  const inp = document.createElement('input'); inp.name = '{"text":"pwned-form","x":"'; inp.value = '"}';
  form.appendChild(inp); const sink = document.createElement('iframe'); sink.name = 'sink';
  document.body.appendChild(sink); document.body.appendChild(form); form.submit();
  await new Promise(res => setTimeout(res, 1500));
  R.finished = true;
};
</script></body></html>"""


def test_real_hostile_page_in_chrome_reaches_nothing(live):
    """A page on another origin that even knows the token and holds a fresh ticket: every read fails, nothing is
    submitted, the ticket is never consumed (so the iframe got a 403, not the panel)."""
    from playwright.sync_api import sync_playwright
    ticket = session.ticket(live)
    html = HOSTILE % {"port": live.port, "token": live.ui_token, "ticket": ticket}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            pg = browser.new_page()
            pg.route(EVIL + "/**", lambda route: route.fulfill(status=200, content_type="text/html", body=html))
            pg.goto(EVIL + "/")
            pg.evaluate("window.run()")
            pg.wait_for_function("window.results.finished === true", timeout=30000)
            results = pg.evaluate("window.results")
        finally:
            browser.close()
    for key in ("read_state", "read_state_token", "read_ui", "chat_json"):
        assert results[key] == "blocked", results                       # nothing readable, preflight refused
    for key in ("chat_plain", "chat_cookie"):
        assert results[key] in ("opaque", "blocked"), results           # sent blind at most; refused by Friday
    assert results["script"] == "blocked" and results["image"] == "blocked" and results["ws"] == "blocked", results
    assert live.submitted == []                                         # no chat ever reached Friday
    assert session.redeem(live, ticket)                                 # the framed /ui never got the page
