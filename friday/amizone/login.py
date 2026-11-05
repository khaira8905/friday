r"""Log in to Amizone once in Friday's browser profile (2026-11-01):  .venv\Scripts\python -m friday.amizone.login

Amizone's Cloudflare check refuses any browser that automation is driving, even when the user ticks it. So the login
happens in a plain Chrome window (no automation, no Playwright) that uses Friday's own profile folder: the user passes
the check and logs in as a person, then closes the window. Friday's syncs reuse the session cookies left in that
profile and never touch the login page. When the session expires, the sync says so and the user runs this again.
Friday never fills, ticks or bypasses anything here; it only opens the window and syncs after it closes.
"""
from __future__ import annotations

import os
import subprocess
import sys

HOME = "https://s.amizone.net/"


def find_chrome() -> str:
    candidates = []
    for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(var)
        if base:
            candidates.append(os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"))
    try:
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe") as k:
                    candidates.append(winreg.QueryValue(k, None))
            except OSError:
                continue
    except ImportError:
        pass
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    raise FileNotFoundError("Chrome isn't installed where Friday can find it")


def command(profile) -> list[str]:
    return [find_chrome(), f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
            "--new-window", HOME]


def main(argv: list[str] | None = None) -> int:
    from friday.core import Friday
    from friday.amizone.sync import get
    core = Friday(start_worker=False)
    b = core.services.get("browser")
    if b is not None and b.active:
        b.close()                                   # one Chrome per profile folder
    print("A Chrome window opens on Amizone. Pass the Cloudflare check, log in, wait for your dashboard, then CLOSE "
          "that window. Friday syncs right after.")
    core.audit.log("amizone_login_window", {}, "-", "user", "opened a plain Chrome window for the user to log in",
                   origin="user")
    subprocess.run(command(core.paths.chrome_profile), check=False)
    print(get(core).run(on_demand=True))
    b = core.services.get("browser")
    if b is not None:
        b.shutdown() if hasattr(b, "shutdown") else b.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
