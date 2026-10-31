"""Phase 16: Brave support (own profile, default setting, "in Brave", missing Brave, same rules as Chrome)."""
from __future__ import annotations

import os

import pytest
from conftest import call, call_async, text, wait_pending

from friday import browser as browser_mod
from friday import prefs
from friday.browser import BrowserMissing, find_brave
from friday.core import Task
from friday.tools import browser as browser_tools

try:
    BRAVE = find_brave()
except BrowserMissing:
    BRAVE = ""


@pytest.fixture
def no_brave(monkeypatch):
    def missing(core=None):
        raise BrowserMissing("Brave isn't installed on this laptop (or not where I can find it).")
    monkeypatch.setattr(browser_mod, "find_brave", missing)


def test_separate_profiles_inside_friday_runtime(core):
    b = browser_mod.Browser(core, "brave")
    assert b.profile == core.paths.runtime / "brave-profile"
    assert browser_mod.Browser(core, "chrome").profile == core.paths.runtime / "chrome-profile"
    assert core.policy.denied_reason(str(b.profile).lower())          # a deny zone for every tool


def test_launch_options_per_kind(core, monkeypatch):
    monkeypatch.setattr(browser_mod, "find_brave", lambda core=None: r"C:\Brave\brave.exe")
    assert browser_mod.Browser(core, "brave").launch_options()["executable_path"] == r"C:\Brave\brave.exe"
    opts = browser_mod.Browser(core, "chrome").launch_options()
    assert opts["channel"] == "chrome" and "executable_path" not in opts


@pytest.mark.parametrize("said,kind", [("open example.org in Brave", "brave"), ("check my mail using chrome", "chrome"),
                                       ("brave mein amizone kholo", "brave"), ("open example.org", None)])
def test_in_brave_sets_the_browser_for_that_task(core, said, kind):
    assert core.submit(said, "desktop").flags.get("browser") == kind


def test_default_setting_and_task_override(core, monkeypatch):
    monkeypatch.setattr(browser_mod, "find_brave", lambda core=None: r"C:\Brave\brave.exe")
    assert browser_tools.wanted_kind(core) == "chrome"
    prefs.set_pref(core, "browser.default", "brave")
    assert browser_tools.wanted_kind(core) == "brave"
    core.current = Task(text="x", flags={"browser": "chrome"})
    assert browser_tools.wanted_kind(core) == "chrome"


def test_switching_closes_the_other_browser(core, monkeypatch):
    monkeypatch.setattr(browser_mod, "find_brave", lambda core=None: r"C:\Brave\brave.exe")
    closed = []
    b = browser_tools.browser(core)
    monkeypatch.setattr(b, "close", lambda: closed.append(b.kind))
    core.current = Task(text="x", flags={"browser": "brave"})
    assert browser_tools.browser(core) is b and b.kind == "brave" and closed == ["chrome"]


def test_missing_brave_is_a_clear_error_not_a_silent_fallback(core, no_brave):
    core.current = Task(text="open it in brave", flags={"browser": "brave"})
    r = call(core, "browser_read")
    assert not r["ok"] and "Brave isn't installed" in text(r) and "browser" not in core.services


def test_kill_only_targets_friday_profile(core, monkeypatch):
    killed = []

    class P:
        def __init__(self, name, cmd):
            self.info = {"name": name, "cmdline": cmd}

        def kill(self):
            killed.append(self.info["cmdline"][-1])
    prof = str(core.paths.brave_profile)
    procs = [P("brave.exe", ["brave.exe", f"--user-data-dir={prof}"]),
             P("brave.exe", ["brave.exe", "--user-data-dir=C:\\Users\\me\\AppData\\Local\\BraveSoftware\\User Data"]),
             P("chrome.exe", ["chrome.exe", f"--user-data-dir={prof}"])]
    monkeypatch.setattr(browser_mod.psutil, "process_iter", lambda attrs: procs)
    browser_mod.Browser(core, "brave")._kill_chrome()
    assert killed == [f"--user-data-dir={prof}"]


def test_trusted_domains_apply_to_brave(core, monkeypatch):
    monkeypatch.setattr(browser_mod, "find_brave", lambda core=None: r"C:\Brave\brave.exe")
    core.current = Task(text="x", flags={"browser": "brave"})
    t, out = call_async(core, "browser_open", url="https://brand-new.example/")
    p = wait_pending(core)
    core.broker.resolve(p["id"], "reject")
    t.join(5)
    assert not out["r"]["ok"]


@pytest.mark.skipif(not BRAVE, reason="Brave not installed")
def test_real_brave_headless_reads_a_local_page_and_kill_switch_closes_it(core, monkeypatch, tmp_path):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            body = b"<html><head><title>Brave test</title></head><body>Hello from Brave</body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setenv("FRIDAY_HEADLESS", "1")
    try:
        core.current = Task(text="read it in brave", flags={"browser": "brave"})
        assert call(core, "browser_open", url=f"http://127.0.0.1:{httpd.server_address[1]}/")["ok"]
        out = text(call(core, "browser_read"))
        assert "Hello from Brave" in out and "Brave test" in out
        b = core.services["browser"]
        assert b.kind == "brave" and b.active and b.profile == core.paths.brave_profile
        core.kill()
        assert not b.active
        assert os.path.isdir(core.paths.brave_profile)
    finally:
        httpd.shutdown()
