"""Panel window controls (Phase 32), used by the panel process only: maximise to the monitor's work area (the taskbar
stays visible), restore to the previous size and position, F11 full screen, native edge resizing for the frameless
window, and the size/position remembered per monitor (saved as the `panel.geometry` pref through the local API).
"""
from __future__ import annotations

import ctypes
import json
import urllib.request
from ctypes import wintypes

user32 = ctypes.windll.user32
WM_NCLBUTTONDOWN = 0xA1
HIT = {"l": 10, "r": 11, "t": 12, "tl": 13, "tr": 14, "b": 15, "bl": 16, "br": 17}   # HTLEFT ... HTBOTTOMRIGHT
GWL_STYLE, WS_MAXIMIZEBOX, WS_MINIMIZEBOX = -16, 0x10000, 0x20000


class _MI(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD)]


def monitor(hwnd) -> tuple[tuple, tuple, str]:
    """(work area, full monitor rect, monitor id) for the monitor the window is on."""
    mi = _MI(cbSize=ctypes.sizeof(_MI))
    user32.MonitorFromWindow.restype = wintypes.HANDLE
    mon = user32.MonitorFromWindow(wintypes.HWND(hwnd), 2)
    user32.GetMonitorInfoW(mon, ctypes.byref(mi))
    w, m = mi.rcWork, mi.rcMonitor
    return (w.left, w.top, w.right, w.bottom), (m.left, m.top, m.right, m.bottom), f"{m.left},{m.top},{m.right},{m.bottom}"


def rect(hwnd) -> tuple[int, int, int, int]:
    r = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def place(hwnd, r) -> None:
    user32.SetWindowPos(wintypes.HWND(hwnd), 0, int(r[0]), int(r[1]), int(r[2] - r[0]), int(r[3] - r[1]), 0x0004 | 0x0010)


def clamp(r, work, min_w: int = 360, min_h: int = 140) -> tuple:
    """Keep a saved rectangle usable on the current work area."""
    wl, wt, wr, wb = work
    w, h = max(min_w, min(r[2] - r[0], wr - wl)), max(min_h, min(r[3] - r[1], wb - wt))
    x, y = max(wl, min(r[0], wr - w)), max(wt, min(r[1], wb - h))
    return x, y, x + w, y + h


class WindowCtl:
    def __init__(self, hwnd_fn, port: int, token: str, geometry: dict | None = None):
        self.hwnd_fn, self.port, self.token = hwnd_fn, port, token
        self.geometry = dict(geometry or {})
        self.prev: tuple | None = None
        self.maxed = self.full = False

    def hwnd(self) -> int:
        return int(self.hwnd_fn())

    def allow_snap_keys(self) -> None:
        """Lets Windows' own Win+Up / Win+Down reach the frameless window (converted to work-area maximise)."""
        h = wintypes.HWND(self.hwnd())
        user32.SetWindowLongW(h, GWL_STYLE, user32.GetWindowLongW(h, GWL_STYLE) | WS_MAXIMIZEBOX | WS_MINIMIZEBOX)

    def maximize(self) -> dict:
        h = self.hwnd()
        if not (self.maxed or self.full):
            self.prev = rect(h)
        work, _, _ = monitor(h)
        place(h, work)
        self.maxed, self.full = True, False
        return self.state()

    def restore(self) -> dict:
        h = self.hwnd()
        if self.prev:
            work, _, _ = monitor(h)
            place(h, clamp(self.prev, work))
        self.maxed = self.full = False
        return self.state()

    def toggle(self) -> dict:
        return self.restore() if (self.maxed or self.full) else self.maximize()

    def fullscreen(self, on: bool | None = None) -> dict:
        h = self.hwnd()
        on = (not self.full) if on is None else on
        if on:
            if not (self.maxed or self.full):
                self.prev = rect(h)
            _, mon, _ = monitor(h)
            place(h, mon)
            self.full, self.maxed = True, False
            return self.state()
        return self.restore()

    def start_resize(self, edge: str) -> None:
        if edge in HIT and not (self.maxed or self.full):
            user32.ReleaseCapture()
            user32.SendMessageW(wintypes.HWND(self.hwnd()), WM_NCLBUTTONDOWN, HIT[edge], 0)

    def state(self) -> dict:
        return {"maxed": self.maxed, "full": self.full}

    # ---- remembered per monitor -------------------------------------------------------------------------------
    def saved_for_current(self) -> tuple | None:
        h = self.hwnd()
        work, _, mid = monitor(h)
        r = self.geometry.get(mid)
        return clamp(r, work) if r and len(r) == 4 else None

    def remember(self) -> None:
        """Called after the user moves or resizes the (normal-size) panel."""
        if self.maxed or self.full:
            return
        h = self.hwnd()
        _, _, mid = monitor(h)
        self.geometry[mid] = list(rect(h))
        body = json.dumps({"key": "panel.geometry", "value": self.geometry}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/prefs", data=body,
                                     headers={"X-Friday-Token": self.token, "Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=3).close()
        except OSError:
            pass
