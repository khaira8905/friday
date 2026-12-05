"""Phase 48: who in Friday uses CPU, RAM and wake-ups (`python -m friday.doctor --perf`).

Components are found by command line (Friday's own processes only): the daemon (orb, hotkeys, voice, Kokoro and
Whisper all live in it), the watchdog, the panel and its WebView2 helpers, the MCP bridge, the Amizone native host,
Friday's automation Chrome, and Ollama (server + model runners). Inside the daemon, CPU is split per thread using
run/threads.json (native thread id -> name, written by the daemon), so the orb, the inbox listener, the dictation
key watcher and so on can be told apart.

CPU % is of the whole machine (like Task Manager); "wake/s" is context switches per second (each one is the
process waking a CPU), a proxy for how often a component stops the CPU from sleeping. RAM is private bytes.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import psutil

MODULES = {"friday": "daemon", "friday.watchdog": "watchdog", "friday.panel": "panel", "friday.mcp_server": "mcp bridge",
           "friday.amizone.native_host": "extension host"}
ADVICE = {
    "daemon:friday-orb": "Turn on the still orb (Settings > General > Orb) or switch to the Eco profile.",
    "daemon:friday-keywatch": "Turn dictation off if you don't use it (Settings > General > Dictation).",
    "daemon:friday-screenmem": "Turn screen memory off, or read the window less often.",
    "daemon:friday-wake": "Turn the wake word off, or use the Eco profile (it disables it).",
    "panel": "Close the panel when you're done (Esc); use Quick Ask (Alt+Space) for short questions.",
    "ollama": "Use Claude, or Local: eco with the Eco profile (2 threads); local models unload after 60 s idle.",
    "browser": "Friday's Chrome closes after 5 idle minutes; press the kill switch to close it now.",
    "daemon": "Switch to the Eco profile (tray > Power profile) and check which daemon thread is busy below.",
}


def _module(cmd: list[str]) -> str:
    for i, a in enumerate(cmd[:-1]):
        if a == "-m":
            return cmd[i + 1]
    return ""


def classify(p: psutil.Process, info: dict, root: Path) -> str:
    """The Friday component a process belongs to, or '' if it isn't Friday's."""
    name = (info.get("name") or "").lower()
    cmd = info.get("cmdline") or []
    joined = " ".join(cmd).lower()
    if name.startswith("python"):
        mod = _module(cmd)
        if mod in MODULES:
            try:
                if Path(p.cwd()).resolve() != root.resolve() and str(root).lower() not in joined:
                    return ""
            except (psutil.Error, OSError):
                return ""
            return MODULES[mod]
        if "keep_awake.py" in joined:
            return "keep-awake (guardian)"
        return ""
    if name == "msedgewebview2.exe" and "panel-webview" in joined:
        return "panel"
    if name == "chrome.exe" and "friday\\chrome-profile" in joined:
        return "browser"
    if name.startswith("ollama") or name.startswith("llama"):
        return "ollama"
    return ""


def processes(root: Path) -> dict[str, list[psutil.Process]]:
    out: dict[str, list[psutil.Process]] = {}
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            comp = classify(p, p.info, root)
        except (psutil.Error, OSError):
            continue
        if comp:
            out.setdefault(comp, []).append(p)
    return out


def _snap(p: psutil.Process) -> tuple[float, int] | None:
    try:
        t = p.cpu_times()
        return t.user + t.system, p.num_ctx_switches().voluntary
    except psutil.Error:
        return None


def write_threads(run_dir: Path) -> None:
    """Daemon side: native thread id -> thread name, so the doctor can split the daemon's CPU per thread."""
    names = {str(t.native_id): t.name for t in threading.enumerate() if t.native_id}
    try:
        (Path(run_dir) / "threads.json").write_text(json.dumps({"pid": os.getpid(), "threads": names}), encoding="utf-8")
    except OSError:
        pass


def _thread_times(pid: int) -> dict[int, float]:
    try:
        return {t.id: t.user_time + t.system_time for t in psutil.Process(pid).threads()}
    except psutil.Error:
        return {}


def sample(root: Path, run_dir: Path | None = None, seconds: float = 60.0) -> dict:
    """Measure every Friday component for `seconds`. Returns {"rows": [...], "threads": [...], "system_cpu": %}."""
    ncpu = psutil.cpu_count() or 1
    procs = processes(root)
    before = {c: {p.pid: _snap(p) for p in ps} for c, ps in procs.items()}
    tmap, dpid = {}, None
    if run_dir is not None:
        try:
            d = json.loads((Path(run_dir) / "threads.json").read_text(encoding="utf-8"))
            dpid, tmap = int(d["pid"]), {int(k): v for k, v in d["threads"].items()}
        except (OSError, ValueError, KeyError):
            pass
    th0 = _thread_times(dpid) if dpid else {}
    psutil.cpu_percent(None)
    t0 = time.perf_counter()
    time.sleep(seconds)
    dt = time.perf_counter() - t0
    system = psutil.cpu_percent(None)
    rows = []
    for comp, ps in procs.items():
        cpu = wake = ram = 0.0
        n = 0
        for p in ps:
            a, b = before[comp].get(p.pid), _snap(p)
            if a and b:
                cpu += max(0.0, b[0] - a[0])
                wake += max(0, b[1] - a[1])          # threads that exit take their count with them
            try:
                ram += p.memory_info().private
                n += 1
            except psutil.Error:
                pass
        rows.append({"component": comp, "procs": n, "cpu": round(100 * cpu / dt / ncpu, 2),
                     "cpu_core": round(100 * cpu / dt, 1), "wake_s": round(wake / dt, 1), "ram_mb": round(ram / 2 ** 20, 1)})
    rows.sort(key=lambda r: -r["cpu"])
    threads = []
    if dpid:
        th1 = _thread_times(dpid)
        for tid, t in th1.items():
            used = t - th0.get(tid, t)
            if used > 0.0005 or tid in tmap:
                threads.append({"thread": tmap.get(tid, f"native {tid}"), "cpu": round(100 * used / dt / ncpu, 3)})
        threads.sort(key=lambda r: -r["cpu"])
    return {"rows": rows, "threads": threads[:12], "system_cpu": system, "seconds": round(dt, 1)}


def worst(result: dict) -> tuple[str, str]:
    """The heaviest component (or daemon thread) and what to do about it."""
    rows = [r for r in result["rows"] if r["component"] != "keep-awake (guardian)"]
    if not rows or rows[0]["cpu"] < 0.05:
        return "nothing", "Friday is quiet: under 0.05 % CPU in total."
    top = rows[0]
    name = top["component"]
    if name == "daemon" and result["threads"] and result["threads"][0]["cpu"] > top["cpu"] / 2:
        key = "daemon:" + result["threads"][0]["thread"]
        if key in ADVICE:
            return f"daemon ({result['threads'][0]['thread']})", ADVICE[key]
    return name, ADVICE.get(name, "Nothing specific; it is the busiest part right now.")


def temperature_c() -> float | None:
    """CPU zone temperature from Windows' performance counters (no admin needed), or None if not readable."""
    try:
        import win32pdh
        q = win32pdh.OpenQuery()
        try:
            paths = win32pdh.ExpandCounterPath(r"\Thermal Zone Information(*)\Temperature")
            hs = [win32pdh.AddEnglishCounter(q, p) for p in paths[:4]]
            win32pdh.CollectQueryData(q)
            vals = [win32pdh.GetFormattedCounterValue(h, win32pdh.PDH_FMT_DOUBLE)[1] for h in hs]
        finally:
            win32pdh.CloseQuery(q)
        vals = [v - 273.15 if v > 200 else v for v in vals if v > 0]      # the counter is in kelvin
        return round(max(vals), 1) if vals else None
    except Exception:  # noqa: BLE001 — not available on every PC
        return None


def report(result: dict) -> str:
    lines = [f"{'component':<24}{'procs':>6}{'CPU %':>8}{'1-core %':>10}{'wake/s':>8}{'RAM MB':>9}"]
    for r in result["rows"]:
        lines.append(f"{r['component']:<24}{r['procs']:>6}{r['cpu']:>8.2f}{r['cpu_core']:>10.1f}{r['wake_s']:>8.1f}"
                     f"{r['ram_mb']:>9.1f}")
    if not result["rows"]:
        lines.append("(no Friday process found: is Friday running?)")
    if result["threads"]:
        lines.append("\ndaemon threads (CPU % of the machine):")
        lines += [f"  {t['thread']:<30}{t['cpu']:>8.3f}" for t in result["threads"]]
    who, fix = worst(result)
    temp = temperature_c()
    lines.append(f"\nWhole system: {result['system_cpu']:.0f} % CPU over {result['seconds']:.0f} s"
                 + (f"; CPU zone {temp:.0f} °C" if temp is not None else "; temperature not readable without admin"))
    lines.append(f"Worst offender: {who}. Suggested fix: {fix}")
    return "\n".join(lines)
