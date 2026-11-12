"""Memory budget for Friday's own processes (Phase 35).

Every few minutes: add up the private memory of the daemon, the panel and the watchdog. If it's over the budget
(`memory.budget_mb`, default 300, the idle target from the spec), trim caches in order, cheapest to rebuild first,
until it's back under: cached orb frames for other states, the orb's highlight sprites, served UI assets, the font
list, the Whisper model (it reloads on the next push-to-talk), an idle browser, then a garbage-collection pass.
"""
from __future__ import annotations

import gc
import os
from typing import TYPE_CHECKING

import psutil

if TYPE_CHECKING:
    from friday.core import Friday

FRIDAY_MODULES = ("friday", "friday.panel", "friday.watchdog")


def own_processes() -> list[psutil.Process]:
    me = psutil.Process(os.getpid())
    out = [me]
    for p in psutil.process_iter(["name", "cmdline"]):
        try:
            cmd = " ".join(p.info["cmdline"] or [])
            if p.pid != me.pid and "python" in (p.info["name"] or "").lower() and \
                    any(f"-m {m}" in cmd and cmd.rstrip().endswith(m) for m in FRIDAY_MODULES[1:]):
                out.append(p)
        except (psutil.Error, TypeError):
            continue
    return out


def used_mb(procs=None) -> float:
    total = 0.0
    for p in procs if procs is not None else own_processes():
        try:
            mi = p.memory_info()
            total += getattr(mi, "private", mi.rss) / 2 ** 20
        except psutil.Error:
            continue
    return total


def trims(core: "Friday") -> list[tuple[str, callable]]:
    def orb_frames():
        from friday import orb_art
        orb_art._base_loop.cache_clear()          # the current state reloads from the disk cache
    def orb_sprites():
        orb = core.services.get("orb")
        if orb is not None:
            orb._hl_cache.clear()
    def ui_assets():
        from friday import ui_assets as ua
        ua._cache.clear()
    def fonts():
        from friday.webapi import design
        design._fonts.clear()
    def whisper():
        v = core.services.get("voice")
        if v is not None and hasattr(v, "unload") and not getattr(v, "recording", False):
            v.unload()
    def kokoro():
        v = core.services.get("voice")
        sp = getattr(v, "speaker", None)
        if sp is not None and not sp.speaking:
            sp.engine.unload()
    def browser():
        b = core.services.get("browser")
        if b is not None and core.current is None and not core.handoff_info:
            b.close()
    return [("orb frame cache", orb_frames), ("orb highlight sprites", orb_sprites), ("panel asset cache", ui_assets),
            ("font list", fonts), ("speech model", whisper), ("voice model", kokoro), ("idle browser", browser), ("garbage collection", gc.collect)]


def check(core: "Friday", measure=used_mb) -> list[str]:
    """Trims caches while Friday is over its memory budget; returns what was trimmed."""
    budget = float(core.settings.get("memory.budget_mb", 300) or 300)
    if measure() <= budget:
        return []
    done = []
    for name, fn in trims(core):
        try:
            fn()
            done.append(name)
        except Exception:  # noqa: BLE001 — trimming is best-effort
            continue
        if measure() <= budget:
            break
    core.audit.log("memory_trim", {"budget_mb": budget}, "-", "auto", ", ".join(done), origin="system")
    return done
