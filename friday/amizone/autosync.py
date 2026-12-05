"""Phase 50: the daily Amizone sync times (IST, default 17:00 and 23:00; Amizone tab > Sync times).

The extension does the sync itself (chrome.alarms). Friday's part, on its 30-second tick:
  - keeps schedule.json (read by the host when the extension connects) and the extension's alarms up to date;
  - at a sync time, if Chrome isn't running, starts it minimised so the extension can run (it catches up a slot it
    missed by up to 30 minutes);
  - 30 minutes after a sync time, if no sync arrived, notifies once.
Both only after the extension has connected at least once (so nothing happens before the user has set it up).
"""
from __future__ import annotations

import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from friday.amizone import outbox

if TYPE_CHECKING:
    from friday.core import Friday

IST = timezone(timedelta(hours=5, minutes=30))
LATE_S = 30 * 60
CHROME = (Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
          Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"))


def times(core: "Friday") -> list[str]:
    t = core.settings.get("amizone.sync_times") or outbox.DEFAULT_TIMES
    return [x for x in t if isinstance(x, str)] or list(outbox.DEFAULT_TIMES)


def slots(day_times: list[str], now: float) -> list[tuple[str, float]]:
    """(key, UTC timestamp) of today's sync times in IST."""
    d = datetime.fromtimestamp(now, IST).date()
    out = []
    for t in day_times:
        h, m = (int(x) for x in t.split(":"))
        ts = datetime(d.year, d.month, d.day, h, m, tzinfo=IST).timestamp()
        out.append((f"{d.isoformat()} {t}", ts))
    return out


def chrome_running() -> bool:
    import psutil
    for p in psutil.process_iter(["name", "cmdline"]):
        if (p.info["name"] or "").lower() == "chrome.exe" and "friday\\chrome-profile" not in " ".join(
                p.info["cmdline"] or []).lower():
            return True
    return False


def launch_chrome() -> bool:
    """The user's own Chrome, minimised, no page and no extra profile: the extension's worker starts with it."""
    exe = next((str(p) for p in CHROME if p.exists()), shutil.which("chrome"))
    if not exe:
        return False
    subprocess.Popen([exe, "--start-minimized"], creationflags=0x00000008 | 0x00000200)   # DETACHED, NEW_GROUP
    return True


class AutoSync:
    def __init__(self, core: "Friday", launcher: Callable[[], bool] = launch_chrome,
                 running: Callable[[], bool] = chrome_running, clock: Callable[[], float] = time.time):
        self.core, self.launcher, self.running, self.clock = core, launcher, running, clock
        self.written: list[str] = []

    def tick(self) -> None:
        core = self.core
        want = times(core)
        if want != self.written:                         # the user changed the times: tell the host and the extension
            outbox.write_schedule(core.paths.runtime, want)
            self.written = want
            from friday.amizone import bridge
            b = bridge.get(core)
            if b.connected():
                threading.Thread(target=b.send, args=("schedule", {"times": want}, 20.0), daemon=True).start()
        if not core.state.get("amizone_ext_seen"):        # the extension never connected: nothing to watch yet
            return
        now, done, changed = self.clock(), dict(core.state.get("amizone_slots") or {}), False
        from friday.amizone.sync import get
        store = get(core).store
        for key, ts in slots(want, now):
            st = dict(done.get(key) or {})
            if ts <= now < ts + LATE_S and not st.get("checked"):
                st["checked"] = True
                if not self.running():
                    st["launched"] = bool(self.launcher())
                    core.audit.log("amizone_autosync", {"slot": key}, "-", "auto",
                                   "Chrome started minimised for the sync" if st["launched"] else "Chrome not found",
                                   origin="system")
            if now >= ts + LATE_S and not st.get("warned"):
                st["warned"] = True
                last = max(float(store.meta("ext_last_sync") or 0), float(store.meta("last_sync") or 0))
                if last < ts:
                    core.notify("Amizone didn't sync", f"No Amizone sync arrived after {key[-5:]}. Open Chrome (the "
                                "Friday for Amizone extension must be loaded), or press Sync now in the Amizone tab.",
                                kind="amizone")
            if st != done.get(key):
                done[key], changed = st, True
        if changed:
            keep = sorted(done)[-12:]                    # the last few days only
            core.state.set("amizone_slots", {k: done[k] for k in keep})


def install(core: "Friday") -> AutoSync:
    a = AutoSync(core)
    core.services["amizone_autosync"] = a
    core.on("tick", lambda **_: a.tick())
    return a
