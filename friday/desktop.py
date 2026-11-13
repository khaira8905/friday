"""Desktop app control: window list (Win32, ctypes) and UI elements (Windows UI Automation via pywinauto).

pywinauto is imported only when a window is read or acted on, so it costs nothing at idle.
The tools in friday/tools/desktop.py decide what is allowed; this module only does the work.
Tests swap `backend` for a fake.
"""
from __future__ import annotations

import ctypes
import re
import threading
from ctypes import wintypes
from dataclasses import dataclass, field
from typing import Any

import psutil

WM_CLOSE = 0x0010
MAX_ELEMENTS = 400
SKIP_TYPES = {"Pane", "Group", "Custom", "Separator", "Image", "ScrollBar", "Thumb", "TitleBar"}


@dataclass
class Win:
    hwnd: int
    title: str
    app: str          # process name, lower case, e.g. "notepad.exe"
    pid: int


@dataclass
class El:
    ref: int
    kind: str         # UIA control type: Button, Edit, CheckBox, MenuItem, ...
    name: str
    value: str = ""
    password: bool = False
    enabled: bool = True
    handle: Any = field(default=None, repr=False)

    def line(self) -> str:
        v = f" = {self.value[:120]!r}" if self.value else ""
        flags = (" [password]" if self.password else "") + ("" if self.enabled else " [disabled]")
        return f"[{self.ref}] {self.kind} {self.name[:100]!r}{v}{flags}"


class UIABackend:
    def __init__(self):
        self._lock = threading.Lock()
        self._cache: dict[int, list[El]] = {}

    # ---- windows (plain Win32, fast) -----------------------------------------------------------
    def windows(self) -> list[Win]:
        user32 = ctypes.windll.user32
        out: list[Win] = []
        names: dict[int, str] = {}

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def cb(hwnd, _):
            if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):  # GW_OWNER: skip owned popups
                return True
            n = user32.GetWindowTextLengthW(hwnd)
            if n == 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value not in names:
                try:
                    names[pid.value] = psutil.Process(pid.value).name().lower()
                except psutil.Error:
                    names[pid.value] = "?"
            out.append(Win(int(hwnd), buf.value, names[pid.value], pid.value))
            return True

        user32.EnumWindows(cb, 0)
        return [w for w in out if w.title not in ("Program Manager", "Windows Input Experience")]

    def close(self, w: Win) -> None:
        """Polite close (like clicking X): the app may still ask to save."""
        ctypes.windll.user32.PostMessageW(w.hwnd, WM_CLOSE, 0, 0)

    # ---- elements (UI Automation) ----------------------------------------------------------------
    def _window(self, w: Win):
        from pywinauto import Desktop
        return Desktop(backend="uia").window(handle=w.hwnd)

    def elements(self, w: Win) -> list[El]:
        win = self._window(w)
        out: list[El] = []
        for c in win.descendants():
            if len(out) >= MAX_ELEMENTS:
                break
            info = c.element_info
            kind = info.control_type or ""
            name = (info.name or "").strip()
            if kind in SKIP_TYPES and not name:
                continue
            password = False
            value = ""
            try:
                password = bool(info.element.CurrentIsPassword)
            except Exception:  # noqa: BLE001
                pass
            if kind in ("Edit", "ComboBox", "Document") and not password:
                try:
                    value = str(c.get_value() or "")
                except Exception:  # noqa: BLE001
                    value = ""
            if not name and not value and kind not in ("Edit", "Button", "CheckBox"):
                continue
            try:
                enabled = bool(info.enabled)
            except Exception:  # noqa: BLE001
                enabled = True
            out.append(El(len(out) + 1, kind, name, value, password, enabled, c))
        with self._lock:
            self._cache[w.hwnd] = out
        return out

    def element(self, w: Win, ref: int) -> El:
        with self._lock:
            cached = self._cache.get(w.hwnd)
        els = cached if cached is not None else self.elements(w)
        for e in els:
            if e.ref == ref:
                return e
        raise LookupError(f"no element [{ref}] in that window; read it again (if what you need isn't listed, "
                          "vision_look can find it by sight; the user approves it)")

    def click(self, w: Win, el: El) -> None:
        """Exactly one action per click, chosen by control type. Never falls back after an action that may
        already have happened (an Invoke that reports an error can still click, and a Toggle after it would undo it)."""
        c = el.handle
        action = {"CheckBox": "toggle", "RadioButton": "select"}.get(el.kind, "invoke")
        fn = getattr(c, action, None)
        if fn is None or not self._supports(c, action):
            self._window(w).set_focus()
            c.click_input()
        else:
            fn()
        with self._lock:
            self._cache.pop(w.hwnd, None)   # the UI probably changed

    @staticmethod
    def _supports(c, action: str) -> bool:
        """Does the control really have the UIA pattern behind this action (checked without performing it)?"""
        prop = {"toggle": "IsTogglePatternAvailable", "select": "IsSelectionItemPatternAvailable",
                "invoke": "IsInvokePatternAvailable"}[action]
        try:
            return bool(c.element_info.element.GetCurrentPropertyValue(
                {"IsTogglePatternAvailable": 30041, "IsSelectionItemPatternAvailable": 30036,
                 "IsInvokePatternAvailable": 30031}[prop]))
        except Exception:  # noqa: BLE001 — if we can't tell, use the mouse click instead
            return False

    def type(self, w: Win, el: El, text: str, enter: bool = False) -> None:
        c = el.handle
        try:
            c.set_edit_text(text)
        except Exception:  # noqa: BLE001
            from pywinauto.keyboard import send_keys
            self._window(w).set_focus()
            c.set_focus()
            send_keys(re.sub(r"([+^%~(){}\[\]])", r"{\1}", text), with_spaces=True, pause=0.01)
        if enter:
            from pywinauto.keyboard import send_keys
            c.set_focus()
            send_keys("{ENTER}")
        with self._lock:
            self._cache.pop(w.hwnd, None)


backend: Any = UIABackend()


def find_window(query: str | int) -> Win:
    """By handle, exact app name ('notepad' / 'notepad.exe'), or a piece of the title."""
    wins = backend.windows()
    q = str(query).strip().lower()
    if q.isdigit():
        for w in wins:
            if w.hwnd == int(q):
                return w
    app = q if q.endswith(".exe") else q + ".exe"
    hits = [w for w in wins if w.app == app] or [w for w in wins if q and q in w.title.lower()]
    if not hits:
        raise LookupError(f"no open window matches '{query}'")
    if len(hits) > 1 and len({w.title for w in hits}) > 1:
        exact = [w for w in hits if w.title.lower() == q]
        if len(exact) == 1:
            return exact[0]
        raise LookupError("several windows match: " + "; ".join(f"{w.hwnd}: {w.title[:60]} ({w.app})"
                                                                 for w in hits[:8]) + ". Use the number.")
    return hits[0]
