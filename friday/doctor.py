"""Health check (Phase 25):  .venv\\Scripts\\python -m friday.doctor

Prints one PASS / WARN / FAIL line per part: brain, vault, browsers, Gmail per account, Telegram, Ollama, disk space,
OneDrive (no write zone may sync to the cloud), policy integrity, settings, listeners (FAIL if anything Friday
runs listens on a non-local address) and the memory quarantine.
`--full` then runs the smoke test (python -m friday.smoke): every feature end to end in a sandbox with fakes.
Read-only: it sends nothing, reads no mail bodies and changes nothing (the vault test uses
a throwaway entry it deletes again).
"""
from __future__ import annotations

import shutil
import sys
from typing import Callable

RESULTS: list[tuple[str, str, str]] = []


def check(name: str, fn: Callable[[], tuple[str, str]]) -> None:
    try:
        status, detail = fn()
    except Exception as e:  # noqa: BLE001 — every check reports, none crashes the doctor
        status, detail = "FAIL", f"{type(e).__name__}: {e}"
    RESULTS.append((status, name, detail))
    print(f"{status:<4}  {name:<22} {detail}")


def run(core) -> list[tuple[str, str, str]]:
    RESULTS.clear()
    from friday import modes

    def brain():
        from friday.brain.claude_cli import find_claude
        exe = find_claude()
        return "PASS", f"claude CLI at {exe}; mode {modes.mode_label(core)}"

    def vault():
        v = core.services["vault"]
        v.set("doctor_check", "ok")
        ok = v.get("doctor_check") == "ok"
        v.delete("doctor_check")
        if not ok:
            return "FAIL", "Windows Credential Manager read/write"
        gone = v.missing()                       # 2026-12-06: secrets removed outside Friday (e.g. a cleanup tool)
        if gone:
            from friday.vault import restore_hint
            return "WARN", (f"{len(gone)} saved secret(s) are gone from Windows Credential Manager (removed outside "
                            "Friday): " + "; ".join(f"{n}: {restore_hint(n)}" for n in gone))
        return "PASS", "Windows Credential Manager read/write"

    def browsers():
        from friday.browser import BrowserMissing, find_brave
        chrome = shutil.which("chrome") or any(p.exists() for p in __import__("pathlib").Path(
            r"C:\Program Files\Google\Chrome\Application").glob("chrome.exe"))
        try:
            brave = find_brave(core)
        except BrowserMissing:
            brave = ""
        return ("PASS" if chrome or brave else "WARN"), f"Chrome {'found' if chrome else 'not found'}; " \
                                                         f"Brave {'found' if brave else 'not found'}"

    def gmail():
        from friday.gmail import accounts
        labels = accounts.labels(core)
        if not labels:
            return "WARN", "no Gmail account connected (python -m friday.gmail.setup --label personal --imap ...)"
        out = []
        for label in labels:
            try:
                info = accounts.client(core, label).label_info("INBOX")
                out.append(f"{label}/{accounts.backend(core, label)} ok ({info.get('messagesUnread', '?')} unread)")
            except Exception as e:  # noqa: BLE001
                out.append(f"{label} FAILED ({str(e)[:120]})")
        return ("PASS" if all("ok" in o for o in out) else "FAIL"), "; ".join(out)

    def telegram():
        v = core.services["vault"]
        uid = core.policy.section("telegram", {}).get("allowed_user_id")
        if not (v.has("telegram_token") and uid):
            return "WARN", "not set up (python -m friday.telegram.setup)"
        from friday.telegram.api import TelegramAPI
        me = TelegramAPI(v.get("telegram_token")).get_me()
        return "PASS", f"bot @{me.get('username')} for user {uid}"

    def ollama():
        local = core.brains["local"]
        ok, why = local.status()
        if not ok and "isn't running" in why:          # Phase 37: stopped on purpose until a local mode is used
            from friday.brain.ollama_server import ollama_exe
            if ollama_exe():
                return "PASS", "Ollama is stopped (Friday starts it when you pick a local mode)"
        return ("PASS" if ok else "WARN"), (f"{local.model} ready" if ok else why)

    def voice():
        from friday import tts
        if core.settings.get("voice.engine", "kokoro") == "sapi":
            return "PASS", "Windows voice (your choice in Settings)"
        if not tts.installed(core.paths.runtime / "models" / "kokoro"):
            return "WARN", "natural voice not installed (Settings > Speech > Download); using the Windows voice"
        import importlib.util
        missing = [m for m in ("kokoro_onnx", "onnxruntime") if importlib.util.find_spec(m) is None]
        if missing:
            return "WARN", "missing package(s): " + ", ".join(missing) + "; using the Windows voice"
        return "PASS", "Kokoro installed (loads when Friday speaks, unloads after 3 idle minutes)"

    def disk():
        free = shutil.disk_usage(core.paths.root).free / 2 ** 30
        return ("PASS" if free > 5 else "WARN" if free > 1 else "FAIL"), f"{free:.1f} GB free on Friday's drive"

    def policy():
        from friday.policy_rules import validate
        why = validate(core.paths.policy_file.read_text(encoding="utf-8"), core.paths.folders)
        return ("FAIL", why) if why else ("PASS", "policy.yaml loads; Friday's own folders and core 'never' rules intact")

    def settings():
        from friday.config_check import check_settings
        problems = check_settings(core.paths.settings_file)
        return ("WARN", "; ".join(problems)) if problems else ("PASS", "friday.yaml OK")

    def amizone():
        import time as _t
        from friday.amizone.sync import get
        v = core.services["vault"]
        if get(core).extension_only():           # the Friday button / extension only: no saved login needed
            last = get(core).store.meta("ext_last_sync")
            if not last:
                return "WARN", "extension only (no saved login needed); nothing shared yet: press the Friday button on Amizone"
            return "PASS", f"extension only; last shared {(_t.time() - float(last)) / 3600:.0f} h ago"
        if not (v.has("amizone_username") and v.has("amizone_password")):
            return "WARN", ("not set up (python -m friday.amizone.setup); with the Friday button on Amizone you don't "
                            "need a saved login")
        st = get(core).status()
        if st["needs_user"]:
            return "WARN", f"needs you to log in once ({st['last_error']})"
        if not st["last_sync"]:
            return "WARN", "login saved; no successful sync yet" + (f" ({st['last_error']})" if st["last_error"] else "")
        age = (_t.time() - st["last_sync"]) / 3600
        hours = float(core.settings.get("amizone.sync_hours", 3) or 3)
        if st["last_error"] or age > hours * 3:
            return "WARN", f"last good sync {age:.0f} h ago" + (f"; last error: {st['last_error']}" if st["last_error"] else "")
        return "PASS", f"synced {age:.1f} h ago"

    def amizone_ext():
        from friday.amizone.extension_setup import check
        return check()

    def services():
        from friday import breaker, offline_queue
        bad = [f"{s['service']} {s['state']} ({s['last_error'] or 'failures'})" for s in breaker.statuses(core)
               if s["state"] != "closed"]
        q = len(offline_queue.items(core))
        detail = ("; ".join(bad) if bad else "all circuits closed") + (f"; {q} item(s) waiting in the offline queue" if q else "")
        return ("WARN" if bad or q else "PASS"), detail

    def cloud_sync():
        from friday import onedrive
        return onedrive.check(core.policy.write_zones, core.paths.folders, onedrive.roots())

    def listeners():                       # Phase 38: nothing Friday runs may listen beyond this laptop
        from friday import listeners as ls
        return ls.check(core.paths.run_dir)

    def quarantine():
        n = core.services["quarantine"].count()
        return ("WARN", f"{n} item(s) held for your review (panel: Memory tab)") if n else ("PASS", "nothing held")

    for name, fn in (("listeners", listeners), ("quarantine", quarantine), ("brain", brain), ("vault", vault), ("browsers", browsers), ("gmail", gmail),
                     ("telegram", telegram), ("ollama", ollama), ("voice", voice), ("amizone", amizone), ("amizone_ext", amizone_ext), ("services", services),
                     ("disk space", disk), ("onedrive", cloud_sync), ("policy integrity", policy),
                     ("settings", settings)):
        check(name, fn)
    return list(RESULTS)


def main(argv: list[str] | None = None) -> int:
    """`--full` also runs the sandboxed smoke test (friday.smoke) after the health checks."""
    from friday.core import Friday
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--perf" in argv:                       # Phase 48: CPU, RAM and wake-ups per component over 60 s
        from friday import perf
        from friday.paths import Paths
        paths = Paths()
        secs = next((float(a.split("=", 1)[1]) for a in argv if a.startswith("--seconds=")), 60.0)
        print(f"Friday performance: measuring every Friday process for {secs:.0f} s...\n", flush=True)
        print(perf.report(perf.sample(paths.root, paths.run_dir, secs)))
        return 0
    print("Friday health check\n")
    results = run(Friday(start_worker=False))
    fails = sum(1 for s, _, _ in results if s == "FAIL")
    print(f"\n{len(results) - fails} of {len(results)} checks passed or warned; {fails} failed.")
    if "--full" in argv:
        from friday import smoke
        print()
        fails += smoke.main([a for a in argv if a != "--full"])
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
