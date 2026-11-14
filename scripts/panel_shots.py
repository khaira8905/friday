"""Guardian helper for the Phase 47 review pass: every screen of the panel, in two themes, at normal and maximised
sizes, each checked against DESIGN.md (scripts/design_lint.py).

Runs a throwaway Friday in a temporary folder (test config, in-memory vault, sample data in the real shapes: Amizone
courses and deadlines, reminders, alerts, sent messages, a voice note, one pending approval, a running task), opens the
real panel page in headless Chrome and saves PNGs plus review.json to %USERPROFILE%\\FridayData\\screenshots\\phase47.
It never touches the running Friday or the real vault.

    .venv\\Scripts\\python scripts\\panel_shots.py [--themes graphite,paper] [--only home,chat] [--out DIR]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("FRIDAY_INSTANCE_TAG", f"-shots{os.getpid()}")
os.environ["FRIDAY_OLLAMA_EXE"] = ""

import keyring  # noqa: E402
import numpy as np  # noqa: E402

import design_lint  # noqa: E402
from tests.conftest import _MemoryKeyring, open_panel  # noqa: E402

OUT = Path(os.environ["USERPROFILE"]) / "FridayData" / "screenshots" / "phase47"
SIZES = {"normal": (1040, 720, False), "max": (1600, 900, True)}
MAIN = ["home", "chat", "inbox", "amizone"]
SECTIONS = ["profile", "general", "design", "permissions", "mode", "messages", "mail", "memory", "routines", "focus",
            "files", "notifications", "history", "logs", "guardian"]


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
    from friday.amizone.sync import get
    from friday.contacts import contacts
    from friday.voicenotes import VoiceNotes
    now = datetime.now()
    day = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][now.weekday()]

    def due(days: int) -> str:
        return (now + timedelta(days=days)).strftime("%d/%m/%Y")
    get(core).store.apply({
        "courses": [{"code": "CSE207", "name": "Operating Systems", "attended": 26, "total": 36},
                    {"code": "CSE301", "name": "Computer Networks", "attended": 31, "total": 40},
                    {"code": "CSE209", "name": "Database Systems", "attended": 34, "total": 38},
                    {"code": "MAT205", "name": "Probability", "attended": 29, "total": 33}],
        "timetable": [{"day": day, "start": "09:15", "end": "10:10", "code": "CSE207", "room": "E2-204"},
                      {"day": day, "start": "11:20", "end": "12:15", "code": "CSE301", "room": "E2-110"}],
        "assignments": [{"id": "a1", "code": "CSE301", "title": "Subnetting worksheet", "kind": "assignment", "due": due(1)},
                        {"id": "a2", "code": "CSE209", "title": "Normalisation quiz", "kind": "quiz", "due": due(3)},
                        {"id": "a3", "code": "MAT205", "title": "Problem set 6", "kind": "assignment", "due": due(6)}],
        "marks": [{"code": "CSE209", "item": "Quiz 2", "score": 8, "max": 10}],
        "notices": [{"id": "n1", "title": "Mid-semester schedule published", "date": now.strftime("%d/%m/%Y")}]})
    contacts(core).save_all([{"name": "Ansh Mehta", "nicknames": ["Ansh"], "whatsapp": "Ansh M", "email": "ansh@uni.example"},
                             {"name": "Me", "nicknames": ["myself"], "whatsapp": "Message yourself"}])
    for text, when in (("Call Mum", "in 2 hours"), ("Leave for the OS lab", "tomorrow 8:30am")):
        core.gate.call("reminder_add", {"text": text, "when": when}, origin="user")
    core.remember_notification("Amizone", "CSE207 attendance is 72.2%, below 75%.", "amizone_danger")
    core.remember_notification("Reminder", "Submit the lab record", "reminder")
    core.audit.log("send_whatsapp", {"contact": "Ansh M", "text": "Running 10 minutes late"}, "auto", "auto", "sent",
                   origin="user")
    core.services["voicenotes"] = vn = VoiceNotes(core, engine=SpeechLike())
    rec = vn.make("This is Friday testing a real voice note.", "", {"effect": "robot"})
    core.say("Networks mein kitni attendance hai?", role="user")
    core.say("Computer Networks mein 77.5% hai. 75 ke upar rehne ke liye abhi 1 class miss kar sakte ho.")
    core.say("Send me a voice note on WhatsApp in a robot voice saying this is Friday testing a real voice note.",
             channel="voice", role="user")
    core.say(f"Voice note ({rec['seconds']} s) sent to Me on whatsapp. I can see the bubble in the chat.",
             note={"id": rec["id"], "seconds": rec["seconds"], "voice": "Friday (robot)"})


def busy(core) -> None:
    """A running task with steps, a streaming reply and one approval waiting (for the Chat, Inbox and Home shots)."""
    from friday.core import Task
    core.say("Email the placement cell that I'll attend Friday's drive.", role="user")
    threading.Thread(target=lambda: core.gate.call("schedule_add", {"name": "drive_reminder", "when": "every day at 08:00",
                                                                    "task": "remind me about the placement drive"},
                                                   origin="brain:claude"), daemon=True).start()
    core.current = Task(text="Email the placement cell that I'll attend Friday's drive.")
    core.add_step("list_contacts", "auto", "Placement Cell")
    core.add_step("gmail_draft", "auto", "draft ready, 46 words")
    core.add_step("schedule_add", "confirm", "waiting for your approval")
    core.partial = {"task": core.current.id, "text": "I've drafted the email to the placement cell. It says you'll "
                                                       "attend Friday's drive and asks for the reporting"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--themes", default="graphite,paper")
    ap.add_argument("--only", default="")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    themes = [t.strip() for t in args.themes.split(",") if t.strip()]
    only = {s.strip() for s in args.only.split(",") if s.strip()}
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    keyring.set_keyring(_MemoryKeyring())
    from playwright.sync_api import sync_playwright

    from friday import prefs, server
    from friday.core import Friday
    results: dict[str, dict] = {}
    with tempfile.TemporaryDirectory(prefix="friday-shots-", ignore_cleanup_errors=True) as tmp:
        core = Friday(sandbox(Path(tmp)), start_worker=False)
        httpd = server.start(core)
        seed(core)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome", headless=True)
            for phase in ("calm", "busy"):
                if phase == "busy":
                    busy(core)
                    time.sleep(0.5)
                for theme in themes:
                    prefs.set_pref(core, "ui.theme", theme)
                    for size, (w, h, maxed) in SIZES.items():
                        pg = browser.new_page(viewport={"width": w, "height": h})
                        errors: list[str] = []
                        pg.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
                        open_panel(pg, core)
                        pg.wait_for_selector("#tabs button")
                        pg.wait_for_timeout(1200)
                        if maxed:
                            pg.evaluate("setWindowState({maxed: true})")
                        screens = (MAIN + SECTIONS) if phase == "calm" else ["chat", "inbox", "home"]
                        for name in screens:
                            key = name if phase == "calm" else name + "-busy"
                            if only and name not in only:
                                continue
                            pg.evaluate(f"show('{name}')")
                            pg.wait_for_timeout(900 if name in ("home", "chat", "inbox", "amizone", "general") else 500)
                            pg.screenshot(path=str(out / f"{key}-{theme}-{size}.png"))
                            found = design_lint.lint(pg) + [f"script error: {e}" for e in errors]
                            errors.clear()
                            r = results.setdefault(key, {"violations": set(), "shots": 0})
                            r["violations"].update(found)
                            r["shots"] += 1
                        pg.close()
            browser.close()
        httpd.shutdown()
    report = {k: {"shots": v["shots"], "violations": sorted(v["violations"])} for k, v in results.items()}
    (out / "review.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    bad = 0
    for k, v in report.items():
        bad += len(v["violations"])
        print(f"{k:<16} {v['shots']} shots  {len(v['violations'])} violation(s)")
        for line in v["violations"]:
            print("    " + line)
    print(f"\n{len(report)} screens, {bad} violation(s). Saved to {out}")


if __name__ == "__main__":
    main()
