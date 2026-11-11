"""Console mode (start.bat): URL format, the env switch, and the log tee."""
import io

from friday import console


def test_enabled_only_with_env(monkeypatch):
    monkeypatch.delenv("FRIDAY_CONSOLE", raising=False)
    assert not console.enabled()
    monkeypatch.setenv("FRIDAY_CONSOLE", "1")
    assert console.enabled()


class _Core:
    port, ui_token = 4000, "tok"


def _is_ticket_url(url: str) -> bool:
    return url.startswith("http://127.0.0.1:4000/ui?k=") and "tok" not in url and len(url.split("k=")[1]) >= 24


def test_panel_url_is_loopback_with_a_one_time_ticket():
    a, b = console.panel_url(_Core()), console.panel_url(_Core())
    assert _is_ticket_url(a) and _is_ticket_url(b) and a != b


def test_announce_opens_browser_and_prints_no_secret(monkeypatch, capsys):
    opened, term = [], io.StringIO()
    monkeypatch.setattr(console.sys, "__stderr__", term)
    shown = console.announce(_Core(), opener=opened.append)
    assert len(opened) == 1 and _is_ticket_url(opened[0])
    assert shown == "http://127.0.0.1:4000/ui" and shown in term.getvalue()
    assert "k=" not in term.getvalue() and "tok" not in term.getvalue().replace("token", "")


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
    assert len(opened) == 1 and _is_ticket_url(opened[0])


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
