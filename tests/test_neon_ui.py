"""Round 9b: the Neon Glass panel. State-reactive motion (thinking shimmer, live waveform while speaking/listening,
amber Approvals pulse), the streaming cursor and the step timeline, voice-note bubbles with a real waveform, message
actions, empty states, first-run onboarding, bundled fonts, and the Neon theme passing AA."""
from __future__ import annotations

import pytest

from friday import design, prefs, server, themes
from friday.core import Task
from friday.voicenotes import VoiceNotes
from friday.webapi import live
from tests.conftest import call_async, open_panel
from tests.test_voicenotes import Engine


class FakeSpeaker:
    level = 0.6


class FakeVoice:
    recording = False
    speaking = False
    level = 0.4
    speaker = FakeSpeaker()

    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)


@pytest.fixture
def page(core):
    from playwright.sync_api import sync_playwright
    httpd = server.start(core)
    pw = sync_playwright().start()
    browser = pw.chromium.launch(channel="chrome", headless=True)
    pg = browser.new_page(viewport={"width": 1100, "height": 760})
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.errors = errors
    yield pg
    browser.close()
    pw.stop()
    httpd.shutdown()


def wait_attr(pg, sel, attr, value, ms=4000):
    for _ in range(ms // 100):
        if pg.locator(sel).get_attribute(attr) == value:
            return True
        pg.wait_for_timeout(100)
    return pg.locator(sel).get_attribute(attr) == value


def test_neon_theme_is_aa_and_has_one_accent():
    # Phase 47 (DESIGN.md): every theme is neutral greys plus ONE accent; the old second and third accents and the
    # aurora background are gone (accent2/accent3 stay as names for older code, equal to the accent).
    assert design.problems(design.FULL["neon"]["tokens"]) == []
    p = themes.palette("neon")
    assert p["accent2"] == p["accent3"] == p["accent"] and p["mode"] == "dark"
    assert "background" not in design.DEFAULT_SETTINGS


def test_live_route_reports_levels_only(core):
    assert live.live(core, {}) == {"speaking": False, "recording": False, "level": 0.0}
    v = core.services["voice"] = FakeVoice()
    v.speaking = True
    assert live.live(core, {}) == {"speaking": True, "recording": False, "level": 0.6}
    v.speaking, v.recording = False, True
    assert live.live(core, {})["level"] == 0.4


def test_read_aloud_route(core):
    assert not live.say(core, {"text": "hi"})["ok"]                  # no voice service: a plain sentence, no crash
    v = core.services["voice"] = FakeVoice()
    assert not live.say(core, {"text": "  "})["ok"]
    assert live.say(core, {"text": "hello there"})["ok"] and v.said == ["hello there"]


def test_panel_uses_windows_system_fonts():
    # Phase 47: Segoe UI Variable (text) and Cascadia Code (numbers) ship with Windows 11, so nothing is bundled.
    from friday import ui_assets
    assert ui_assets.asset("fonts/onest.woff2") is None
    css = ui_assets.asset("style.css").decode("utf-8")
    assert '"Segoe UI Variable Text"' in css and "@font-face" not in css


def test_state_motion_and_approvals_pulse(page, core):
    open_panel(page, core)
    page.wait_for_selector("#tabs button")
    assert wait_attr(page, "body", "data-state", "idle")
    core.current = Task(text="find papers")
    assert wait_attr(page, "body", "data-state", "thinking")
    assert page.evaluate("getComputedStyle(document.querySelector('#top'), '::after').animationName") == "sweep"
    core.current = None
    v = core.services["voice"] = FakeVoice()
    v.speaking = True
    assert wait_attr(page, "body", "data-state", "speaking")
    assert page.locator("#wave").is_visible()
    page.wait_for_timeout(700)
    assert float(page.locator("#wave i").last.evaluate("e => e.style.getPropertyValue('--h')") or 0) > 0.5
    v.speaking = False
    t, _ = call_async(core, "schedule_add", name="drive_check", when="every day at 08:00", task="remind me")
    page.wait_for_selector("#tab-inbox.waiting")                    # Phase 47: approvals live in the Inbox
    assert wait_attr(page, "body", "data-state", "attention")
    page.evaluate("show('home')")
    page.wait_for_selector("#home-hero .kicker")
    assert "Needs your OK" in page.locator("#home-hero").inner_text()  # Home's one priority is the approval
    core.broker.resolve(core.broker.list()[0]["id"], "reject", None)
    t.join(5)
    assert not page.errors, page.errors


def test_streaming_cursor_and_steps_slide_in(page, core):
    open_panel(page, core)
    page.wait_for_selector("#tabs button")
    core.current = Task(text="email the cell")
    core.add_step("list_contacts", "auto", "1 found")
    core.emit("partial", task=core.current.id, text="I've drafted")
    page.wait_for_selector(".msg.streaming")
    assert page.evaluate("getComputedStyle(document.querySelector('.msg.streaming'), '::after').animationName") == "caret"
    page.wait_for_selector("#steps li", state="attached")          # Phase 47: steps are one collapsed line
    assert "1 tool" in page.locator("#tl-head").inner_text()
    page.locator("#tl-toggle").click()
    page.locator("#steps li").first.evaluate("e => e.dataset.mark = 'first'")
    core.add_step("gmail_draft", "auto", "ready")
    page.wait_for_selector("#steps li >> nth=1")
    assert page.locator("#steps li").first.get_attribute("data-mark") == "first"     # kept, not rebuilt
    assert page.locator("#steps li.live").count() == 1 and "gmail_draft" in page.locator("#steps li.live").inner_text()
    core.current = None


def test_voice_note_bubble_and_message_actions(page, core):
    vn = core.services["voicenotes"] = VoiceNotes(core, engine=Engine())
    rec = vn.make("hello from Friday")
    core.say("Voice note sent.", note={"id": rec["id"], "seconds": rec["seconds"], "voice": "Friday"})
    open_panel(page, core)
    page.wait_for_selector(".vn[data-wave='real']")                 # the bars are the note's real loudness
    assert page.locator(".vn .bars i").count() == 44
    page.locator(".msg.friday").last.hover()
    assert page.locator(".msg.friday .msg-acts button").count() >= 2
    assert not page.errors, page.errors


def test_empty_states_have_a_next_step(page, core):
    open_panel(page, core)
    page.wait_for_selector(".chat-empty")
    page.locator(".chat-empty .chips button").first.click()
    assert page.locator("#input").input_value()                      # the suggestion is in the composer
    page.locator("#tab-inbox").click()
    page.locator("#inbox-filters button", has_text="Needs you").click()
    assert page.locator("#inbox-list .empty button").inner_text() == "Back to chat"


def test_first_run_onboarding(page, core):
    open_panel(page, core, first_run=True)
    page.wait_for_selector("#onboard .onboard")
    for _ in range(3):
        page.locator("#onboard button.primary").click()
    page.wait_for_selector("#onboard h2:has-text('Try one')")
    page.locator("#onboard button.primary").click()
    assert page.locator("#onboard").is_hidden()
    for _ in range(30):
        if (core.state.get("prefs") or {}).get("ui.onboarded"):
            break
        page.wait_for_timeout(100)
    assert core.state.get("prefs")["ui.onboarded"] is True
    assert prefs.ALLOWED["ui.onboarded"]("yes") is True
