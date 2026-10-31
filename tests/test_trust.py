"""Policy changes approved 2026-11-01: new-site approval with a remembered trusted list, and window titles hidden
from Gemini."""
from __future__ import annotations

import webbrowser
from datetime import date
from pathlib import Path

import pytest

from friday import desktop
from friday.core import Task
from friday.trust import trust
from tests.conftest import call, call_async, text, wait_pending


@pytest.fixture
def opened(monkeypatch):
    seen = []
    monkeypatch.setattr(webbrowser, "open", lambda url: seen.append(url))
    return seen


def trusted_file(core) -> str:
    return (core.paths.root / "trusted_domains.yaml").read_text(encoding="utf-8")


def decide(core, decision, tool="open_url", **args):
    t, out = call_async(core, tool, **args)
    p = wait_pending(core)
    core.broker.resolve(p["id"], decision)
    t.join(5)
    return p, out["r"]


# ---- new-site approval ----------------------------------------------------------------------------
def test_new_site_asks_once_then_is_remembered(core, opened):
    p, r = decide(core, "approve", url="https://example.org/page?x=1")
    assert p["payload"]["Site"] == "example.org" and "trusted_domains.yaml" in p["payload"]["Note"]
    assert r["ok"] and opened == ["https://example.org/page?x=1"]
    assert f"example.org: approved {date.today().isoformat()}" in trusted_file(core)
    # Second time, a subdomain and www. need no approval.
    for url in ("https://example.org/other", "https://docs.example.org/", "https://www.example.org/"):
        assert call(core, "open_url", url=url)["ok"]
    assert not core.broker.list() and len(opened) == 4


def test_rejected_site_is_not_opened_or_remembered(core, opened):
    _, r = decide(core, "reject", url="https://evil.example/?d=secret")
    assert not r["ok"] and opened == [] and "evil.example" not in trusted_file(core)


def test_browser_open_asks_for_a_new_site_before_chrome_starts(core):
    _, r = decide(core, "reject", tool="browser_open", url="https://unknown-site.example/")
    assert not r["ok"] and "browser" not in core.services       # Chrome was never started


def test_lookalike_domains_are_not_covered(core, opened):
    decide(core, "approve", url="https://example.org/")
    t, out = call_async(core, "open_url", url="https://example.org.evil.example/")
    p = wait_pending(core)                                       # not a subdomain of example.org
    core.broker.resolve(p["id"], "reject")
    t.join(5)
    t, out = call_async(core, "open_url", url="https://notexample.org/")
    p = wait_pending(core)
    core.broker.resolve(p["id"], "reject")
    t.join(5)


def test_search_result_sites_open_without_asking_but_are_not_saved(core, opened):
    t = trust(core)
    assert t.is_search_page("https://www.google.com/search?q=gnn") and not t.is_search_page("https://example.org/")
    t.note_search_links(["https://www.google.com/url?q=https://papers.example.net/gnn&sa=U",
                         "https://blog.example.com/post"])
    for url in ("https://papers.example.net/gnn", "https://blog.example.com/other"):
        assert call(core, "open_url", url=url)["ok"]
    assert not core.broker.list()
    assert "papers.example.net" not in trusted_file(core) and "blog.example.com" not in trusted_file(core)


def test_research_results_count_as_search_results(core, opened, monkeypatch):
    from friday import research
    fix = Path(__file__).parent / "fixtures"
    monkeypatch.setattr(research, "fetch", lambda url, **kw: (
        (fix / "s2_attention.json").read_bytes() if "semanticscholar" in url else (fix / "arxiv_attention.xml").read_bytes(),
        "x"))
    call(core, "research_search", query="attention")
    assert call(core, "open_url", url="https://www.semanticscholar.org/paper/204e3073870fae3d05bcbc2f6a8e263d9b72e776")["ok"]
    assert call(core, "open_url", url="https://example.org/papers/efficient-transformers.pdf")["ok"]
    assert not core.broker.list()


def test_typed_by_the_user_needs_no_approval_and_is_remembered(core, opened):
    reply = core.handle(Task(text="open example.co.in"))
    assert "Opened" in reply and opened == ["https://example.co.in"] and not core.broker.list()
    assert "example.co.in" in trusted_file(core)


def test_routines_and_schedules_still_ask(core, opened):
    t, out = call_async(core, "open_url", origin="schedule", url="https://new.example/")
    p = wait_pending(core)
    core.broker.resolve(p["id"], "reject")
    t.join(5)
    assert opened == []


def test_hand_edits_are_respected_and_a_broken_file_trusts_nothing(core, opened):
    f = core.paths.root / "trusted_domains.yaml"
    f.write_text("domains:\n  - mysite.example\n", encoding="utf-8")       # plain list, edited by hand
    assert call(core, "open_url", url="https://mysite.example/")["ok"]
    f.write_text("domains: [unclosed\n", encoding="utf-8")
    t, out = call_async(core, "open_url", url="https://mysite.example/")
    p = wait_pending(core)
    core.broker.resolve(p["id"], "reject")
    t.join(5)


def test_new_file_gets_the_defaults(core):
    (core.paths.root / "trusted_domains.yaml").unlink()
    doms = trust(core).load()
    assert "arxiv.org" in doms and "google.com" in doms


def test_policy_switch_off_means_no_question(core, opened, sandbox):
    pol = sandbox.policy_file
    pol.write_text(pol.read_text(encoding="utf-8").replace("approve_new_domains: true", "approve_new_domains: false"),
                   encoding="utf-8")
    core.policy.reload()
    assert call(core, "open_url", url="https://anything.example/")["ok"] and not core.broker.list()


# ---- window titles under Gemini --------------------------------------------------------------------
@pytest.fixture
def wins(monkeypatch):
    class FB:
        def __init__(self):
            self.wins = [desktop.Win(1, "Salary negotiation.docx - Word", "winword.exe", 9001),
                         desktop.Win(2, "Chat with Priya - WhatsApp", "whatsapp.exe", 9002),
                         desktop.Win(3, "Bank statement - Google Chrome", "chrome.exe", 9003),
                         desktop.Win(4, "Other doc - Word", "winword.exe", 9004),
                         desktop.Win(5, "passwords.txt - Notepad", "notepad.exe", 9005)]
            self.els = {2: [desktop.El(1, "Button", "Attach")]}

        def windows(self):
            return list(self.wins)

        def element(self, w, ref):
            return self.els[w.hwnd][0]

        def click(self, w, el):
            pass
    monkeypatch.setattr(desktop, "backend", FB())


def test_gemini_sees_app_names_not_titles(core, wins):
    out = text(call(core, "desktop_list_windows", origin="brain:gemini"))
    for secret in ("Salary", "Priya", "Bank statement", "passwords.txt"):
        assert secret not in out
    assert "1: Word (winword.exe)" in out and "2: WhatsApp" in out and "3: Chrome" in out
    for origin in ("brain:claude", "phone", "user"):
        assert "Chat with Priya" in text(call(core, "desktop_list_windows", origin=origin))


def test_gemini_results_and_errors_carry_no_titles(core, wins):
    r = call(core, "desktop_click", origin="brain:gemini", window="2", ref=1)
    assert r["ok"] and "WhatsApp" in text(r) and "Priya" not in text(r)
    r = call(core, "desktop_click", origin="brain:gemini", window="word", ref=1)   # two Word windows
    assert not r["ok"] and "Salary" not in text(r) and "desktop_list_windows" in text(r)
    r = call(core, "desktop_click", origin="brain:gemini", window="5", ref=1)      # protected by title
    assert not r["ok"] and "passwords.txt" not in text(r) and "Notepad" in text(r)
    r = call(core, "desktop_click", origin="brain:claude", window="word", ref=1)
    assert "Salary negotiation" in text(r)                                          # Claude still sees titles
