"""The Friday button on Amizone pages (2026-12-06, user request): extension/amizone/button.js, the "button" and
"shareProgress" messages in background.js, the host's "wake" message (friday/amizone/wake.py) and the daemon opening
the Amizone tab it asked for.

The button runs in a real headless Chrome on the made-up sample pages (served as s.amizone.net, no network) with a
stand-in for chrome.runtime. Nothing here starts the real Friday: the starter is a fake, and the single-instance
names carry the tests' own tag (tests/conftest.py)."""
from __future__ import annotations

import io
import json
import re
import subprocess
import time
from pathlib import Path

import pytest

from friday import instance
from friday.amizone import bridge, extension_setup, inbox, native_host, schema, wake

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "extension" / "amizone"
DATA = Path(__file__).parent / "data" / "amizone"
BUTTON = (EXT / "button.js").read_text(encoding="utf-8")
EXT_ID = extension_setup.extension_id()


# ---- the button's code: a real click only, nothing read from the page, nothing but two messages --------------------
def test_button_only_answers_a_real_click_and_reads_nothing():
    assert "e.isTrusted" in BUTTON and 'attachShadow({ mode: "closed" })' in BUTTON
    for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", ".value", "document.cookie", "localStorage",
                "fetch(", "XMLHttpRequest", "chrome.storage", "chrome.tabs", "eval(", "new Function"):
        assert bad not in BUTTON, bad
    assert set(re.findall(r"cmd:\s*\"(\w+)\"", BUTTON)) == {"button", "shareProgress"}
    assert set(re.findall(r"chrome\.\w+\.\w+", BUTTON)) == {"chrome.runtime.sendMessage"}


def test_pages_may_only_ask_for_the_button_and_its_progress():
    bg = (EXT / "background.js").read_text(encoding="utf-8")
    assert 'const PAGE_CMDS = ["button", "shareProgress"];' in bg
    assert "sender.frameId === 0" in bg and 'startsWith(ORIGIN + "/")' in bg
    assert "if (!onAmizone || !PAGE_CMDS.includes(msg.cmd)) return false;" in bg
    assert '{ v: 1, kind: "wake" }' in bg                       # the wake message carries nothing else


# ---- the button in a real Chrome ---------------------------------------------------------------------------------
STUB = """
window.__sent = []; window.__polls = 0;
const rt = { sendMessage: (m) => {
  window.__sent.push(m.cmd);
  if (m.cmd === "button") return Promise.resolve(window.__noHost
    ? { ok: false, error: "Friday's helper isn't set up on this PC" } : { ok: true, started: true });
  window.__polls += 1;
  return Promise.resolve(window.__polls < 2 ? { running: true, line: "Sending Attendance…" }
                                            : { running: false, ok: true, line: "Shared with Friday ✓ 5 pages." });
} };
Object.defineProperty(window, "chrome", { value: { runtime: rt }, configurable: true, writable: true });
"""


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        yield b
        b.close()


def amizone_page(browser, name: str):
    ctx = browser.new_context()
    ctx.route("**/*", lambda r: r.abort() if "s.amizone.net" not in r.request.url else r.continue_())
    pg = ctx.new_page()
    body = (DATA / f"{name}.html").read_text(encoding="utf-8")
    pg.route("https://s.amizone.net/**", lambda route: route.fulfill(status=200, body=body, content_type="text/html"))
    pg.add_init_script(STUB)
    pg.goto("https://s.amizone.net/Home")
    pg.evaluate(BUTTON)
    return pg


STATE = "document.getElementById('friday-amizone-button').dataset.state"


def test_button_shows_on_a_logged_in_page_and_a_page_script_cannot_press_it(browser):
    pg = amizone_page(browser, "home")
    assert pg.evaluate("!document.getElementById('friday-amizone-button').hasAttribute('data-hidden')")
    assert pg.evaluate("document.getElementById('friday-amizone-button').shadowRoot === null")     # closed
    pg.evaluate("""() => { const h = document.getElementById('friday-amizone-button');
        h.click(); h.dispatchEvent(new MouseEvent('click', { bubbles: true, composed: true })); }""")
    time.sleep(0.3)
    assert pg.evaluate("window.__sent") == [] and pg.evaluate(STATE) == "idle"
    box = pg.locator("#friday-amizone-button").bounding_box()
    pg.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)      # a real click
    pg.wait_for_function(STATE + " === 'done'", timeout=5000)
    sent = pg.evaluate("window.__sent")
    assert sent[0] == "button" and set(sent[1:]) == {"shareProgress"} and len(sent) >= 3
    pg.context.close()


def test_button_says_plainly_when_friday_cannot_be_reached(browser):
    pg = amizone_page(browser, "home")
    pg.evaluate("window.__noHost = true")
    box = pg.locator("#friday-amizone-button").bounding_box()
    pg.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    pg.wait_for_function(STATE + " === 'error'", timeout=5000)
    assert pg.evaluate("window.__sent") == ["button"]
    pg.context.close()


@pytest.mark.parametrize("name", ["login", "login_captcha", "cloudflare"])
def test_button_hides_on_the_login_page_and_human_checks(browser, name):
    pg = amizone_page(browser, name)
    assert pg.evaluate("document.getElementById('friday-amizone-button').hasAttribute('data-hidden')")
    pg.context.close()


# ---- the host's wake message -------------------------------------------------------------------------------------
def test_wake_message_carries_nothing_but_its_kind():
    assert schema.validate({"v": 1, "kind": "wake"}) == {"v": 1, "kind": "wake"}
    assert schema.validate({"v": 1, "kind": "wake", "rid": "r7"})["rid"] == "r7"
    for extra in ({"tab": "settings"}, {"path": "/x"}, {"cmd": "fill_login"}, {"url": "https://s.amizone.net/"}):
        with pytest.raises(schema.Invalid):
            schema.validate({"v": 1, "kind": "wake", **extra})
    assert schema.validate({"v": 1, "kind": "event", "event": "shared", "detail": "5 pages"})["event"] == "shared"


def test_wake_shows_a_running_friday_on_its_amizone_tab(tmp_path, monkeypatch):
    told = []
    monkeypatch.setattr(inbox, "running", lambda: True)
    monkeypatch.setattr(instance, "signal_open", lambda run_dir, tab="": told.append(tab) or True)
    out = wake.wake(tmp_path, start=lambda: pytest.fail("must not start a second Friday"))
    assert out == {"ok": True, "friday_running": True, "started": False, "shown": True} and told == ["amizone"]


def test_wake_starts_friday_once_and_leaves_the_tab_for_it(tmp_path, monkeypatch):
    starts = []
    monkeypatch.setattr(inbox, "running", lambda: False)
    out = wake.wake(tmp_path, start=lambda: starts.append(1) or True)
    assert out["ok"] and out["started"] and starts == [1]
    assert instance.read_request(tmp_path, max_age=120) == "amizone"           # what the daemon reads at start
    again = wake.wake(tmp_path, start=lambda: starts.append(2) or True)        # a second click while starting
    assert again["starting"] and starts == [1]
    (tmp_path / wake.GUARD_FILE).write_text(json.dumps({"t": time.time() - 60}), encoding="utf-8")
    assert wake.wake(tmp_path, start=lambda: starts.append(3) or True)["started"] and starts == [1, 3]
    assert not wake.wake(tmp_path / "x", start=lambda: False)["ok"]


def test_friday_is_started_detached_from_chrome(monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "C:\\evil")
    calls = []

    def popen(cmd, **kw):
        calls.append((cmd, kw))
        if kw["creationflags"] & wake.CREATE_BREAKAWAY_FROM_JOB:
            raise PermissionError("the job doesn't allow breakaway")
    assert wake.start_friday(popen) is True
    (cmd1, kw1), (cmd2, kw2) = calls
    assert cmd1 == cmd2 and cmd1[-2:] == ["-m", "friday"] and cmd1[0].lower().endswith("pythonw.exe")
    assert kw1["creationflags"] & wake.CREATE_BREAKAWAY_FROM_JOB and not kw2["creationflags"] & wake.CREATE_BREAKAWAY_FROM_JOB
    for kw in (kw1, kw2):
        assert kw["creationflags"] & wake.DETACHED_PROCESS and kw["close_fds"] and kw["cwd"] == str(ROOT)
        assert kw["stdin"] == kw["stdout"] == kw["stderr"] == subprocess.DEVNULL       # never Chrome's pipes
        assert not any(k.upper().startswith("PYTHON") for k in kw["env"])

    def broken(cmd, **kw):
        raise OSError("no")
    assert wake.start_friday(broken) is False


def test_host_answers_wake_over_the_pipe(tmp_path, monkeypatch):
    starts = []
    monkeypatch.setattr(inbox, "running", lambda: False)
    monkeypatch.setattr(wake, "start_friday", lambda: starts.append(1) or True)
    body = json.dumps({"v": 1, "kind": "wake", "rid": "r1"}).encode()
    out = io.BytesIO()
    code = native_host.main([f"chrome-extension://{EXT_ID}/"], stdin=io.BytesIO(len(body).to_bytes(4, "little") + body),
                            stdout=out, runtime=tmp_path, allowed=[EXT_ID])
    raw = out.getvalue()
    n = int.from_bytes(raw[:4], "little")
    reply = json.loads(raw[4:4 + n])
    assert code == 0 and len(raw) == 4 + n                                        # exactly one reply
    assert reply["ok"] and reply["started"] and reply["rid"] == "r1" and starts == [1]
    assert "wake: Friday started" in (inbox.folder(tmp_path) / "host.log").read_text(encoding="utf-8")


def test_daemon_opens_the_tab_the_button_asked_for(tmp_path):
    src = (ROOT / "friday" / "daemon.py").read_text(encoding="utf-8")
    assert "asked_tab = instance.read_request(core.paths.run_dir, max_age=120)" in src
    (tmp_path / instance.REQUEST_FILE).write_text(json.dumps({"tab": "amizone", "t": time.time() - 200}), encoding="utf-8")
    assert instance.read_request(tmp_path, max_age=120) == ""                    # a stale request is ignored


def test_a_shared_event_tells_the_user(core):
    from friday.amizone.sync import get
    bridge.get(core).on_event("shared", "5 pages, 5 saved")
    n = [x for x in core.state.get("notifications") or [] if x["title"] == "Amizone shared"]
    assert len(n) == 1 and "5 pages" in n[0]["text"]
    assert get(core).store.meta("ext_last_sync")
