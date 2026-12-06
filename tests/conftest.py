"""Test fixtures: a throwaway home folder and Friday root, so tests never touch the real ones."""
from __future__ import annotations

import os
import shutil
import threading
import time

# Single-instance mutexes and the open event get a per-run suffix, so tests never meet (or signal) the real Friday
# that may be running on this laptop. Set before anything imports friday.instance; subprocesses inherit it.
os.environ.setdefault("FRIDAY_INSTANCE_TAG", f"-test{os.getpid()}")
os.environ["FRIDAY_OLLAMA_EXE"] = ""        # Phase 37: tests never start the real `ollama serve`

import keyring
import keyring.backend
import keyring.errors
import pytest

from friday.paths import ROOT, Paths


class _MemoryKeyring(keyring.backend.KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.store.get((service, username))

    def set_password(self, service, username, password):
        self.store[(service, username)] = password

    def delete_password(self, service, username):
        if self.store.pop((service, username), None) is None:
            raise keyring.errors.PasswordDeleteError(username)


@pytest.fixture(autouse=True)
def plugged_in(monkeypatch):
    """Round 10: tests behave as if the laptop is plugged in (auto = Balanced), whatever the real power state is.
    Tests about battery behaviour set profiles.on_battery themselves."""
    from friday import profiles
    monkeypatch.setattr(profiles, "on_battery", lambda: False)


@pytest.fixture(autouse=True)
def fake_keyring():
    """Tests never touch the real Windows Credential Manager."""
    previous = keyring.get_keyring()
    kr = _MemoryKeyring()
    keyring.set_keyring(kr)
    yield kr
    keyring.set_keyring(previous)


@pytest.fixture
def sandbox(tmp_path_factory) -> Paths:
    # mktemp("sbx") keeps test names (which may contain words like "token") out of the path,
    # since the policy denies path components that look like secrets.
    base = tmp_path_factory.mktemp("sbx")
    home = base / "home"
    folders = {
        "Home": home,
        "Documents": home / "Documents",
        "Downloads": home / "Downloads",
        "Desktop": home / "Desktop",
        "LocalAppData": home / "AppData" / "Local",
    }
    for p in folders.values():
        p.mkdir(parents=True, exist_ok=True)
    root = base / "FridayRoot"
    (root / "config").mkdir(parents=True)
    (root / "friday").mkdir()
    (root / "friday" / "gate.py").write_text("# source stand-in\n", encoding="utf-8")
    for name in ("policy.yaml", "friday.yaml"):
        shutil.copy(ROOT / "config" / name, root / "config" / name)
    # The browser tests serve local pages from 127.0.0.1; trust it so they don't stop for a new-site approval.
    # (tests/test_trust.py checks the approval itself with other domains.)
    (root / "trusted_domains.yaml").write_text("domains:\n  127.0.0.1: tests\n  localhost: tests\n", encoding="utf-8")
    paths = Paths(root=root, folders=folders)
    paths.ensure()
    return paths


@pytest.fixture
def core(sandbox):
    """A throwaway Friday. Teardown closes every browser and local server it started: leaving Chrome and the
    Playwright driver running for the rest of the suite starved RAM on low-memory laptops, and a later test's
    5-second HTTP request then timed out (the intermittent test_ui failure, round 7)."""
    from friday.core import Friday
    c = Friday(sandbox, start_worker=False)
    yield c
    for name, svc in list(c.services.items()):
        try:
            if hasattr(svc, "shutdown") and name.startswith(("browser", "http")):
                svc.shutdown()
            elif hasattr(svc, "close") and name.startswith(("browser",)):
                svc.close()
        except Exception:  # noqa: BLE001 — teardown must not fail a test
            pass


def call(core, tool_name, origin="brain:claude", **args):
    return core.gate.call(tool_name, args, origin=origin)


def text(result: dict) -> str:
    return " ".join(c.get("text", "") for c in result["content"] if c.get("type") == "text")


def call_async(core, tool_name, origin="brain:claude", **args):
    out: dict = {}
    t = threading.Thread(target=lambda: out.setdefault("r", call(core, tool_name, origin, **args)), daemon=True)
    t.start()
    return t, out


def wait_pending(core, timeout: float = 3.0) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        pending = core.broker.list()
        if pending:
            return pending[0]
        time.sleep(0.02)
    raise AssertionError("no confirmation request appeared")


def open_panel(pg, core, inject: str = "", first_run: bool = False) -> None:
    """Open the panel page in a test browser exactly as Friday serves it.

    On 2026-11-01 an ad filter on the dev laptop (AdBlock360) began rewriting Chrome's and Edge's pages on 127.0.0.1:
    ~200 KB of its own script after <head>, with Friday's CSP header removed. WebView2 (the real panel) isn't touched,
    and Python's client isn't either, so the page document is fetched with urllib and handed to the browser; its
    scripts, styles and API calls still go to Friday's server as usual. `inject` adds a script after <head> to
    simulate such a program (tests/test_tamper.py). The first-run welcome is marked as seen unless `first_run`."""
    import urllib.request
    from friday import prefs, session
    if not first_run and not (core.state.get("prefs") or {}).get("ui.onboarded"):
        prefs.set_pref(core, "ui.onboarded", True)
    url = session.panel_url(core, "&mode=panel")       # Phase 38: a one-time ticket, never the token

    def handle(route):
        with urllib.request.urlopen(route.request.url, timeout=10) as r:
            body, headers = r.read(), {k: v for k, v in r.headers.items() if k.lower() != "content-length"}
        if inject:
            body = body.replace(b"<head>", b"<head>" + inject.encode(), 1)
        route.fulfill(status=200, headers=headers, body=body)

    pg.route(lambda u: u.split("?")[0].endswith("/ui"), handle)
    pg.goto(url)
