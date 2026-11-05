"""Amizone sync (Phase 27): every few hours while the laptop is on, plus "check Amizone" on demand.

Never hammers the site: one sync at a time, at least `amizone.sync_hours` (default 3) apart, and after a failure the
wait doubles (30 min, 1 h, 2 h ... up to 24 h). A login that needs the user (Cloudflare check, CAPTCHA, OTP) is
not retried in the background: the user is told once and the next try waits for "check Amizone".
"""
from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING, Callable

from friday.amizone import alerts
from friday.amizone.store import Store

if TYPE_CHECKING:
    from friday.core import Friday

MIN_BACKOFF, MAX_BACKOFF = 1800.0, 86400.0


class NeedsUser(Exception):
    """The site wants a human (login check, CAPTCHA, OTP)."""


class Sync:
    def __init__(self, core: "Friday", fetch: Callable[["Friday"], dict] | None = None):
        self.core = core
        self.store = Store(core.paths.data / "amizone.db")
        self.fetch = fetch
        self._lock = threading.Lock()
        self.running = False

    def _fetch(self) -> dict:
        if self.fetch is not None:
            return self.fetch(self.core)
        from friday.amizone.client import fetch_all
        return fetch_all(self.core)

    def status(self) -> dict:
        s = self.store
        return {"last_sync": s.meta("last_sync"), "last_error": s.meta("last_error"), "next_try": s.meta("next_try"),
                "needs_user": bool(s.meta("needs_user")), "running": self.running}

    def due(self, now: float | None = None) -> bool:
        now = now or time.time()
        if not self.core.settings.get("amizone.enabled", True) or self.store.meta("needs_user"):
            return False
        if self.extension_only():                     # Phase 36: data comes from the extension only
            return False
        if not self.core.services["vault"].has("amizone_username"):
            return False
        hours = float(self.core.settings.get("amizone.sync_hours", 3) or 3)
        last = self.store.meta("last_attempt") or 0
        return now >= max(last + hours * 3600, self.store.meta("next_try") or 0)

    def run(self, on_demand: bool = False) -> str:
        if not self._lock.acquire(blocking=False):
            return "An Amizone sync is already running."
        self.running = True
        s = self.store
        try:
            now = time.time()
            if not on_demand and now < (s.meta("next_try") or 0):
                return "Amizone is backing off after an error; try again later or say 'check Amizone'."
            s.set_meta("last_attempt", now)
            try:
                snap = self._fetch()
            except NeedsUser as e:
                s.set_meta("needs_user", True)
                s.set_meta("last_error", str(e))
                self.core.notify("Amizone needs you", f"{e}. Then say 'check Amizone'.")
                return f"Amizone needs you: {e}."
            except Exception as e:  # noqa: BLE001 — site slow/down/changed: back off, never hammer it
                wait = min(max(MIN_BACKOFF, float(s.meta("backoff") or 0) * 2), MAX_BACKOFF)
                s.set_meta("backoff", wait)
                s.set_meta("next_try", now + wait)
                s.set_meta("last_error", f"{type(e).__name__}: {e}"[:300])
                self.core.audit.log("amizone_sync", {}, "-", "error", str(e)[:200], origin="system")
                return f"Amizone sync failed ({e}); I'll try again in {wait / 3600:.1f} h."
            r = self._apply(snap, now, "scraper")
            return f"Amizone synced: {len(snap.get('courses') or [])} courses, {r['changes']} changes, " \
                   f"{r['alerts']} alerts."
        finally:
            self.running = False
            self._lock.release()

    def _apply(self, snap: dict, now: float, source: str) -> dict:
        """Store a snapshot (history kept) and send the alerts it causes. Same path for scraper and extension."""
        s = self.store
        changes = s.apply(snap, now)
        for k in ("backoff", "next_try", "last_error", "needs_user"):
            s.set_meta(k, None)
        s.set_meta("last_source", source)
        st = self.core.settings
        found = alerts.build(s, changes, offsets_h=tuple(st.get("amizone.alert_offsets_h", (72, 24, 3))),
                             warn=float(st.get("amizone.warn_percent", 80)),
                             danger=float(st.get("amizone.danger_percent", 75)))
        alerts.send(self.core, found)
        self.core.audit.log("amizone_sync", {"courses": len(snap.get("courses") or []), "source": source}, "-",
                            "auto", f"{len(changes)} changes, {len(found)} alerts", origin="system")
        self.core.emit("amizone_synced", changes=len(changes))
        return {"changes": len(changes), "alerts": len(found)}

    def apply_snapshot(self, snap: dict, source: str = "extension") -> dict:
        """Phase 36: data the extension sent (already validated and parsed). Waits for a running sync."""
        with self._lock:
            return self._apply(snap, time.time(), source)

    def extension_only(self) -> bool:
        """Setting amizone.mode = "extension": no background scraping, no saved password needed."""
        return str(self.core.settings.get("amizone.mode", "both")) == "extension"

    def tick(self) -> None:
        """Called on the core's 30-second tick: deadline and attendance reminders from the local copy. The sync
        itself is a persistent job (friday/jobs.py "amizone_sync"), so a sync missed while off runs once."""
        if self.store.meta("last_sync") and not self.running:
            alerts.send(self.core, alerts.build(self.store, [], warn=float(self.core.settings.get(
                "amizone.warn_percent", 80)), danger=float(self.core.settings.get("amizone.danger_percent", 75))))


def get(core: "Friday") -> Sync:
    if "amizone" not in core.services:
        core.services["amizone"] = Sync(core)
    return core.services["amizone"]
