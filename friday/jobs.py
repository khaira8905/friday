"""Persistent job scheduler (Phase 31) for Friday's own recurring work: Amizone sync, log rotation, Gmail sign-in
reminders. Last-run times live in data/state.json ("jobs_last"), so the schedule survives restarts.

A job that was missed (Friday off or asleep) runs ONCE when Friday next checks, at startup or after sleep, never
once per missed period. Jobs run on their own thread so a slow one never blocks the tick; a job already running
is not started twice.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from friday.core import Friday


@dataclass
class Job:
    name: str
    every: Callable[[], float]        # seconds between runs (read each time, so settings changes apply)
    run: Callable[[], object]
    enabled: Callable[[], bool] = lambda: True


class Jobs:
    def __init__(self, core: "Friday"):
        self.core = core
        self.jobs: dict[str, Job] = {}
        self.running: set[str] = set()
        self._lock = threading.Lock()

    def add(self, job: Job) -> None:
        self.jobs[job.name] = job

    def _last(self) -> dict:
        return dict(self.core.state.get("jobs_last") or {})

    def due(self, now: float | None = None) -> list[str]:
        now = now or time.time()
        last = self._last()
        out = []
        from friday.heat import paused_job
        for name, job in self.jobs.items():
            if name in self.running or not job.enabled() or paused_job(self.core, name):   # Phase 48: cooling down
                continue
            t = last.get(name)
            if t is None:                     # first time: start counting now, don't run immediately
                last[name] = now
                self.core.state.set("jobs_last", last)
                continue
            if now >= t + job.every():
                out.append(name)
        return out

    def run_due(self, now: float | None = None, wait: bool = False) -> list[str]:
        names = self.due(now)
        if not names:
            return []
        last = self._last()
        for n in names:
            last[n] = now or time.time()      # mark first: a missed job runs once, never once per missed period
        self.core.state.set("jobs_last", last)
        threads = []
        for n in names:
            th = threading.Thread(target=self._run, args=(n,), daemon=True, name=f"friday-job-{n}")
            threads.append(th)
            th.start()
        if wait:
            for th in threads:
                th.join(60)
        return names

    def _run(self, name: str) -> None:
        with self._lock:
            if name in self.running:
                return
            self.running.add(name)
        try:
            self.jobs[name].run()
            self.core.emit("job_done", name=name)
        except Exception as e:  # noqa: BLE001 — a failing job is reported, never crashes Friday
            self.core.audit.log("job", {"name": name}, "-", "error", f"{type(e).__name__}: {e}"[:200], origin="system")
        finally:
            with self._lock:
                self.running.discard(name)


def install(core: "Friday") -> Jobs:
    jobs = Jobs(core)

    def amizone():
        """The one Amizone sync path (the old Phase 8 daily-check routine was merged into it in round 7)."""
        from friday.amizone import goamizone                 # Phase 50: experimental backup, off by default
        try:
            if goamizone.maybe_sync(core):
                return
        except Exception as e:  # noqa: BLE001 — the backup failing is reported, the normal path still runs
            core.audit.log("amizone_go_backup", {}, "-", "error", str(e)[:200], origin="system")
        if not core.services["vault"].has("amizone_username"):
            if not core.state.get("amizone_setup_noted"):          # one quiet line, never an error in chat
                core.state.set("amizone_setup_noted", True)
                core.remember_notification("Amizone", "Amizone not set up yet (run: python -m friday.amizone.setup)",
                                           "amizone")
            return
        from friday.amizone.sync import get
        s = get(core)
        if s.due():
            s.run()

    jobs.add(Job("amizone_sync", lambda: float(core.settings.get("amizone.sync_hours", 3) or 3) * 3600, amizone))
    jobs.add(Job("log_rotate", lambda: 86400.0, lambda: core.audit.rotate(30)))
    jobs.add(Job("memory_budget", lambda: 300.0, lambda: __import__("friday.membudget", fromlist=["check"]).check(core)))
    jobs.add(Job("gmail_reminders", lambda: 3600.0, lambda: __import__("friday.gmail.reminders",
                                                                         fromlist=["check"]).check(core)))
    core.services["jobs"] = jobs
    return jobs
