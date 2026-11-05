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


def test_orb_click_always_opens_a_tab():
    p, opened, now = _panel()
    p.core.ui_seen = now["t"]                 # a tab is already open
    assert p.open(user=True)
    assert opened == ["http://127.0.0.1:4000/ui?t=tok"]


def test_automatic_open_skips_when_a_tab_is_live():
    p, opened, now = _panel()
    assert p.open()                           # no tab yet: opens one
    assert not p.open()                       # same burst: no second tab
    now["t"] += console.LIVE_S + 1            # tab closed (no polls)
    assert p.open()
    assert len(opened) == 2


def test_tee_writes_everywhere_and_survives_closed_stream():
    a, b = io.StringIO(), io.StringIO()
    b.close()
    t = console.Tee(a, None, b)
    t.write("hello\n")
    t.flush()
    assert a.getvalue() == "hello\n"
