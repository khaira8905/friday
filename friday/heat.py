"""Phase 48: heat guard. If Friday + Ollama stay above 70 % CPU for 2 minutes, or the whole system above 90 %, or the
CPU zone stays at 90 °C or more (read from Windows' performance counters when that works without admin), Friday:
  - switches to the Eco profile for 15 minutes (state "heat_until"; the user picking a profile ends it),
  - unloads the local model and stops the Ollama server it started (after the running task, if one is local),
  - unloads Kokoro (Eco speaks with the Windows voice), pauses screen memory and background syncs,
  - and notifies once (at most once an hour).
Samples come from the core's 30-second tick: CPU times of Friday's processes and Ollama, and the system's busy time.
"""
from __future__ import annotations

import os
import time
from collections import deque
from typing import TYPE_CHECKING

import psutil

if TYPE_CHECKING:
    from friday.core import Friday

WINDOW_S = 120.0
COOL_S = 15 * 60.0
NOTIFY_EVERY_S = 3600.0
TEMP_HOT_C = 90.0
HEAVY_JOBS = ("amizone_sync", "gmail_reminders")


class HeatGuard:
    def __init__(self, core: "Friday", clock=time.time, temp=None):
        self.core, self.clock = core, clock
        self.temp = temp if temp is not None else _temp
        self.samples: deque = deque(maxlen=16)        # (t, friday_pct, system_pct, temp_c, why)
        self._last = self._times()
        self.triggered = 0
        self.last_reason = ""

    def _pids(self) -> set[int]:
        pids = {os.getpid()}
        for g in getattr(self.core.services.get("power"), "groups", lambda: [])():
            pids |= set(g)
        for p in psutil.process_iter(["name"]):
            if (p.info["name"] or "").lower().startswith(("ollama", "llama")):
                pids.add(p.pid)
        return pids

    def _times(self) -> tuple[float, float, float, float]:
        """(wall clock, Friday+Ollama CPU seconds, system busy seconds, system total seconds)."""
        own = 0.0
        for pid in self._pids():
            try:
                t = psutil.Process(pid).cpu_times()
                own += t.user + t.system
            except psutil.Error:
                pass
        st = psutil.cpu_times()
        total = sum(st)
        return time.perf_counter(), own, total - st.idle, total

    def sample(self) -> tuple[float, float, float | None]:
        now = self._times()
        dt = max(1e-3, now[0] - self._last[0])
        ncpu = psutil.cpu_count() or 1
        mine = max(0.0, 100 * (now[1] - self._last[1]) / dt / ncpu)
        span = now[3] - self._last[3]
        system = 100 * (now[2] - self._last[2]) / span if span > 0 else 0.0
        self._last = now
        return round(mine, 1), round(system, 1), self.temp()

    def hot(self, mine: float, system: float, temp: float | None) -> str:
        lim_f = float(self.core.settings.get("heat.cpu_friday", 70))
        lim_s = float(self.core.settings.get("heat.cpu_system", 90))
        if mine > lim_f:
            return f"Friday and Ollama used {mine:.0f} % CPU"
        if system > lim_s:
            return f"the laptop was at {system:.0f} % CPU"
        if temp is not None and temp >= TEMP_HOT_C:
            return f"the CPU was at {temp:.0f} °C"
        return ""

    def tick(self, reading: tuple[float, float, float | None] | None = None) -> bool:
        """Record one sample; returns True when this sample triggered the cool-down."""
        mine, system, temp = reading if reading is not None else self.sample()
        now = self.clock()
        why = self.hot(mine, system, temp)
        self.samples.append((now, mine, system, temp, why))
        run = [s for s in self.samples if now - s[0] <= WINDOW_S + 1]
        sustained = bool(run) and all(s[4] for s in run) and now - run[0][0] >= WINDOW_S - 1
        if sustained and float(self.core.state.get("heat_until") or 0) <= now:
            self.trigger(why)
            return True
        return False

    def trigger(self, why: str) -> None:
        core, now = self.core, self.clock()
        self.triggered += 1
        self.last_reason = why
        core.state.set("heat_until", now + COOL_S)
        core.audit.log("heat_guard", {"why": why}, "-", "auto", "Eco for 15 minutes; heavy work paused", origin="system")
        srv = core.services.get("ollama_server")
        busy_local = core.current is not None and core.brain_name == "local"
        if srv is not None and not busy_local:
            srv.stop()
        voice = core.services.get("voice")
        engine = getattr(getattr(voice, "speaker", None), "engine", None)
        if engine is not None and hasattr(engine, "unload"):
            try:
                engine.unload()
            except Exception:  # noqa: BLE001
                pass
        core.emit("profile", name="eco")
        core.emit("state")
        last = float(core.state.get("heat_notified") or 0)
        if now - last >= NOTIFY_EVERY_S:
            core.state.set("heat_notified", now)
            core.notify("Friday is cooling down", f"For 2 minutes {why}. Friday switched to Eco for 15 minutes: the "
                        "local model and the natural voice are unloaded, screen memory and background syncs pause.",
                        kind="system")

    def cooling(self) -> bool:
        return float(self.core.state.get("heat_until") or 0) > self.clock()

    def status(self) -> dict:
        last = self.samples[-1] if self.samples else None
        return {"cooling": self.cooling(), "triggered": self.triggered, "last_reason": self.last_reason,
                "friday_cpu": last[1] if last else None, "system_cpu": last[2] if last else None,
                "temp_c": last[3] if last else None}


def _temp() -> float | None:
    from friday.perf import temperature_c
    return temperature_c()


def paused_job(core: "Friday", name: str) -> bool:
    """Background syncs wait while the laptop cools down (friday/jobs.py asks)."""
    return name in HEAVY_JOBS and float(core.state.get("heat_until") or 0) > time.time()


def install(core: "Friday") -> HeatGuard:
    g = HeatGuard(core)
    core.services["heat"] = g
    core.on("tick", lambda **_: g.tick())
    return g
