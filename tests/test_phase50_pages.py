"""Phase 50: the extension's page actions (actions.js) on made-up sample pages in a real headless Chrome, served as if
from s.amizone.net. Login fill never touches the CAPTCHA or the Log in button, a Cloudflare check is reported (never
worked around), feedback is filled and never submitted, an assignment brief is read without its upload form, and
amizoneUrl() refuses anything that would leave Amizone."""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "extension" / "amizone"
DATA = Path(__file__).parent / "data" / "amizone"


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        yield b
        b.close()


def page_for(browser, name: str):
    ctx = browser.new_context()
    ctx.route("**/*", lambda r: r.abort() if "s.amizone.net" not in r.request.url else r.continue_())
    pg = ctx.new_page()
    body = (DATA / f"{name}.html").read_text(encoding="utf-8")
    pg.route("https://s.amizone.net/**", lambda route: route.fulfill(status=200, body=body, content_type="text/html"))
    pg.goto("https://s.amizone.net/x")
    pg.evaluate((EXT / "actions.js").read_text(encoding="utf-8"))
    return pg


def test_login_fill_never_touches_the_captcha_or_presses_login(browser):
    pg = page_for(browser, "login_captcha")
    r = pg.evaluate("window.__friday.fillLogin('A123456789', 'hunter2-secret')")
    assert r == {"ok": True, "captcha": True}
    assert pg.input_value("#_UserName") == "A123456789" and pg.input_value("#_Password") == "hunter2-secret"
    assert pg.input_value("#CaptchaCode") == "" and pg.evaluate("window.__submits") == 0
    assert pg.evaluate("window.__clicked === undefined")
    assert pg.evaluate("document.activeElement.id") == "CaptchaCode"          # the user types it next


def test_cloudflare_check_is_handed_to_the_user(browser):
    pg = page_for(browser, "cloudflare")
    assert pg.evaluate("window.__friday.state().challenge") is True
    r = pg.evaluate("window.__friday.fillLogin('u', 'p')")
    assert r["ok"] is False and r["handoff"] == "challenge"
    assert pg.evaluate("window.__friday.fillFeedback([{faculty: 'x', rating: 5}])")["handoff"] == "challenge"


def test_feedback_is_filled_and_never_submitted(browser):
    pg = page_for(browser, "feedback")
    r = pg.evaluate("""window.__friday.fillFeedback([
        {faculty: 'Dr. Asha Verma', rating: 5, comment: 'Clear lectures'},
        {faculty: 'Prof. Rohan Gupta', rating: 4, comment: ''},
        {faculty: 'Nobody Here', rating: 3, comment: 'x'}])""")
    assert r["ok"] and r["stopped_before_submit"]
    got = {x["faculty"]: x for x in r["results"]}
    assert got["Dr. Asha Verma"] == {"faculty": "Dr. Asha Verma", "found": True, "questions": 2, "comment": True}
    assert got["Prof. Rohan Gupta"]["found"] and not got["Nobody Here"]["found"]
    assert pg.evaluate("document.querySelector('input[name=fb1_q1]:checked').value") == "5"
    assert pg.evaluate("document.querySelector('input[name=fb1_q2]:checked').value") == "5"
    assert pg.evaluate("document.querySelector('select[name=fb2_q1]').value") == "4"
    assert pg.input_value("textarea[name=fb1_comment]") == "Clear lectures"
    assert pg.evaluate("window.__submits") == 0                                # Submit is the user's


def test_brief_reads_the_text_not_the_upload_form(browser):
    pg = page_for(browser, "assignment_detail")
    r = pg.evaluate("window.__friday.brief()")
    assert "Round Robin" in r["text"] and "Upload" not in r["text"]


def test_amizone_url_never_leaves_amizone(browser):
    pg = browser.new_page()
    src = (EXT / "common.js").read_text(encoding="utf-8")
    pg.add_script_tag(content=src + "\nwindow.__amz = amizoneUrl;", type="module")
    pg.wait_for_function("() => typeof window.__amz === 'function'")
    assert pg.evaluate("window.__amz('/Home')") == "https://s.amizone.net/Home"
    for bad in ("//evil.example/x", "https://evil.example/", "/x\\\\evil", "javascript:alert(1)"):
        js = f"(() => {{ try {{ window.__amz({bad!r}); return 'allowed'; }} catch (e) {{ return 'refused'; }} }})()"
        assert pg.evaluate(js) == "refused", bad
    pg.close()
