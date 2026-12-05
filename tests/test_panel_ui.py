"""Phase 19 panel in a real (headless) Chrome against Friday's real local server: renders, no script errors,
tabs, command palette, chat, approvals, streaming text, live timeline, mode switch, contacts, mini mode."""
from __future__ import annotations

import os
import threading
import time

import pytest

from friday import server
from friday.core import Task
from tests.conftest import call_async, open_panel


@pytest.fixture
def page(core):
    from playwright.sync_api import sync_playwright
    httpd = server.start(core)
    pw = sync_playwright().start()
    browser = pw.chromium.launch(channel="chrome", headless=True)
    pg = browser.new_page(viewport={"width": 900, "height": 700})
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: m.type == "error" and errors.append(m.text))
    open_panel(pg, core)
    pg.wait_for_selector("#tabs button")
    pg.errors = errors
    yield pg
    browser.close()
    pw.stop()
    httpd.shutdown()


def test_renders_all_tabs_without_errors(page):
    # Phase 47: five screens in the sidebar; everything else is a searchable section inside Settings.
    labels = page.locator("#tabs button .lbl").all_inner_texts()
    assert labels == ["Home", "Chat", "Inbox", "Amizone", "Settings"]
    for i in range(len(labels)):
        page.locator("#tabs button").nth(i).click()
        page.wait_for_timeout(120)
    sections = page.locator("#settings-sections button")
    assert sections.count() >= 15
    for i in range(sections.count()):
        page.locator("#settings-sections button").nth(i).click()
        page.wait_for_timeout(80)
    assert not page.errors, page.errors


def test_keyboard_tabs_and_command_palette(page):
    page.keyboard.press("Alt+4")
    assert page.locator("#v-amizone").is_visible()
    page.keyboard.press("Control+k")
    assert page.locator("#palette").is_visible()
    page.keyboard.type("memory")
    page.keyboard.press("Enter")
    assert page.locator("#v-memory").is_visible() and page.locator("#palette").is_hidden()


def test_chat_message_shows_and_text_is_never_html(page, core):
    core.say("<img src=x onerror=alert(1)> hello https://example.org")
    page.wait_for_selector(".msg.friday")
    msg = page.locator(".msg.friday").last
    assert "<img" in msg.inner_text() and page.locator(".msg img").count() == 0
    assert msg.locator("a").inner_text() == "https://example.org"


def test_streaming_text_and_live_timeline(page, core):
    core.current = Task(text="find papers")
    core.add_step("research_search", "auto", "3 papers found")
    core.emit("partial", task=core.current.id, text="Here are three pap")
    page.wait_for_selector(".msg.streaming")
    assert page.locator(".msg.streaming").inner_text().startswith("Here are three pap")
    assert "research_search" in page.locator("#steps").inner_text()
    core.current = None
    page.wait_for_selector(".msg.streaming", state="detached")


def test_approval_card_approve_from_panel(page, core):
    target = core.paths.fridaydata / "from-panel.txt"
    t, out = call_async(core, "write_file", path=str(target), content="hi")
    page.wait_for_selector(".approval")
    assert page.locator("#v-inbox").is_visible()                 # jumps to the Inbox when one arrives
    assert "from-panel.txt" in page.locator(".approval").inner_text()
    page.locator(".approval button", has_text="Approve").click()
    t.join(5)
    assert out["r"]["ok"] and target.exists()


def test_mode_switch_and_budget_slider(page, core):
    page.evaluate("show('mode')")                                 # Settings > Models & usage
    page.wait_for_selector("#modes button")
    page.locator("#modes button", has_text="Offline").click()
    end = time.time() + 5                     # poll: a fixed 400 ms wait failed when the PC was busy
    while core.mode != "offline" and time.time() < end:
        page.wait_for_timeout(100)
    assert core.mode == "offline"
    page.locator("#budget").fill("6")
    page.locator("#budget").dispatch_event("change")
    page.wait_for_timeout(300)
    assert core.settings.get("local.ram_budget_gb") == 6.0


def test_contacts_editor_saves(page, core):
    page.evaluate("show('messages')")                             # Settings > Contacts
    page.locator("#contact-add").click()
    page.locator("#contacts .grid-form input").nth(0).fill("Ansh Mehta")
    page.locator("#contacts .grid-form input").nth(4).fill("ansh@example.com")
    page.locator("#contacts-save").click()
    page.wait_for_timeout(400)
    from friday.contacts import contacts
    assert contacts(core).all()[0]["email"] == "ansh@example.com"


def test_mini_mode_and_theme(page, core):
    page.locator("#mini-btn").click()
    page.wait_for_timeout(300)
    assert "mini" in page.locator("body").get_attribute("class") and page.locator("#tabs").is_hidden()
    from friday import prefs
    prefs.set_pref(core, "ui.theme", "crimson")
    for _ in range(30):            # (wait_for_function is blocked by the panel's CSP: good)
        if page.locator("html").get_attribute("data-theme") == "crimson":
            break
        page.wait_for_timeout(100)
    assert page.locator("html").get_attribute("data-theme") == "crimson"
