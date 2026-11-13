"""Smoke checks with a real (headless) browser and the real speech models: browser tools on a local page, a WhatsApp
dry run on a local fake of WhatsApp Web, Kokoro, Whisper, and the panel loading every tab. Skipped with --quick."""
from __future__ import annotations

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

from friday.smoke import Skip, call, text

PAGE = b"""<html><head><title>Smoke page</title></head><body><h1>Friday smoke page</h1>
<p id="p">The answer is 42.</p><button onclick="document.getElementById('p').textContent='Clicked'">Press me</button>
</body></html>"""


def _serve(body: bytes):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}/"


def _ok(r: dict, what: str) -> str:
    if not r["ok"]:
        raise AssertionError(f"{what}: {text(r)[:200]}")
    return text(r)


def _close_browser(core) -> None:
    b = core.services.get("browser")
    if b:
        b.close()


def browser(core) -> str:
    httpd, url = _serve(PAGE)
    try:
        _ok(call(core, "browser_open", url=url), "open")
        page = _ok(call(core, "browser_read"), "read")
        assert "The answer is 42" in page and "<untrusted_data" in page, page[:200]
    finally:
        httpd.shutdown()
        _close_browser(core)
    return "open + read a local page in Friday's own (headless) Chrome profile; page text wrapped as untrusted"


def whatsapp_dry_run(core) -> str:
    from friday.contacts import contacts
    from friday.voicenotes import VoiceNotes
    from tests.test_voicenotes import Engine
    from tests.test_whatsapp import FAKE
    contacts(core).save_all([{"name": "Mom", "nicknames": [], "whatsapp": "Mom"}])
    httpd, url = _serve(FAKE.replace("QRDISPLAY", "none").replace("APPDISPLAY", "block").encode())
    real_get = core.settings.get
    core.settings.get = lambda k, d=None: url if k == "whatsapp.url" else real_get(k, d)
    try:
        _ok(call(core, "send_whatsapp", contact="Mom", text="Smoke test, ignore"), "send")
        b = core.services["browser"]
        sent = b.run(lambda: b.page().locator(".sent").all_inner_texts())
        assert sent == ["Mom: Smoke test, ignore"], sent
        core.services["voicenotes"] = VoiceNotes(core, engine=Engine())
        r = call(core, "send_voice_note", approve="reject", to="Mom", text="Smoke voice note", channel="whatsapp")
        assert not r["ok"] and core.services["voicenotes"].all(), "the voice note wasn't prepared for approval"
    finally:
        core.settings.get = real_get
        httpd.shutdown()
        core.services.pop("voicenotes", None)
        _close_browser(core)
    return "text sent on a local fake of WhatsApp Web; a voice note prepared, shown for approval, rejected (nothing sent)"


def _models():
    from friday.paths import Paths
    return Paths().runtime / "models"


def kokoro(core) -> str:
    from friday import tts
    eng = tts.Engine(_models() / "kokoro")
    if not eng.available():
        raise Skip("the natural voice isn't downloaded (Settings > Speech > Download)")
    t0 = time.time()
    try:
        pcm = eng.synth("Smoke test. Friday can speak.")
        core._smoke_pcm = pcm
        assert len(pcm) > tts.SR // 2 and float(np.abs(pcm).max()) > 0.05, "silent audio"
    finally:
        eng.unload()
    return f"{len(pcm) / tts.SR:.1f} s of speech in {time.time() - t0:.1f} s (loaded, then unloaded)"


def whisper(core) -> str:
    root = _models()
    size = next((s for s in ("tiny", "base") if any(root.glob(f"models--Systran--faster-whisper-{s}"))), "")
    if not size:
        raise Skip("no Whisper model downloaded yet (it downloads on the first push-to-talk)")
    pcm = getattr(core, "_smoke_pcm", None)
    if pcm is None:
        raise Skip("no Kokoro audio to transcribe (the kokoro check didn't run)")
    from faster_whisper import WhisperModel

    from friday import tts
    audio = np.interp(np.arange(0, len(pcm), tts.SR / 16000), np.arange(len(pcm)), pcm).astype(np.float32)
    t0 = time.time()
    model = WhisperModel(size, device="cpu", compute_type="int8", download_root=str(root), cpu_threads=4,
                         local_files_only=True)
    segs, _ = model.transcribe(audio, beam_size=1, language="en")
    heard = " ".join(s.text.strip() for s in segs)
    del model
    assert "friday" in heard.lower() or "smoke" in heard.lower(), heard
    return f"Whisper {size} heard {heard!r} in {time.time() - t0:.1f} s"


def panel(core) -> str:
    from playwright.sync_api import sync_playwright

    from friday import prefs, server
    from tests.conftest import open_panel
    if "http" not in core.services:
        server.start(core)
    prefs.set_pref(core, "ui.onboarded", True)
    errors: list[str] = []
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="chrome", headless=True)
        pg = b.new_page(viewport={"width": 1100, "height": 760})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: m.type == "error" and errors.append(m.text))
        t0 = time.time()
        open_panel(pg, core)
        pg.wait_for_selector("#tabs button")
        first = time.time() - t0
        tabs = pg.locator("#tabs button")
        n = tabs.count()
        for i in range(n):
            tabs.nth(i).click()
            pg.wait_for_timeout(150)
        b.close()
    assert not errors, errors[:3]
    return f"{n} tabs opened with no script errors; first paint {first * 1000:.0f} ms"


CHECKS = [("browser", browser), ("whatsapp (dry)", whatsapp_dry_run), ("kokoro", kokoro), ("whisper", whisper),
          ("panel", panel)]
