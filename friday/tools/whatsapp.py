"""WhatsApp Web, gently: one recipient per call, always shown to the user first, max N per day.

Runs inside Friday's own Chrome profile. If WhatsApp Web isn't linked yet, Friday hands off to the user
to scan the QR code once. There is deliberately no tool for reading chats.
(Automating WhatsApp Web is against WhatsApp's terms, so this stays minimal and slow.)
"""
from __future__ import annotations

import re
import time
from datetime import date
from typing import TYPE_CHECKING

from friday.policy import PolicyDenied
from friday.tools.base import S, Assessment, ToolError, tool
from friday.tools.browser import browser

if TYPE_CHECKING:
    from friday.browser import Browser
    from friday.core import Friday

WA_URL = "https://web.whatsapp.com/"
CHAT_LIST = '#pane-side, [aria-label="Chat list"]'
QR = 'canvas[aria-label*="QR" i], canvas[aria-label*="Scan" i], [data-ref] canvas'


def _sent_today(core: "Friday") -> int:
    rec = core.state.get("whatsapp_sent") or {}
    return int(rec.get("n", 0)) if rec.get("date") == date.today().isoformat() else 0


def _assess(args: dict, core: "Friday") -> Assessment:
    contact, text = args["contact"].strip(), args["text"]
    if not contact or re.search(r"[,;\n]|\band\b|\baur\b", contact, re.I):
        raise PolicyDenied("one recipient per message; no bulk or group-list sends")
    if not text.strip():
        raise ToolError("the message is empty")
    if len(text) > 2000:
        raise ToolError("message too long (max 2000 characters)")
    limit = int(core.policy.section("whatsapp", {}).get("daily_limit", 20))
    if _sent_today(core) >= limit:
        raise PolicyDenied(f"the daily WhatsApp limit ({limit}) is reached")
    return Assessment(tier="confirm", title="Send a WhatsApp message",
                      payload={"To": contact, "Message": text,
                               "Sent today": f"{_sent_today(core)} of {limit}"}, trust_key=contact)


def _open(b: "Browser", url: str) -> str:
    page = b.page()
    if not page.url.startswith(url):
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
    deadline = time.time() + 60
    while time.time() < deadline:
        if page.locator(CHAT_LIST).first.is_visible():
            return "ready"
        if page.locator(QR).first.is_visible():
            return "login"
        page.wait_for_timeout(500)
    return "timeout"


def _open_chat(page, contact: str) -> str:
    """Open the one chat named exactly `contact`; returns its name."""
    search = page.get_by_role("textbox", name=re.compile(r"search", re.I)).first
    search.click(timeout=15000)
    search.fill(contact)
    page.wait_for_timeout(1500)
    titles = page.locator('#pane-side span[title], [aria-label="Chat list"] span[title]')
    names = [t for t in titles.evaluate_all("els => els.map(e => e.getAttribute('title'))") if t]
    exact = [n for n in dict.fromkeys(names) if n.casefold() == contact.casefold()]
    if len(exact) != 1:
        near = ", ".join(list(dict.fromkeys(names))[:8]) or "none"
        search.fill("")
        raise ToolError(f"no single chat named exactly '{contact}'. Similar chats: {near}")
    page.locator(f'#pane-side span[title="{exact[0]}"], [aria-label="Chat list"] span[title="{exact[0]}"]').first.click()
    return exact[0]


def _send(b: "Browser", contact: str, text: str) -> str:
    page = b.page()
    name = _open_chat(page, contact)
    box = page.locator('footer div[contenteditable="true"]').first
    box.click(timeout=15000)
    for i, line in enumerate(text.split("\n")):
        if i:
            page.keyboard.press("Shift+Enter")
        page.keyboard.type(line, delay=15)
    page.keyboard.press("Enter")
    page.wait_for_timeout(1200)
    if (box.inner_text() or "").strip():
        raise ToolError("the message box is not empty after sending; please check WhatsApp")
    return f"Sent to {name}."


ATTACH = ('footer [data-icon="plus"], footer [data-icon="plus-rounded"], footer [data-icon="attach-menu-plus"], '
          'footer [data-icon="clip"], footer [aria-label="Attach"], footer [title="Attach"]')
SEND = '[data-icon="send"], [data-icon="wds-ic-send-filled"], [aria-label="Send"]'


def _send_audio(b: "Browser", contact: str, ogg: bytes) -> str:
    """Phase 40: attach an OGG Opus voice note made by Friday. WhatsApp Web has no way to upload a real
    push-to-talk note, so it arrives as an audio file with its own player. The bytes go straight to the page's
    file input; no file path is involved."""
    page = b.page()
    name = _open_chat(page, contact)
    page.locator(ATTACH).first.click(timeout=15000)
    page.wait_for_timeout(600)
    inputs = page.locator('input[type="file"]')
    if inputs.count() == 0:
        raise ToolError("WhatsApp's attach menu did not open; nothing was sent")
    accepts = inputs.evaluate_all("els => els.map(e => e.getAttribute('accept') || '*')")
    pick = next((i for i, a in enumerate(accepts) if a == "*" or "audio" in a), 0)   # the Document / Audio input
    inputs.nth(pick).set_input_files({"name": "voice-note.ogg", "mimeType": "audio/ogg", "buffer": ogg})
    page.locator(SEND).first.click(timeout=20000)
    page.wait_for_timeout(2500)
    if page.locator(SEND).first.is_visible():
        raise ToolError("the voice note is still waiting in WhatsApp's preview; please check WhatsApp")
    return f"Voice note sent to {name}."


@tool("send_whatsapp", "Send one WhatsApp message to one contact (exact chat name) via WhatsApp Web. "
      "The user always sees and approves the exact text first. Max 20 per day.",
      {"contact": S, "text": S}, ["contact", "text"], assess=_assess)
def send_whatsapp(args: dict, core: "Friday"):
    b = browser(core)
    url = str(core.settings.get("whatsapp.url", WA_URL))
    for _ in range(3):
        state = b.run(lambda: _open(b, url), timeout=90)
        if state == "ready":
            break
        if state == "login":
            core.handoff("whatsapp login", "scan the WhatsApp QR code in the Friday Chrome window "
                                           "(phone: WhatsApp > Linked devices > Link a device)")
            if core.cancel_event.is_set():
                raise ToolError("stopped by the kill switch")
    else:
        raise ToolError("WhatsApp Web did not load")
    result = b.run(lambda: _send(b, args["contact"].strip(), args["text"]), timeout=120)
    core.state.set("whatsapp_sent", {"date": date.today().isoformat(), "n": _sent_today(core) + 1})
    return result
