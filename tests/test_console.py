"""Console mode (start.bat): URL format, the env switch, and the log tee."""
import io

from friday import console


def test_enabled_only_with_env(monkeypatch):
    monkeypatch.delenv("FRIDAY_CONSOLE", raising=False)
    assert not console.enabled()
    monkeypatch.setenv("FRIDAY_CONSOLE", "1")
    assert console.enabled()


def test_panel_url_is_loopback_with_token():
    assert console.panel_url(51234, "abc") == "http://127.0.0.1:51234/ui?t=abc"


def test_announce_opens_browser(monkeypatch):
    opened = []
    monkeypatch.setattr(console.webbrowser, "open", opened.append)
    url = console.announce(4000, "tok")
    assert opened == [url] == ["http://127.0.0.1:4000/ui?t=tok"]


class _Core:
    port, ui_token = 4000, "tok"


def _panel():
    now = {"t": 100.0}
    opened = []
    p = console.BrowserPanel(_Core(), opener=opened.append, clock=lambda: now["t"])
    return p, opened, now


def test_orb_click_reuses_the_open_tab():
    """2026-11-06: an orb click while a tab is live goes to that tab (switch + bring forward), never a new tab."""
    p, opened, now = _panel()
    p.core.ui_seen = now["t"]                 # a tab is already open
    assert p.open(user=True) == "focused"
    assert opened == [] and p.core.ui_request["focus"]
    now["t"] += console.LIVE_S + 1            # no tab polling any more: the click opens one
    assert p.open(user=True) == "spawned"
    assert opened == ["http://127.0.0.1:4000/ui?t=tok"]


def test_automatic_open_skips_when_a_tab_is_live():
    p, opened, now = _panel()
    assert p.open() == "spawned"              # no tab yet: opens one
    assert p.open() == "focused"              # same burst: no second tab
    now["t"] += console.LIVE_S + 1            # tab closed (no polls)
    assert p.open() == "spawned"
    assert len(opened) == 2


def test_tee_writes_everywhere_and_survives_closed_stream():
    a, b = io.StringIO(), io.StringIO()
    b.close()
    t = console.Tee(a, None, b)
    t.write("hello\n")
    t.flush()
    assert a.getvalue() == "hello\n"
