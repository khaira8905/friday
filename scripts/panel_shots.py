"""Guardian helper: screenshots of the panel (Home, Chat, the voice-note bubble) in two themes.

Runs a throwaway Friday in a temporary folder (test config, in-memory vault, sample messages, one synthetic voice
note, one pending approval, a running task with a streaming reply), opens the real panel page in headless Chrome and
saves PNGs to %USERPROFILE%\\FridayData\\screenshots\\neon. It never touches the running Friday or the real vault.

    .venv\\Scripts\\python scripts\\panel_shots.py [--themes neon,paper]
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("FRIDAY_INSTANCE_TAG", f"-shots{os.getpid()}")
os.environ["FRIDAY_OLLAMA_EXE"] = ""

import keyring  # noqa: E402
import numpy as np  # noqa: E402

from tests.conftest import _MemoryKeyring, open_panel  # noqa: E402

OUT = Path(os.environ["USERPROFILE"]) / "FridayData" / "screenshots" / "neon"


class SpeechLike:
    """A stand-in for Kokoro: a voiced tone with syllable-like loudness, so the waveform looks like speech."""
    def available(self):
        return True

    def voices(self):
        return [{"id": "af_heart", "name": "heart", "group": "g", "lang": "en"}]

    def synth(self, text, voice="af_heart", speed=1.0, mix="", ratio=0.0):
        sr, secs = 24000, min(6.0, 0.9 + len(text) / 16)
        t = np.arange(int(sr * secs)) / sr
        rng = np.random.default_rng(len(text))
        env = np.clip(np.sin(2 * np.pi * 3.1 * t) * 0.5 + 0.5, 0, 1) ** 1.6
        env *= np.interp(t, np.linspace(0, secs, 14), rng.uniform(0.25, 1.0, 14))
        return (0.45 * env * np.sin(2 * np.pi * 180 * t * (1 + 0.05 * np.sin(2 * np.pi * 0.7 * t)))).astype(np.float32)


def sandbox(base: Path):
    from friday.paths import Paths
    home = base / "home"
    folders = {"Home": home, "Documents": home / "Documents", "Downloads": home / "Downloads",
               "Desktop": home / "Desktop", "LocalAppData": home / "AppData" / "Local"}
    for p in folders.values():
        p.mkdir(parents=True, exist_ok=True)
    root = base / "FridayRoot"
    (root / "config").mkdir(parents=True)
    (root / "friday").mkdir()
    for name in ("policy.yaml", "friday.yaml"):
        shutil.copy(ROOT / "config" / name, root / "config" / name)
    paths = Paths(root=root, folders=folders)
    paths.ensure()
    return paths


def seed(core) -> None:
    from friday.core import Task
    from friday.voicenotes import VoiceNotes
    core.services["voicenotes"] = vn = VoiceNotes(core, engine=SpeechLike())
    rec = vn.make("This is Friday testing a real voice note.", "", {"effect": "robot"})
    core.say("Networks mein kitni attendance hai?", role="user")
    core.say("Computer Networks mein 71% hai. 75 ke liye agli 4 classes lagatar attend karni hongi; bunk ka scope "
             "abhi zero hai.")
    core.say("Friday, send me a voice note on WhatsApp in a robot voice saying this is Friday testing a real voice "
             "note.", channel="voice", role="user")
    core.say(f"Voice note ({rec['seconds']} s) sent to Me on whatsapp. Sent to yourself as a voice message; I can "
             "see the bubble in the chat.", note={"id": rec["id"], "seconds": rec["seconds"], "voice": "Friday (robot)"})
    core.say("Email the placement cell that I'll attend Friday's drive.", channel="telegram", role="user")
    threading.Thread(target=lambda: core.gate.call("schedule_add", {"name": "drive_reminder", "when": "every day at 08:00",
                                                                    "task": "remind me about the placement drive"},
                                                   origin="brain:claude"), daemon=True).start()
    core.current = Task(text="Email the placement cell that I'll attend Friday's drive.")
    core.add_step("list_contacts", "auto", "Placement Cell <placements@example.edu>")
    core.add_step("gmail_draft", "auto", "draft ready, 46 words")
    core.add_step("schedule_add", "confirm", "waiting for your approval")
    core.partial = {"task": core.current.id, "text": "I've drafted the email to the placement cell. It says you'll "
                                                       "attend Friday's drive and asks for the reporting"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--themes", default="neon,paper")
    themes = [t.strip() for t in ap.parse_args().themes.split(",") if t.strip()]
    keyring.set_keyring(_MemoryKeyring())
    OUT.mkdir(parents=True, exist_ok=True)
    from playwright.sync_api import sync_playwright

    from friday import prefs, server
    from friday.core import Friday
    with tempfile.TemporaryDirectory(prefix="friday-shots-", ignore_cleanup_errors=True) as tmp:
        core = Friday(sandbox(Path(tmp)), start_worker=False)
        httpd = server.start(core)
        seed(core)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome", headless=True)
            for theme in themes:
                prefs.set_pref(core, "ui.theme", theme)
                pg = browser.new_page(viewport={"width": 1280, "height": 800}, device_scale_factor=1)
                errors: list[str] = []
                pg.on("pageerror", lambda e: errors.append(str(e)))
                open_panel(pg, core)
                pg.wait_for_selector("#tabs button")
                pg.wait_for_timeout(900)
                pg.locator("#tab-home").click()
                pg.wait_for_selector("#home-tiles .tile")
                pg.wait_for_timeout(1200)
                pg.screenshot(path=str(OUT / f"{theme}-home.png"))
                pg.locator("#tab-chat").click()
                pg.wait_for_selector(".vn[data-wave='real']")
                pg.wait_for_timeout(900)
                pg.screenshot(path=str(OUT / f"{theme}-chat.png"))
                bubble = pg.locator(".msg.friday", has=pg.locator(".vn")).first
                bubble.locator(".play").click()
                pg.wait_for_timeout(1300)
                bubble.screenshot(path=str(OUT / f"{theme}-voice-note.png"))
                print(theme, "errors:", errors or "none")
                pg.close()
            browser.close()
        httpd.shutdown()
    print("saved to", OUT)


if __name__ == "__main__":
    main()
