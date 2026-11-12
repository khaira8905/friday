"""Round 9b: a real WhatsApp voice message made from audio Friday synthesised.

Checked live on WhatsApp Web (2026-11-12):
  * The attach menu has Document, Photos & videos, Camera, Audio, Contact, Poll, New sticker. The entries open the
    system file chooser; the only <input type=file> in the page is the image one, which is why the Phase 40 sender
    (it looked for a file input) could not work.
  * A true push-to-talk voice message can only come from the "Voice message" (microphone) button. So Friday gives that
    button its own audio instead of the microphone: for this one recording the page's getUserMedia returns a stream
    that plays the note. The real microphone is never opened, and the permission is cleared again afterwards.
    The result is a normal voice-message bubble (play button, waveform, speed control). It takes as long as the note.
  * Fallback if recording fails: attach menu > Audio, which sends an inline audio player (not a document).
Success is reported only after the new outgoing bubble with a player is seen in the chat.
"""
from __future__ import annotations

import base64
import time
from typing import TYPE_CHECKING, Callable

from friday.tools.base import ToolError

if TYPE_CHECKING:
    from friday.browser import Browser

ORIGIN = "https://web.whatsapp.com"
MIC = 'footer button[aria-label="Voice message"], footer [aria-label="Voice message"]'
SEND = 'footer button[aria-label="Send"], footer [aria-label="Send"]'
CANCEL = 'footer button[aria-label="Cancel"]'
ATTACH = 'footer button[aria-label="Attach"], footer [aria-label="Attach"], footer [title="Attach"]'
ANY_SEND = 'button[aria-label="Send"], [role="button"][aria-label="Send"]'

FAKE_MIC = """(b64) => { const md = navigator.mediaDevices;
  if (!md.__fridayOrig) md.__fridayOrig = md.getUserMedia.bind(md);
  window.__fridayVoice = {done: false, err: '', asked: false};
  md.getUserMedia = async (c) => { window.__fridayVoice.asked = true; md.getUserMedia = md.__fridayOrig;
    try { const bytes = Uint8Array.from(atob(b64), ch => ch.charCodeAt(0));
      const ctx = new AudioContext(); const buf = await ctx.decodeAudioData(bytes.buffer);
      const src = ctx.createBufferSource(); src.buffer = buf;
      const dest = ctx.createMediaStreamDestination(); src.connect(dest);
      src.onended = () => { window.__fridayVoice.done = true; setTimeout(() => ctx.close(), 3000); };
      src.start(ctx.currentTime + 0.25); return dest.stream;
    } catch (e) { window.__fridayVoice.err = String(e && e.message || e); throw e; } }; }"""
RESTORE = "() => { const md = navigator.mediaDevices; if (md.__fridayOrig) md.getUserMedia = md.__fridayOrig; }"
STATE = "() => window.__fridayVoice || {done: false, err: 'not started', asked: false}"
LAST = """() => { const rows = [...document.querySelectorAll('#main [role="row"]')]; const last = rows[rows.length - 1];
  if (!last) return {id: '', n: 0, out: false, voice: false, audio: false, status: ''};
  const idEl = last.matches('[data-id]') ? last : last.querySelector('[data-id]');
  const id = idEl ? idEl.getAttribute('data-id') : '';
  const labs = [...last.querySelectorAll('[aria-label]')].map(e => (e.getAttribute('aria-label') || '').trim());
  return {id, n: rows.length,
    out: labs.includes('You:') || id.startsWith('true_') || !!last.querySelector('[data-icon="tail-out"], .message-out'),
    voice: labs.some(l => l.toLowerCase().startsWith('play voice message')),
    audio: !!last.querySelector('audio') || labs.some(l => /^(play|pause) /i.test(l) || /slider/i.test(l)),
    status: labs.find(l => /^(pending|sent|delivered|read|played)$/i.test(l)) || ''}; }"""


def last_message(page) -> dict:
    return page.evaluate(LAST)


def _settle(page) -> dict:
    """The newest message once the chat has finished loading (the list fills in a moment after opening)."""
    snap, same = last_message(page), 0
    for _ in range(12):
        page.wait_for_timeout(300)
        now = last_message(page)
        same = same + 1 if (now["id"], now["n"]) == (snap["id"], snap["n"]) else 0
        snap = now
        if same >= 3:
            break
    return snap


def record(page, data: bytes, seconds: float) -> None:
    """Press the microphone button with Friday's audio as the input, wait for it to finish, press Send."""
    ctx = page.context
    ctx.grant_permissions(["microphone"], origin=ORIGIN)
    try:
        page.evaluate(FAKE_MIC, base64.b64encode(data).decode())
        page.locator(MIC).first.click(timeout=10000)
        end = time.time() + seconds + 20
        while True:
            st = page.evaluate(STATE)
            if st["err"]:
                raise ToolError(f"Chrome could not play the note into WhatsApp ({st['err'][:80]})")
            if st["done"]:
                break
            if time.time() > end:
                raise ToolError("WhatsApp never started recording" if not st["asked"] else
                                "the recording did not finish in time")
            page.wait_for_timeout(100)
        page.wait_for_timeout(350)                       # let the recorder take the last buffer
        page.locator(SEND).first.click(timeout=10000)
    except Exception:
        try:                                             # never leave half a recording behind
            if page.locator(CANCEL).first.is_visible():
                page.locator(CANCEL).first.click(timeout=3000)
        except Exception:   # noqa: BLE001
            pass
        raise
    finally:
        try:
            page.evaluate(RESTORE)
            ctx.clear_permissions()
        except Exception:   # noqa: BLE001
            pass


def attach(page, data: bytes, fmt: str) -> None:
    """Fallback: attach menu > Audio. Arrives as an inline audio player. The bytes go to the file chooser directly."""
    page.locator(ATTACH).first.click(timeout=15000)
    page.wait_for_timeout(700)
    item = page.get_by_role("menuitem", name="Audio").or_(page.locator('li:has-text("Audio")'))
    with page.expect_file_chooser(timeout=10000) as fc:
        item.first.click(timeout=8000)
    mime = "audio/wav" if fmt == "wav" else "audio/ogg"
    fc.value.set_files({"name": f"voice-note.{fmt}", "mimeType": mime, "buffer": data})
    page.locator(ANY_SEND).first.click(timeout=20000)


def verify(page, before: dict, wait_s: float = 30) -> dict:
    """Wait for a NEW outgoing bubble that has a player. Raises if it never shows up."""
    end, snap = time.time() + wait_s, before
    while time.time() < end:
        snap = last_message(page)
        new = (snap["id"], snap["n"]) != (before["id"], before["n"])
        if new and snap["out"] and (snap["voice"] or snap["audio"]):
            break
        page.wait_for_timeout(300)
    else:
        raise ToolError("I could not see the voice note appear in the chat, so I am not counting it as sent. "
                        "Check the chat in WhatsApp before asking again.")
    end = time.time() + 20
    while time.time() < end and snap["status"].lower() == "pending":
        page.wait_for_timeout(500)
        snap = last_message(page)
    return snap


def send_voice(b: "Browser", contact: str, data: bytes, seconds: float, fmt: str = "ogg",
               stage: Callable[[str], None] = lambda name: None) -> str:
    """Open the chat, send the note, check the bubble. Returns a sentence for the chat reply."""
    from friday.tools.whatsapp import _open_chat
    page = b.page()
    stage("open chat")
    name = _open_chat(page, contact)
    before = _settle(page)
    stage("record")
    try:
        record(page, data, seconds)
    except Exception:   # noqa: BLE001  any recording problem: use the Audio attachment instead
        stage("upload")
        attach(page, data, fmt)
    stage("verify")
    snap = verify(page, before)
    kind = "voice message" if snap["voice"] else "audio message"
    waiting = ""
    if snap["status"].lower() == "pending":
        waiting = " It is still waiting to go out (clock icon); check your phone's connection."
    return f"Sent to {name} as a {kind}; I can see the bubble in the chat.{waiting}"
