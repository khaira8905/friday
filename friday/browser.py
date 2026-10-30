"""Friday's browser: installed Chrome driven by Playwright, with its own profile.

- Profile: %LOCALAPPDATA%\\Friday\\chrome-profile (never the user's main Chrome profile).
- Playwright's sync API is single-threaded, so one worker thread owns it; callers use .run(fn).
- Chrome starts on first use and closes after `browser.idle_close_minutes` (default 5) of no use.
- File-chooser dialogs are swallowed (no uploads); page dialogs are dismissed.
"""
from __future__ import annotations

import os
import queue
import re
import threading
import time
from concurrent.futures import Future
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable
from urllib.parse import urlparse

import psutil

if TYPE_CHECKING:
    from friday.core import Friday

PAGE_JS = (Path(__file__).parent / "browser_page.js").read_text(encoding="utf-8")


class Browser:
    def __init__(self, core: "Friday"):
        self.core = core
        self._q: queue.Queue[tuple[Callable[[], Any], Future]] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._pw = None
        self.ctx = None
        self._page = None
        self.last_used = 0.0
        core.on("tick", lambda **_: self.idle_check())

    # ---- worker thread ---------------------------------------------------------------------
    def _loop(self) -> None:
        while True:
            fn, fut = self._q.get()
            if fut.set_running_or_notify_cancel():
                try:
                    fut.set_result(fn())
                except BaseException as e:  # noqa: BLE001 — hand every error back to the caller
                    fut.set_exception(e)

    def run(self, fn: Callable[[], Any], timeout: float = 180) -> Any:
        if threading.current_thread() is self._thread:
            return fn()
        if not self._thread or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._loop, daemon=True, name="friday-browser")
            self._thread.start()
        fut: Future = Future()
        self._q.put((fn, fut))
        return fut.result(timeout)

    # ---- everything below runs on the worker thread ------------------------------------------
    @property
    def active(self) -> bool:
        return self.ctx is not None

    def _launch(self) -> None:
        from playwright.sync_api import sync_playwright
        self.core.paths.chrome_profile.mkdir(parents=True, exist_ok=True)
        self._pw = sync_playwright().start()
        self.ctx = self._pw.chromium.launch_persistent_context(
            str(self.core.paths.chrome_profile), channel="chrome",
            headless=os.environ.get("FRIDAY_HEADLESS") == "1", no_viewport=True,  # headless only in tests
            accept_downloads=True,
            args=["--no-first-run", "--no-default-browser-check", "--disable-features=Translate"])
        self.ctx.on("page", self._wire)
        for p in self.ctx.pages:
            self._wire(p)
        self._page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()

    def _wire(self, page) -> None:
        page.on("filechooser", lambda chooser: None)   # swallow: Friday never uploads files
        page.on("dialog", lambda d: d.dismiss())

    def page(self):
        self.last_used = time.time()
        if self.ctx is None:
            self._launch()
        if self._page is None or self._page.is_closed():
            open_pages = [p for p in self.ctx.pages if not p.is_closed()]
            self._page = open_pages[-1] if open_pages else self.ctx.new_page()
        # follow a tab the site just opened
        newest = [p for p in self.ctx.pages if not p.is_closed()]
        if newest and newest[-1] is not self._page and newest[-1].url not in ("about:blank", ""):
            self._page = newest[-1]
        return self._page

    def js(self, op: str, ref: int | None = None) -> Any:
        return self.page().evaluate(PAGE_JS, {"op": op, "ref": ref})

    def settle(self) -> None:
        page = self.page()
        try:
            page.wait_for_load_state("domcontentloaded", timeout=15000)
            page.wait_for_load_state("networkidle", timeout=4000)
        except Exception:  # noqa: BLE001 — busy pages never go idle; that's fine
            pass

    def host(self) -> str:
        return urlparse(self.page().url).hostname or ""

    def handoff_reason(self) -> tuple[str, str] | None:
        """If the current page needs the user (payment, CAPTCHA, OTP, login), say what they should do."""
        page = self.page()
        url = page.url
        h = self.core.policy.section("handoff", {})
        host = self.host()
        if any(re.search(p, url, re.I) for p in h.get("url_patterns") or ()):
            return "payment page", f"this is a payment/checkout page on {host}; complete or cancel it yourself"
        sig = self.js("signals") or {}
        if sig.get("captcha"):
            return "captcha", f"solve the CAPTCHA on {host}"
        if sig.get("otp"):
            return "otp", f"enter the OTP / verification code on {host}"
        text = (self.js("text") or "")[:20000]
        for p in h.get("page_text_patterns") or ():
            if re.search(p, text, re.I):
                return "sensitive page", f"this page on {host} asks for payment or verification details; handle it yourself"
        if sig.get("password") and not self.vault_site(host):
            return "login", f"log in to {host} in the Friday Chrome window"
        return None

    def vault_site(self, host: str) -> dict | None:
        vp = self.core.policy.section("vault_passwords", {})
        if not vp.get("enabled"):
            return None
        for site in vp.get("sites") or ():
            if host == site.get("host") or host.endswith("." + str(site.get("host"))):
                return dict(site)
        return None

    # ---- callable from any thread -------------------------------------------------------------
    def bring_to_front(self) -> None:
        if self.ctx is not None:
            try:
                self.run(lambda: self.page().bring_to_front(), timeout=10)
            except Exception:  # noqa: BLE001
                pass

    def idle_check(self) -> None:
        minutes = float(self.core.settings.get("browser.idle_close_minutes", 5))
        if self.ctx is not None and not self.core.handoff_info and time.time() - self.last_used > minutes * 60:
            self.close()

    def close(self) -> None:
        def _close() -> None:
            try:
                if self.ctx is not None:
                    self.ctx.close()
            finally:
                if self._pw is not None:
                    self._pw.stop()
                self.ctx, self._pw, self._page = None, None, None
        if self.ctx is None:
            return
        try:
            self.run(_close, timeout=15)
        except Exception:  # noqa: BLE001 — worker stuck mid-task: kill Chrome directly
            self._kill_chrome()
            self.ctx, self._pw, self._page = None, None, None

    def _kill_chrome(self) -> None:
        profile = str(self.core.paths.chrome_profile).lower()
        for p in psutil.process_iter(["name", "cmdline"]):
            try:
                if (p.info["name"] or "").lower() == "chrome.exe" and profile in " ".join(p.info["cmdline"] or []).lower():
                    p.kill()
            except psutil.Error:
                continue
