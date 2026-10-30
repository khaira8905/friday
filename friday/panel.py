"""The chat panel: a separate, short-lived WebView2 process opened from the orb.

The daemon starts  pythonw -m friday.panel  and writes one JSON line to stdin:
    {"port": 51234, "token": "...", "orb": [left, top, right, bottom]}   (orb rect in physical pixels)
The panel closes when the user collapses it, or after 10 idle minutes in the background with nothing
pending, so WebView2's memory is only used while the panel is actually in use.
"""
from __future__ import annotations

import ctypes
import json
import sys
import threading
import time
import urllib.request
from ctypes import wintypes

import webview

PANEL_W, PANEL_H = 400, 640
IDLE_CLOSE_S = 600
user32 = ctypes.windll.user32


class _JsApi:
    def __init__(self, panel: "Panel"):
        self._panel = panel

    def collapse(self) -> None:
        self._panel.close()

    def expand(self) -> None:  # the page is always in panel mode here
        pass


class Panel:
    def __init__(self, cfg: dict):
        self.port, self.token = cfg["port"], cfg["token"]
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        scale = user32.GetDpiForSystem() / 96 or 1.0
        area = wintypes.RECT()
        user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)
        left, top, right, bottom = cfg.get("orb") or (area.right, area.bottom, area.right, area.bottom)
        # Logical coordinates: the panel's bottom-right corner sits at the orb, kept on screen.
        x = min(right / scale, area.right / scale - 8) - PANEL_W
        y = min(bottom / scale, area.bottom / scale - 8) - PANEL_H
        x, y = max(area.left / scale + 8, x), max(area.top / scale + 8, y)
        self.window = webview.create_window(
            "Friday panel", f"http://127.0.0.1:{self.port}/ui?t={self.token}&mode=panel",
            width=PANEL_W, height=PANEL_H, x=int(x), y=int(y), min_size=(320, 420),
            frameless=True, on_top=True, easy_drag=False, resizable=True, background_color="#14161c",
            js_api=_JsApi(self))
        self.orb = cfg.get("orb")
        self.area = area
        self.window.events.shown += self._place
        self.last_active = time.time()

    def _place(self) -> None:
        """Put the panel just left of the orb, bottoms aligned, in physical pixels (pywebview's x/y drift with DPI)."""
        if not self.orb:
            return
        try:
            hwnd = int(self.window.native.Handle.ToInt64())
        except Exception:  # noqa: BLE001
            return
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        w, h = r.right - r.left, r.bottom - r.top
        x = max(self.area.left + 8, min(self.orb[0] - 8, self.area.right - 8) - w)
        y = max(self.area.top + 8, min(self.orb[3], self.area.bottom - 8) - h)
        user32.SetWindowPos(hwnd, 0, x, y, 0, 0, 0x0001 | 0x0004 | 0x0010)  # NOSIZE | NOZORDER | NOACTIVATE

    def close(self) -> None:
        try:
            self.window.destroy()
        except Exception:  # noqa: BLE001
            pass

    def _pending_count(self) -> int:
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/state",
                                     headers={"X-Friday-Token": self.token})
        try:
            with urllib.request.urlopen(req, timeout=3) as r:
                s = json.loads(r.read())
            return len(s.get("pending") or []) + (1 if s.get("handoff") else 0)
        except Exception:  # noqa: BLE001 — daemon gone: close
            return -1

    def _idle_watch(self) -> None:
        while True:
            time.sleep(15)
            try:
                hwnd = int(self.window.native.Handle.ToInt64())
            except Exception:  # noqa: BLE001
                continue
            pending = self._pending_count()
            if pending < 0:
                return self.close()
            if user32.GetForegroundWindow() == hwnd or pending > 0:
                self.last_active = time.time()
            elif time.time() - self.last_active > IDLE_CLOSE_S:
                return self.close()

    def run(self) -> None:
        threading.Thread(target=self._idle_watch, daemon=True).start()
        webview.start(private_mode=True, gui="edgechromium")


def main() -> int:
    try:
        cfg = json.loads(sys.stdin.readline())
    except json.JSONDecodeError:
        return 2
    Panel(cfg).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
