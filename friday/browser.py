"""Friday's browser: installed Chrome or Brave driven by Playwright, each with its own profile.

- Profiles: %LOCALAPPDATA%\\Friday\\chrome-profile and ...\\brave-profile (never the user's main profiles).
- Which one: the task's "in Brave"/"in Chrome" words, else the `browser.default` setting (chrome). Only one runs
  at a time; switching closes the other. Every rule (trusted domains, handoff, kill switch, idle close) is the same.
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
BRAVE_REL = r"BraveSoftware\Brave-Browser\Application\brave.exe"


class BrowserMissing(Exception):
    pass


def find_brave(core: "Friday | None" = None) -> str:
    """Brave's brave.exe: the browser.brave_path setting, the usual install folders, then App Paths (read-only)."""
    override = core.settings.get("browser.brave_path") if core else None
    candidates = [override] if override else []
    for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(var)
        if base:
            candidates.append(os.path.join(base, BRAVE_REL))
    try:
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\App Paths\brave.exe") as k:
                    candidates.append(winreg.QueryValue(k, None))
            except OSError:
                continue
    except ImportError:
        pass
    for c in candidates:
        if c and os.path.isfile(c) and os.path.basename(c).lower() == "brave.exe":
            return c
    raise BrowserMissing("Brave isn't installed on this laptop (or not where I can find it). Say \"in Chrome\", "
                         "or set browser.brave_path in friday.yaml.")


class Browser:
    def __init__(self, core: "Friday", kind: str = "chrome"):
        self.core = core
        self.kind = kind if kind in ("chrome", "brave") else "chrome"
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
            if fn is None:                       # shutdown(): the worker thread ends
                return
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

    @property
    def profile(self) -> Path:
        return self.core.paths.brave_profile if self.kind == "brave" else self.core.paths.chrome_profile

    def launch_options(self) -> dict:
        """Playwright options for the current kind. Raises BrowserMissing if Brave isn't installed."""
        opts = {"headless": os.environ.get("FRIDAY_HEADLESS") == "1", "no_viewport": True,  # headless only in tests
                "accept_downloads": True,
                "args": ["--no-first-run", "--no-default-browser-check", "--disable-features=Translate"]}
        if self.kind == "brave":
            opts["executable_path"] = find_brave(self.core)
        else:
            opts["channel"] = "chrome"
        return opts

    def _launch(self) -> None:
        from playwright.sync_api import sync_playwright
        opts = self.launch_options()
        self.profile.mkdir(parents=True, exist_ok=True)
        self._pw = sync_playwright().start()
        self.ctx = self._pw.chromium.launch_persistent_context(str(self.profile), **opts)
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
            return "login", f"log in to {host} in Friday's {self.kind.title()} window"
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

    def shutdown(self) -> None:
        """Close Chrome and Playwright and end the worker thread (quit, and test teardown)."""
        self.close()
        if self._thread is not None and self._thread.is_alive():
            self._q.put((None, None))
            self._thread.join(5)

    def _kill_chrome(self) -> None:
        """Kill only the browser processes using Friday's own profile (never the user's browsers)."""
        profile = str(self.profile).lower()
        exe = "brave.exe" if self.kind == "brave" else "chrome.exe"
        for p in psutil.process_iter(["name", "cmdline"]):
            try:
                if (p.info["name"] or "").lower() == exe and profile in " ".join(p.info["cmdline"] or []).lower():
                    p.kill()
            except psutil.Error:
                continue
