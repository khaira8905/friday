"""Amizone page fetching (Phase 27; pages mapped with the user's login on 2026-11-01).

Friday's own Chrome profile keeps the Amizone session. A sync opens https://s.amizone.net/Home:
- logged in: the dashboard's "My Attendance" list (ul#tasks > li, "CODE  Name  97.62%  41/42") is read;
- login page (#loginform): the username and password are filled from the vault, only on the host policy.yaml lists
  under vault_passwords. The Cloudflare check is never touched: Friday waits for it to pass on its own (it fills the
  form's hidden RecaptchaToken) and only then presses Login. If it wants a human, the window comes to the front and
  the sync stops with NeedsUser. In practice the check refuses automated browsers, so the user logs in once with
  python -m friday.amizone.login (a plain Chrome window on Friday's profile) and syncs reuse that session.
Marks, timetable and assignments live on other pages and aren't mapped yet; the snapshot leaves them out (the store
keeps what it has).
"""
from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING

from friday.amizone.sync import NeedsUser

if TYPE_CHECKING:
    from friday.core import Friday

HOME = "https://s.amizone.net/Home"
HOST = "s.amizone.net"
ROW_RX = re.compile(r"^([A-Z]{2,6}\d{3}[A-Z]?)\s+(.+?)\s+(\d{1,3}(?:\.\d+)?)\s*%\s*\(?(\d+)\s*/\s*(\d+)\)?$")
CHECK_WAIT_S = 25


def parse_attendance(rows: list[str]) -> list[dict]:
    """'MATH211 Applied Mathematics- III 97.62% 41/42' -> course dicts. Rows that don't match are skipped."""
    out, seen = [], set()
    for raw in rows:
        m = ROW_RX.match(" ".join(str(raw).split()))
        if not m or m.group(1) in seen:
            continue
        code, name, _pct, attended, total = m.groups()
        if int(attended) > int(total):
            continue
        seen.add(code)
        out.append({"code": code, "name": name.strip(), "attended": int(attended), "total": int(total)})
    return out


def _at_home(page) -> bool:
    return "/home" in (page.url or "").lower() and not page.locator("#loginform").count()


def _rows(page) -> list[str]:
    return page.evaluate("() => [...document.querySelectorAll('ul#tasks > li')].map(li => li.innerText)")


def _login(core: "Friday", b, page) -> None:
    site = b.vault_site(HOST)
    vault = core.services["vault"]
    if not site or not (vault.has("amizone_username") and vault.has("amizone_password")):
        raise NeedsUser("Amizone login isn't saved (run python -m friday.amizone.setup) or policy.yaml doesn't allow "
                        "filling it on s.amizone.net")
    def fill() -> None:
        form = page.locator("#loginform")
        form.locator("input[name=_UserName]").fill(vault.get("amizone_username"), timeout=15000)
        form.locator("input[name=_Password]").fill(vault.get("amizone_password"), timeout=15000)
    fill()
    core.audit.log("amizone_login", {"host": HOST}, "-", "auto", "filled the saved login from the vault",
                   origin="system")
    end = time.time() + CHECK_WAIT_S                  # wait for the Cloudflare check to pass by itself
    while time.time() < end:
        if _at_home(page):                            # the site may submit on its own once the check passes
            return
        try:
            state = page.evaluate("() => { const f = document.querySelector('#loginform'); return f ? "
                                  "{token: !!(f.querySelector('[name=RecaptchaToken]') || {}).value, "
                                  "user: !!(f.querySelector('[name=_UserName]') || {}).value} : null; }")
            if state and not state["user"]:
                fill()                                # a reload of the login page cleared the boxes
            elif state and state["token"]:
                break
        except Exception:  # noqa: BLE001 — the page navigated mid-check (Cloudflare reload or auto-submit)
            pass
        page.wait_for_timeout(500)
    else:
        b.bring_to_front()
        raise NeedsUser("Amizone's login needs you (its Cloudflare check refuses automated browsers): run  "
                        ".venv\\Scripts\\python -m friday.amizone.login  and log in in that window")
    if page.locator("#loginform button[type=submit]").count():
        page.locator("#loginform button[type=submit]").click(timeout=15000)
    try:
        page.wait_for_url(re.compile(r"/Home", re.I), timeout=30000)
    except Exception:  # noqa: BLE001
        b.bring_to_front()
        raise NeedsUser("Amizone didn't accept the login: run  .venv\\Scripts\\python -m friday.amizone.login") from None


def fetch_all(core: "Friday") -> dict:
    from friday.tools.browser import browser
    b = browser(core)

    def go() -> dict:
        page = b.page()
        page.goto(HOME, wait_until="domcontentloaded", timeout=45000)
        if page.locator("#loginform").count():
            _login(core, b, page)
        page.wait_for_selector("ul#tasks > li", timeout=30000)
        courses = parse_attendance(_rows(page))
        if not courses:
            raise RuntimeError("the Amizone dashboard showed no attendance rows (the page layout may have changed)")
        return {"courses": courses}
    return b.run(go, timeout=150)
