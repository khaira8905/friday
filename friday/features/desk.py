"""Clipboard history, local OCR, weather, daily briefing and the system monitor (Phase 24).

Clipboard: last 50 text items, never anything a password manager marks private (Windows clipboard formats
"ExcludeClipboardContentFromMonitorProcessing" / "CanIncludeInClipboardHistory" = 0) and never secret-looking text.
Kept in memory and, encrypted with DPAPI, in data/clipboard.bin. OCR uses the built-in Windows OCR (no network).
Weather: Open-Meteo (free, no key), never fetched in Offline mode.
"""
from __future__ import annotations

import ctypes
import os
import json
import subprocess
import threading
import time
import urllib.request
from typing import TYPE_CHECKING

import psutil

if TYPE_CHECKING:
    from friday.core import Friday

user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
CF_UNICODETEXT = 13
CREATE_NO_WINDOW = 0x08000000
LUCKNOW = (26.85, 80.95)
MAX_CLIPS = 50


class Clipboard:
    def __init__(self, core: "Friday"):
        self.core = core
        self.items: list[dict] = []
        self._seq = 0
        self._private_fmts = [user32.RegisterClipboardFormatW(n) for n in (
            "ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory", "Clipboard Viewer Ignore")]
        try:
            from friday.secure import load_json
            self.items = load_json(core.paths.data / "clipboard.bin") or []
        except Exception:  # noqa: BLE001
            self.items = []

    def _read_text(self) -> str | None:
        if not user32.OpenClipboard(None):
            return None
        try:
            if any(user32.IsClipboardFormatAvailable(f) for f in self._private_fmts if f):
                return None                                   # a password manager asked not to be recorded
            kernel32.GlobalLock.restype = ctypes.c_void_p
            user32.GetClipboardData.restype = ctypes.c_void_p
            h = user32.GetClipboardData(CF_UNICODETEXT)
            if not h:
                return None
            p = kernel32.GlobalLock(ctypes.c_void_p(h))
            try:
                return ctypes.wstring_at(p) if p else None
            finally:
                kernel32.GlobalUnlock(ctypes.c_void_p(h))
        finally:
            user32.CloseClipboard()

    def poll(self) -> bool:
        seq = user32.GetClipboardSequenceNumber()
        if seq == self._seq:
            return False
        self._seq = seq
        text = self._read_text()
        return self.add(text) if text else False

    def add(self, text: str) -> bool:
        from friday.memory import looks_secret
        text = text.strip()
        if not text or len(text) > 5000 or looks_secret(text):
            return False
        self.items = [i for i in self.items if i["text"] != text]
        self.items.insert(0, {"text": text, "time": time.time()})
        del self.items[MAX_CLIPS:]
        self._save()
        return True

    def clear(self) -> None:
        self.items = []
        self._save()

    def _save(self) -> None:
        from friday.secure import save_json
        save_json(self.core.paths.data / "clipboard.bin", self.items)

    def search(self, q: str = "") -> list[dict]:
        q = q.lower()
        return [i for i in self.items if q in i["text"].lower()][:MAX_CLIPS]


OCR_PS = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) { $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(); $t.Result }
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{path}')) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$result.Lines | ForEach-Object { $_.Text }
"""


def ocr(path: str) -> str:
    """Text in an image via the built-in Windows OCR engine (local; no network)."""
    import tempfile
    script = OCR_PS.replace("{path}", str(path).replace("'", "''"))
    with tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False, encoding="utf-8") as f:
        f.write(script)                     # -File works where a long -Command with WinRT awaits hangs
    try:
        out = subprocess.run(["powershell", "-MTA", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                              "-File", f.name], capture_output=True, stdin=subprocess.DEVNULL, timeout=60,
                             creationflags=CREATE_NO_WINDOW)
    finally:
        os.unlink(f.name)
    if out.returncode != 0:
        raise RuntimeError((out.stderr.decode("utf-8", "replace") or "Windows OCR failed").strip()[-300:])
    return out.stdout.decode("utf-8", "replace").strip()


_weather: dict = {"at": 0.0, "data": None}


def weather(core: "Friday") -> dict | None:
    """Current weather (Open-Meteo, cached 15 min). None in Offline mode or when unreachable."""
    from friday.modes import offline
    if offline(core):
        return None
    if _weather["data"] and time.time() - _weather["at"] < 900:
        return _weather["data"]
    lat, lon = core.settings.get("weather.lat", LUCKNOW[0]), core.settings.get("weather.lon", LUCKNOW[1])
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
           "&current=temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m"
           "&daily=temperature_2m_max,temperature_2m_min&timezone=auto&forecast_days=1")
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            d = json.loads(r.read())
        cur, day = d.get("current", {}), d.get("daily", {})
        _weather.update(at=time.time(), data={
            "place": core.settings.get("weather.place", "Lucknow"), "temp": cur.get("temperature_2m"),
            "feels": cur.get("apparent_temperature"), "humidity": cur.get("relative_humidity_2m"),
            "wind": cur.get("wind_speed_10m"), "code": cur.get("weather_code"),
            "max": (day.get("temperature_2m_max") or [None])[0], "min": (day.get("temperature_2m_min") or [None])[0]})
    except (OSError, ValueError):
        return _weather["data"]
    return _weather["data"]


SERVICE_HOSTS = {"AppXSvc": "AppXSvc, the Store-app installer service"}


def _service_pids() -> dict[int, str]:
    """svchost.exe pids that host a service worth naming (AppXSvc runs inside svchost.exe)."""
    out = {}
    for svc, label in SERVICE_HOSTS.items():
        try:
            pid = psutil.win_service_get(svc).pid()
            if pid:
                out[pid] = label
        except (psutil.Error, AttributeError, OSError):
            continue
    return out


_HEAVY = {"t": 0.0, "rows": [], "busy": False}


def heavy_processes(n: int = 3, max_age: float = 60.0) -> list[dict]:
    """Cached for the panel (Round 9b): reading every process's memory takes ~5 s on this laptop (protected processes
    need a slow fallback), so the Home tab gets the last list at once and a refresh runs in the background."""
    import threading
    import time as _t
    if _t.time() - _HEAVY["t"] > max_age and not _HEAVY["busy"]:
        _HEAVY["busy"] = True

        def work():
            try:
                _HEAVY["rows"], _HEAVY["t"] = _heavy_now(10), _t.time()
            finally:
                _HEAVY["busy"] = False
        threading.Thread(target=work, daemon=True, name="friday-heavy").start()
    return _HEAVY["rows"][:n]


def _heavy_now(n: int = 3) -> list[dict]:
    """Heaviest apps by private memory, one line per app (all Chrome processes together, etc.). A svchost.exe that
    hosts a named service (AppXSvc) is listed on its own as 'svchost.exe (AppXSvc ...)'."""
    named = _service_pids()
    merged: dict[str, int] = {}
    for p in psutil.process_iter(["name", "memory_info", "pid"]):
        try:
            mi = p.info["memory_info"]
            mb = round(getattr(mi, "private", mi.rss) / 2 ** 20)
            name = p.info["name"]
            if p.info["pid"] in named:
                name = f"{name} ({named[p.info['pid']]})"
        except (psutil.Error, AttributeError, TypeError):
            continue
        merged[name] = merged.get(name, 0) + mb
    return [{"name": k, "mb": v} for k, v in sorted(merged.items(), key=lambda kv: -kv[1])[:n]]


RAM_LOW, RAM_RECOVERED, RAM_GAP = 0.10, 0.13, 30 * 60


def system_warnings(core: "Friday", state: dict, now: float | None = None) -> list[str]:
    """Low RAM or low battery (<15 %, not charging), each once per episode.

    RAM (round 7): a warning only when free RAM drops below 10 % *after recovering above 13 %* (so hovering around
    the line doesn't repeat it), at most once every 30 minutes (remembered across restarts), and as ONE message
    naming the heaviest apps, including AppXSvc by name when it's the svchost.exe eating the memory."""
    import time as _time
    now = now or _time.time()
    msgs = []
    vm = psutil.virtual_memory()
    free = vm.available / vm.total
    if free >= RAM_RECOVERED:
        state["ram"] = False
    elif free < RAM_LOW and not state.get("ram"):
        state["ram"] = True                          # in an episode until it recovers above 13 %
        if now - float(core.state.get("ram_warned_at") or 0) >= RAM_GAP:
            core.state.set("ram_warned_at", now)
            heavy = _heavy_now(3)                    # the warning runs on the tick: fresh numbers
            top = ", ".join(f"{p['name']} {p['mb'] / 1024:.1f} GB" if p["mb"] >= 1024 else f"{p['name']} {p['mb']} MB"
                            for p in heavy)
            cause = next((p["name"] for p in heavy if "AppXSvc" in p["name"]), "")
            hint = (" AppXSvc runs inside svchost.exe; restarting it (admin: Restart-Service AppXSvc -Force) or a "
                    "reboot usually frees that memory." if cause else " You can close one from the Home tab "
                    "(Friday asks first).")
            msgs.append(f"RAM is low ({vm.available / 2 ** 30:.1f} GB free). Heaviest: {top}.{hint}")
    bat = psutil.sensors_battery()
    low_bat = bool(bat and bat.percent < 15 and not bat.power_plugged)
    if low_bat and not state.get("battery"):
        msgs.append(f"Battery is at {bat.percent:.0f}% and not charging.")
    state["battery"] = low_bat
    for m in msgs:
        core.system_note("Friday", m, important=True, kind="system")
    return msgs


def briefing(core: "Friday") -> str:
    """The daily briefing: weather, today's schedules, unread mail per account, pending approvals."""
    from datetime import datetime
    parts = [datetime.now().strftime("Good morning. It's %A %d %B.")]
    w = weather(core)
    if w and w.get("temp") is not None:
        parts.append(f"{w['place']}: {w['temp']:.0f}°C now (feels {w['feels']:.0f}°C), today {w['min']:.0f}–{w['max']:.0f}°C.")
    sch = [s for s in core.schedules.load() if s.get("enabled", True)]
    if sch:
        parts.append("Schedules: " + "; ".join(f"{s['name']} ({s['when']})" for s in sch[:5]) + ".")
    try:
        from friday.gmail import accounts
        for label in accounts.labels(core):
            info = accounts.client(core, label).label_info("INBOX")
            parts.append(f"{label} mail: {info.get('messagesUnread', '?')} unread.")
    except Exception:  # noqa: BLE001 — mail is optional in the briefing
        pass
    pend = len(core.broker.list())
    if pend:
        parts.append(f"{pend} action(s) waiting for your approval.")
    parts.append("For Amizone, say 'check Amizone' (it also syncs by itself every few hours).")
    return " ".join(parts)


def start_watchers(core: "Friday") -> None:
    clip = core.services.setdefault("clipboard", Clipboard(core))

    def loop():
        while True:
            try:
                clip.poll()
            except Exception:  # noqa: BLE001 — the clipboard can be busy; try again next time
                pass
            time.sleep(1.5)
    threading.Thread(target=loop, daemon=True, name="friday-clipboard").start()
