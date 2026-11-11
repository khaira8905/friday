"""The chat panel: a separate, short-lived WebView2 process opened from the orb.

The daemon starts  pythonw -m friday.panel  and writes one JSON line to stdin:
    {"port": 51234, "token": "...", "ticket": "...", "orb": [left, top, right, bottom]}   (orb rect in physical
    pixels; the token is for this process's own API calls, the one-time ticket opens the page: friday/session.py)
The panel closes when the user collapses it, or after 10 idle minutes in the background with nothing
pending, so WebView2's memory is only used while the panel is actually in use.
"""
from __future__ import annotations

import ctypes
import shutil
import subprocess
import json
import sys
import threading
import time
import urllib.request
from ctypes import wintypes
from pathlib import Path

import webview

PANEL_W, PANEL_H = 760, 680
MINI_W, MINI_H = 380, 150
IDLE_CLOSE_S = 600
CREATE_NO_WINDOW, CREATE_NEW_CONSOLE = 0x08000000, 0x00000010
ROOT = Path(__file__).resolve().parent.parent
user32 = ctypes.windll.user32


def write_policy(pin: str, text: str) -> dict:
    """Runs the one-shot policy helper (no port, no daemon involvement) and returns its answer."""
    from friday.brain.claude_cli import pythonw
    try:
        out = subprocess.run([pythonw(), "-m", "friday.policy_helper"], cwd=str(ROOT), capture_output=True,
                             input=json.dumps({"pin": str(pin), "text": str(text)}) + "\n", text=True, timeout=60,
                             creationflags=CREATE_NO_WINDOW)
        return json.loads((out.stdout or "{}").strip().splitlines()[-1])
    except (subprocess.TimeoutExpired, json.JSONDecodeError, IndexError, OSError) as e:
        return {"ok": False, "error": f"the policy helper failed: {e}"}


def guardian_command(request: str) -> list[str]:
    """Windows Terminal in the Friday folder running claude with the request prefilled (no shell parsing)."""
    prompt = ("Guardian request from the Friday panel (read CLAUDE.md, FRIDAY_SPEC.md and PROGRESS.md first): "
              + request.strip())[:4000]
    if shutil.which("wt.exe"):
        return ["wt.exe", "-d", str(ROOT), "claude", prompt]
    return [shutil.which("claude") or "claude", prompt]


class _JsApi:
    def __init__(self, panel: "Panel"):
        self._panel = panel

    def collapse(self) -> None:
        self._panel.close()

    def expand(self) -> None:  # the page is always in panel mode here
        pass

    def set_mini(self, mini: bool) -> None:
        try:
            if mini:
                self._panel.window.resize(MINI_W, MINI_H)
            else:
                self._panel.window.resize(PANEL_W, PANEL_H)
            self._panel._place()
        except Exception:  # noqa: BLE001
            pass

    # ---- Phase 32: window controls (maximise to the work area, restore, full screen, edge resize) ------------
    def toggle_max(self) -> dict:
        return self._panel.ctl.toggle()

    def maximize(self) -> dict:
        return self._panel.ctl.maximize()

    def restore(self) -> dict:
        return self._panel.ctl.restore()

    def fullscreen(self, on=None) -> dict:
        return self._panel.ctl.fullscreen(on)

    def start_resize(self, edge: str) -> None:
        self._panel.ctl.start_resize(str(edge))

    def window_state(self) -> dict:
        return self._panel.ctl.state()

    # ---- Phase 33: export / import a design-editor theme as a .json file (the panel's own file dialogs) --------
    def export_theme(self, text: str) -> dict:
        try:
            paths = self._panel.window.create_file_dialog(webview.SAVE_DIALOG, save_filename="friday-theme.json",
                                                          file_types=("Theme (*.json)",))
            if not paths:
                return {"ok": False, "error": "cancelled"}
            path = paths if isinstance(paths, str) else paths[0]
            json.loads(text)                                   # only well-formed JSON is written
            Path(path).write_text(text, encoding="utf-8")
            return {"ok": True, "path": str(path)}
        except (OSError, ValueError) as e:
            return {"ok": False, "error": str(e)}

    def import_theme(self) -> dict:
        try:
            paths = self._panel.window.create_file_dialog(webview.OPEN_DIALOG, file_types=("Theme (*.json)",))
            if not paths:
                return {"ok": False, "error": "cancelled"}
            p = Path(paths[0])
            if p.stat().st_size > 64_000:
                return {"ok": False, "error": "that file is too big to be a theme"}
            from friday import design
            return {"ok": True, "theme": design.clean_theme(json.loads(p.read_text(encoding="utf-8")))}
        except (OSError, ValueError) as e:
            return {"ok": False, "error": f"not a Friday theme: {e}"}

    def policy_write(self, pin: str, text: str) -> dict:
        return write_policy(pin, text)

    def permissions_write(self, pin: str, perms: dict) -> dict:
        """Phase 26: the Permissions tab's Auto/Ask/Off choices become the managed block of policy.yaml, written by
        the same one-shot PIN-checked helper (which validates it and refuses fixed rules)."""
        from friday import permissions
        try:
            text = (ROOT / "config" / "policy.yaml").read_text(encoding="utf-8")
            new = permissions.replace_block(text, permissions.to_block(dict(perms or {})))
        except (OSError, ValueError, TypeError) as e:
            return {"ok": False, "error": f"couldn't prepare the change: {e}"}
        return write_policy(pin, new)

    def ask_guardian(self, request: str) -> dict:
        if not str(request or "").strip():
            return {"ok": False, "error": "type what you want changed first"}
        cmd = guardian_command(str(request))
        try:
            subprocess.Popen(cmd, cwd=str(ROOT), creationflags=0 if cmd[0] == "wt.exe" else CREATE_NEW_CONSOLE)
        except OSError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True}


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
            "Friday panel", f"http://127.0.0.1:{self.port}/ui?k={cfg.get('ticket', '')}&mode=panel",   # Phase 38
            width=PANEL_W, height=PANEL_H, x=int(x), y=int(y), min_size=(MINI_W, MINI_H),
            frameless=True, on_top=True, easy_drag=False, resizable=True, background_color="#0f1117",
            js_api=_JsApi(self))
        self.orb = cfg.get("orb")
        self.area = area
        from friday.panel_window import WindowCtl
        self.ctl = WindowCtl(lambda: self.window.native.Handle.ToInt64(), self.port, self.token, cfg.get("geometry"))
        self.window.events.shown += self._place
        self.window.events.moved += lambda *a: self._remember()
        self.window.events.resized += lambda *a: self._remember()
        self.window.events.maximized += lambda *a: self._native_max()
        self.last_active = time.time()

    def _place(self) -> None:
        """Put the panel just left of the orb, bottoms aligned, in physical pixels (pywebview's x/y drift with DPI)."""
        if not self.orb:
            return
        try:
            hwnd = int(self.window.native.Handle.ToInt64())
        except Exception:  # noqa: BLE001
            return
        try:
            self.ctl.allow_snap_keys()                       # Phase 32: Win+Up / Win+Down
            saved = self.ctl.saved_for_current()             # the size and place you left it at on this monitor
        except Exception:  # noqa: BLE001
            saved = None
        if saved:
            from friday.panel_window import place
            place(hwnd, saved)
            return
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        w, h = r.right - r.left, r.bottom - r.top
        x = max(self.area.left + 8, min(self.orb[0] - 8, self.area.right - 8) - w)
        y = max(self.area.top + 8, min(self.orb[3], self.area.bottom - 8) - h)
        user32.SetWindowPos(hwnd, 0, x, y, 0, 0, 0x0001 | 0x0004 | 0x0010)  # NOSIZE | NOZORDER | NOACTIVATE

    def _remember(self) -> None:
        """Debounced: save the size and position for this monitor a moment after the user stops moving it."""
        t = getattr(self, "_save_timer", None)
        if t is not None:
            t.cancel()
        self._save_timer = threading.Timer(1.0, self.ctl.remember)
        self._save_timer.daemon = True
        self._save_timer.start()

    def _native_max(self) -> None:
        """Win+Up or a title-bar double-click maximised the frameless form over the taskbar: use the work area."""
        try:
            self.window.restore()
            st = self.ctl.maximize()
            self.window.evaluate_js(f"window.setWindowState && setWindowState({json.dumps(st)})")
        except Exception:  # noqa: BLE001
            pass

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

    def run(self, webview_dir: str | None = None) -> None:
        threading.Thread(target=self._idle_watch, daemon=True).start()
        # Friday's own WebView2 data folder: its processes carry this --user-data-dir, so strays are recognisable.
        webview.start(private_mode=True, gui="edgechromium", storage_path=webview_dir)


ALREADY_OPEN = 3


def main() -> int:
    from friday import instance
    if not instance.claim(instance.PANEL):   # 2026-11-06: never a second panel window, whoever starts it
        return ALREADY_OPEN
    try:
        cfg = json.loads(sys.stdin.readline())
    except json.JSONDecodeError:
        return 2
    Panel(cfg).run(cfg.get("webview_dir"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
