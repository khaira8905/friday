"""Single instance for the daemon and the panel (2026-11-06, the "many panel windows" bug).

- Named mutexes (Local\\ = this Windows session): FridayDaemon for the daemon, FridayPanel for the panel process.
  Windows releases a mutex when its process dies, so a crash never leaves a stale lock behind.
- A second `pythonw -m friday` (shortcut, Task Scheduler, start.bat) doesn't start another Friday: it writes an
  open request to run/open-request.json and sets the FridayOpen event; the running daemon brings its panel forward
  (and switches to the requested tab) and the second process exits.
- focus(hwnd): restore if minimised (a maximised window stays maximised), bring to front, flash the taskbar button
  if Windows refuses to hand over the foreground.
- Stray processes from earlier runs: Friday's own panel processes and the WebView2 processes started for them
  (matched by command line: `-m friday.panel` run from this folder, or a WebView2 whose --user-data-dir is Friday's
  panel-webview folder). Nothing else is ever touched.
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import threading
import time
from ctypes import wintypes
from pathlib import Path

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
u32 = ctypes.WinDLL("user32", use_last_error=True)
k32.CreateMutexW.restype = wintypes.HANDLE
k32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
k32.CreateEventW.restype = wintypes.HANDLE
k32.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
k32.OpenEventW.restype = wintypes.HANDLE
k32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
k32.SetEvent.argtypes = [wintypes.HANDLE]
k32.CloseHandle.argtypes = [wintypes.HANDLE]
k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
k32.WaitForSingleObject.restype = wintypes.DWORD

_TAG = os.environ.get("FRIDAY_INSTANCE_TAG", "")[:40]      # tests use their own names, never the real Friday's
DAEMON, PANEL, OPEN_EVENT = (f"Local\\Friday{n}{_TAG}" for n in ("Daemon", "Panel", "Open"))
ERROR_ALREADY_EXISTS, EVENT_MODIFY_STATE, WAIT_OBJECT_0 = 183, 0x0002, 0
TAB_RX = re.compile(r"^[a-z][a-z0-9_-]{0,23}$")
REQUEST_FILE = "open-request.json"
_held: dict[str, int] = {}          # name -> handle, kept for the life of the process


def claim(name: str) -> bool:
    """True if this process now owns the named mutex; False if another process holds it."""
    if name in _held:
        return True
    h = k32.CreateMutexW(None, False, name)
    err = ctypes.get_last_error()
    if not h:
        raise OSError(f"CreateMutexW({name}) failed: {err}")
    if err == ERROR_ALREADY_EXISTS:
        k32.CloseHandle(h)
        return False
    _held[name] = h
    return True


def release(name: str) -> None:
    h = _held.pop(name, None)
    if h:
        k32.CloseHandle(h)


def held_elsewhere(name: str) -> bool:
    """Is the mutex owned by some other process right now? (Doesn't keep it.)"""
    if name in _held:
        return False
    h = k32.CreateMutexW(None, False, name)
    err = ctypes.get_last_error()
    if h:
        k32.CloseHandle(h)
    return err == ERROR_ALREADY_EXISTS


def clean_tab(tab) -> str:
    tab = str(tab or "").strip().lower()
    return tab if TAB_RX.match(tab) else ""


# ---- a second start asks the running daemon to open its panel ------------------------------------------------
def signal_open(run_dir: Path, tab: str = "") -> bool:
    """Called by a second `python -m friday`: True if a running daemon was told to show its panel."""
    try:
        (Path(run_dir) / REQUEST_FILE).write_text(json.dumps({"tab": clean_tab(tab), "t": time.time()}),
                                                  encoding="utf-8")
    except OSError:
        pass
    h = k32.OpenEventW(EVENT_MODIFY_STATE, False, OPEN_EVENT)
    if not h:
        return False
    try:
        return bool(k32.SetEvent(h))
    finally:
        k32.CloseHandle(h)


def read_request(run_dir: Path, max_age: float = 30.0) -> str:
    """The tab a second start asked for (or ""); the file is removed once read. Old requests are ignored."""
    p = Path(run_dir) / REQUEST_FILE
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        p.unlink()
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict) or time.time() - float(data.get("t") or 0) > max_age:
        return ""
    return clean_tab(data.get("tab"))


def listen(run_dir: Path, on_open, stop: threading.Event) -> threading.Thread:
    """Daemon side: call on_open(tab) each time another start sets the FridayOpen event."""
    h = k32.CreateEventW(None, False, False, OPEN_EVENT)       # auto-reset

    def loop() -> None:
        while not stop.is_set():
            if k32.WaitForSingleObject(h, 500) == WAIT_OBJECT_0:
                try:
                    on_open(read_request(run_dir))
                except Exception:  # noqa: BLE001 — a failed open must never stop the listener
                    pass
        k32.CloseHandle(h)

    t = threading.Thread(target=loop, daemon=True, name="friday-open-listener")
    t.start()
    return t


# ---- bring a window forward ----------------------------------------------------------------------------------
class FLASHWINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("hwnd", wintypes.HWND), ("dwFlags", wintypes.DWORD),
                ("uCount", wintypes.UINT), ("dwTimeout", wintypes.DWORD)]


SW_RESTORE, SW_SHOW, FLASHW_ALL, FLASHW_TIMERNOFG, ASFW_ANY = 9, 5, 3, 12, 0xFFFFFFFF


def window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD()
    u32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    return pid.value


_ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def find_window(title: str, pids: set[int]) -> int:
    """The top-level window with this exact title owned by one of `pids` (0 if none). Never another app's window."""
    found = []
    buf = ctypes.create_unicode_buffer(256)

    def cb(hwnd, _):
        if window_pid(hwnd) in pids:
            u32.GetWindowTextW(hwnd, buf, 256)
            if buf.value == title:
                found.append(int(hwnd))
                return False
        return True

    u32.EnumWindows(_ENUM(cb), 0)
    return found[0] if found else 0


def focus(hwnd: int) -> str:
    """Restore (if minimised) and bring forward. Returns "focused", "flashed" or "gone"."""
    h = wintypes.HWND(hwnd)
    if not hwnd or not u32.IsWindow(h):
        return "gone"
    u32.ShowWindow(h, SW_RESTORE if u32.IsIconic(h) else SW_SHOW)   # SW_RESTORE would un-maximise a normal window
    u32.AllowSetForegroundWindow(ASFW_ANY)
    u32.BringWindowToTop(h)
    u32.SetForegroundWindow(h)
    if u32.GetForegroundWindow() == hwnd:
        return "focused"
    fi = FLASHWINFO(ctypes.sizeof(FLASHWINFO), h, FLASHW_ALL | FLASHW_TIMERNOFG, 3, 0)
    u32.FlashWindowEx(ctypes.byref(fi))
    return "flashed"


# ---- stray panel / WebView2 processes from earlier runs -------------------------------------------------------
def _norm(p) -> str:
    return os.path.normcase(os.path.abspath(str(p))).rstrip("\\/")


def is_friday_panel(cmdline: list[str], cwd: str, exe: str, root: Path) -> bool:
    """`-m friday.panel` started from Friday's folder (the venv launcher or the interpreter it runs)."""
    joined = " ".join(cmdline or [])
    if not re.search(r"(^|\s)-m\s+friday\.panel(\s|$)", joined):
        return False
    r = _norm(root)
    return _norm(cwd or "") == r or _norm(exe or "").startswith(r + os.sep)


def is_friday_webview(cmdline: list[str], webview_dir: Path) -> bool:
    joined = os.path.normcase(" ".join(cmdline or []))
    return "msedgewebview2" in joined and ("--user-data-dir=" + _norm(webview_dir)) in joined.replace('"', "")


def strays(root: Path, webview_dir: Path, keep: set[int] | frozenset = frozenset()) -> list:
    """Friday's panel processes (and their WebView2 helpers) that aren't in `keep` or its children."""
    import psutil
    keep_all = set(keep)
    for pid in list(keep):
        try:
            keep_all |= {c.pid for c in psutil.Process(pid).children(recursive=True)}
        except psutil.Error:
            pass
    found = []
    for p in psutil.process_iter(["pid", "name", "cmdline", "exe"]):
        if p.info["pid"] in keep_all or p.info["pid"] == os.getpid():
            continue
        name, cmd = (p.info["name"] or "").lower(), p.info["cmdline"] or []
        try:
            if name.startswith("python") and is_friday_panel(cmd, p.cwd(), p.info["exe"] or "", root):
                found.append(p)
            elif name == "msedgewebview2.exe" and is_friday_webview(cmd, webview_dir):
                found.append(p)
        except psutil.Error:
            continue
    return found


def cleanup_strays(root: Path, webview_dir: Path, keep: set[int] | frozenset = frozenset()) -> int:
    import psutil
    procs = strays(root, webview_dir, keep)
    for p in procs:
        try:
            p.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(procs, timeout=3)
    return len(procs)
