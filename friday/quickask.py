"""Phase 48: Quick Ask, the default way to ask Friday something (Alt+Space, editable in Settings > General > Hotkeys).

A small native window in the daemon process (a few MB, shown in a few milliseconds), not a WebView2 panel (~250 MB,
1.3 s): one input line, the answer under it (streamed while Friday writes it), "Open in chat" to continue in the
panel. Enter asks, Esc or a click elsewhere closes it, Ctrl+Enter asks and opens the chat. Questions go through
core.submit exactly like the panel's chat box (channel "desktop", same permissions, same history), so the full
conversation is in the panel's Chat afterwards. Approvals still open the panel, which shows the exact payload.
"""
from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes
from typing import TYPE_CHECKING, Callable

from friday.orb_win import WNDPROC, gdi32, kernel32, user32

if TYPE_CHECKING:
    from friday.core import Friday

MAX_SHOWN = 700
WS_POPUP, WS_CHILD, WS_VISIBLE, WS_VSCROLL, WS_CLIPCHILDREN = 0x80000000, 0x40000000, 0x10000000, 0x200000, 0x2000000
WS_EX_TOPMOST, WS_EX_TOOLWINDOW = 0x8, 0x80
ES_AUTOHSCROLL, ES_MULTILINE, ES_READONLY, ES_AUTOVSCROLL, SS_NOTIFY = 0x80, 0x4, 0x800, 0x40, 0x100
WM_SETFONT, WM_GETTEXTLENGTH, WM_COMMAND, WM_ACTIVATE = 0x30, 0xE, 0x111, 0x6
WM_CTLCOLOREDIT, WM_CTLCOLORSTATIC, WM_KEYDOWN, WM_CLOSE, WM_DESTROY, WM_APP = 0x133, 0x138, 0x100, 0x10, 0x2, 0x8000
EM_SETSEL, EM_SETMARGINS = 0xB1, 0xD3
VK_RETURN, VK_ESCAPE, VK_CONTROL = 0x0D, 0x1B, 0x11
WM_SHOW, WM_UPDATE, WM_HIDE = WM_APP + 1, WM_APP + 2, WM_APP + 3
ID_OPEN = 7
for fn, res, args in [(user32.SetWindowTextW, wintypes.BOOL, [wintypes.HWND, wintypes.LPCWSTR]),
                      (user32.GetWindowTextW, ctypes.c_int, [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]),
                      (user32.MoveWindow, wintypes.BOOL, [wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.BOOL]),
                      (user32.SetWindowPos, wintypes.BOOL, [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4
                       + [wintypes.UINT]),
                      (user32.MonitorFromPoint, wintypes.HANDLE, [wintypes.POINT, wintypes.DWORD]),
                      (gdi32.SetTextColor, wintypes.COLORREF, [wintypes.HDC, wintypes.COLORREF]),
                      (gdi32.SetBkColor, wintypes.COLORREF, [wintypes.HDC, wintypes.COLORREF]),
                      (gdi32.CreateSolidBrush, wintypes.HBRUSH, [wintypes.COLORREF]),
                      (gdi32.CreateFontW, wintypes.HFONT, [ctypes.c_int] * 5 + [wintypes.DWORD] * 8 + [wintypes.LPCWSTR])]:
    fn.restype, fn.argtypes = res, args


def colorref(hexc: str) -> int:
    h = (hexc or "#202020").lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return r | (g << 8) | (b << 16)


def shown(text: str) -> str:
    """What fits under the input; the rest is in the chat."""
    text = (text or "").replace("\r\n", "\n").replace("\n", "\r\n")
    return text if len(text) <= MAX_SHOWN else text[:MAX_SHOWN].rstrip() + "…\r\n(Open in chat for the rest.)"


class Session:
    """The logic, without a window: ask, follow the answer as it streams, keep the last one for the next opening."""

    def __init__(self, core: "Friday", on_update: Callable[[], None] = lambda: None):
        self.core, self.on_update = core, on_update
        self.task_id: str | None = None
        self.after_id = 0
        self.answer = ""
        self.status = ""
        core.on("partial", self._partial)
        core.on("message", self._message)
        core.on("pending", self._pending)

    def ask(self, text: str) -> bool:
        text = (text or "").strip()
        if not text:
            return False
        self.after_id = self.core.messages[-1]["id"] if self.core.messages else 0
        self.answer, self.status = "", "Thinking…"
        task = self.core.submit(text, channel="desktop", flags={"quick": True})
        self.task_id = task.id
        self.on_update()
        return True

    def _partial(self, task: str = "", text: str = "", **_) -> None:
        if self.task_id and task == self.task_id:
            self.answer, self.status = text, ""
            self.on_update()

    def _message(self, msg: dict | None = None, voice: bool = False, **_) -> None:
        msg = msg or {}
        if self.task_id and msg.get("role") == "friday" and msg.get("channel") == "desktop" \
                and int(msg.get("id", 0)) > self.after_id:
            brain = "\n\n· " + msg["brain"] if msg.get("brain") else ""       # Phase 49: which brain answered
            self.answer, self.status, self.task_id = msg.get("text", "") + brain, "", None
            self.on_update()

    def _pending(self, kind: str = "", data=None, **_) -> None:
        if self.task_id and kind == "new":
            self.status = "Waiting for your OK in the panel."
            self.on_update()

    def text(self) -> str:
        return shown(self.answer) if self.answer else self.status


class QuickAsk(threading.Thread):
    def __init__(self, core: "Friday", open_chat: Callable[[], None]):
        super().__init__(daemon=True, name="friday-quickask")
        self.core, self.open_chat = core, open_chat
        self.session = Session(core, lambda: self._post(WM_UPDATE))
        self.hwnd = self.edit = self.out = self.link = self.hint = None
        self.visible = False
        self.scale = 1.0
        self._ready = threading.Event()
        self._proc = WNDPROC(self._wndproc)
        self.brushes: dict = {}
        self.colors: dict = {}

    # ---- called from any thread ----------------------------------------------------------------------------
    def toggle(self) -> None:
        self._post(WM_HIDE if self.visible else WM_SHOW)

    def show(self) -> None:
        self._post(WM_SHOW)

    def hide(self) -> None:
        self._post(WM_HIDE)

    def wait_ready(self, timeout: float = 3.0) -> bool:
        return self._ready.wait(timeout)

    def _post(self, msg: int) -> None:
        if self.hwnd:
            user32.PostMessageW(self.hwnd, msg, 0, 0)

    # ---- window thread ----------------------------------------------------------------------------------------
    def _palette(self) -> dict:
        try:
            from friday import design
            p = design.palette_for(self.core.settings.get)
        except Exception:  # noqa: BLE001
            p = {}
        return {k: p.get(k) or d for k, d in (("bg", "#141518"), ("surface", "#1c1d21"), ("text", "#ececec"),
                                               ("text2", p.get("muted") or "#a6a6ad"), ("accent", "#7aa2ff"))}

    def run(self) -> None:
        user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        hinst = kernel32.GetModuleHandleW(None)
        pal = self._palette()
        self.brushes = {k: gdi32.CreateSolidBrush(colorref(pal[k])) for k in ("bg", "surface")}
        self.colors = {k: colorref(v) for k, v in pal.items()}

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]

        user32.LoadCursorW.restype = wintypes.HANDLE
        wc = WNDCLASSW(lpfnWndProc=self._proc, hInstance=hinst, lpszClassName="FridayQuickAsk",
                       hbrBackground=self.brushes["bg"], hCursor=user32.LoadCursorW(None, ctypes.c_void_p(32512)))
        user32.RegisterClassW(ctypes.byref(wc))
        self.hwnd = user32.CreateWindowExW(WS_EX_TOPMOST | WS_EX_TOOLWINDOW, "FridayQuickAsk", "Friday Quick Ask",
                                           WS_POPUP | WS_CLIPCHILDREN, 0, 0, 640, 60, None, None, hinst, None)
        try:                                                           # Windows 11 rounded corners
            pref = ctypes.c_int(2)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(self.hwnd), 33, ctypes.byref(pref), 4)
        except Exception:  # noqa: BLE001
            pass
        self.scale = (user32.GetDpiForWindow(wintypes.HWND(self.hwnd)) or 96) / 96
        s = self.scale
        self.font = gdi32.CreateFontW(-int(17 * s), 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI Variable Text")
        self.small = gdi32.CreateFontW(-int(13 * s), 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI Variable Text")
        child = lambda cls, text, style, ident=None: user32.CreateWindowExW(   # noqa: E731
            0, cls, text, WS_CHILD | style, 0, 0, 10, 10, self.hwnd, wintypes.HMENU(ident) if ident else None, hinst, None)
        self.edit = child("EDIT", "", WS_VISIBLE | ES_AUTOHSCROLL)
        self.out = child("EDIT", "", ES_MULTILINE | ES_READONLY | ES_AUTOVSCROLL | WS_VSCROLL)
        self.link = child("STATIC", "Open in chat  ↗", SS_NOTIFY, ID_OPEN)
        self.hint = child("STATIC", "Enter to ask · Esc to close · Ctrl+Enter opens the chat", 0)
        for h, f in ((self.edit, self.font), (self.out, self.font), (self.link, self.small), (self.hint, self.small)):
            user32.SendMessageW(h, WM_SETFONT, f, 1)
        m = int(10 * s)
        user32.SendMessageW(self.edit, EM_SETMARGINS, 3, m | (m << 16))
        self._ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_KEYDOWN and msg.wParam in (VK_RETURN, VK_ESCAPE) and msg.hWnd in (self.edit, self.out):
                self._key(msg.wParam)
                continue                                           # no WM_CHAR, so no beep
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _key(self, vk: int) -> None:
        if vk == VK_ESCAPE:
            self._hide()
            return
        n = int(user32.SendMessageW(self.edit, WM_GETTEXTLENGTH, 0, 0))
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(self.edit, buf, n + 1)
        ctrl = bool(user32.GetKeyState(VK_CONTROL) & 0x8000)
        if self.session.ask(buf.value):
            user32.SetWindowTextW(self.edit, "")
        if ctrl:
            self._hide()
            threading.Thread(target=self.open_chat, daemon=True).start()

    def _layout(self) -> None:
        s, has = self.scale, bool(self.session.text())
        w, pad, line = int(640 * s), int(10 * s), int(44 * s)
        h = pad * 2 + line + (int(230 * s) + int(30 * s) if has else int(22 * s))
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        from friday.orb_win import _MONITORINFO
        mi = _MONITORINFO(cbSize=ctypes.sizeof(_MONITORINFO))
        user32.GetMonitorInfoW(user32.MonitorFromPoint(pt, 2), ctypes.byref(mi))
        r = mi.rcWork
        x, y = r.left + (r.right - r.left - w) // 2, r.top + (r.bottom - r.top) * 22 // 100
        user32.SetWindowPos(self.hwnd, wintypes.HWND(-1), x, y, w, h, 0x0040)   # HWND_TOPMOST, SWP_SHOWWINDOW
        user32.MoveWindow(self.edit, pad, pad, w - 2 * pad, line, True)
        user32.ShowWindow(self.out, 5 if has else 0)
        user32.ShowWindow(self.link, 5 if has else 0)
        user32.ShowWindow(self.hint, 0 if has else 5)
        if has:
            user32.MoveWindow(self.out, pad, pad + line + pad, w - 2 * pad, int(230 * s) - pad, True)
            user32.MoveWindow(self.link, w - pad - int(130 * s), h - int(28 * s), int(130 * s), int(20 * s), True)
        else:
            user32.MoveWindow(self.hint, pad + int(4 * s), pad + line + int(2 * s), w - 2 * pad, int(18 * s), True)

    def _show(self) -> None:
        user32.SetWindowTextW(self.out, self.session.text())
        self._layout()
        user32.ShowWindow(self.hwnd, 5)
        user32.SetForegroundWindow(self.hwnd)
        user32.SetFocus(self.edit)
        user32.SendMessageW(self.edit, EM_SETSEL, 0, -1)
        self.visible = True

    def _hide(self) -> None:
        user32.ShowWindow(self.hwnd, 0)
        self.visible = False

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_SHOW:
            self._show()
            return 0
        if msg == WM_HIDE:
            self._hide()
            return 0
        if msg == WM_UPDATE:
            user32.SetWindowTextW(self.out, self.session.text())
            if self.visible:
                self._layout()
            return 0
        if msg == WM_ACTIVATE and (wparam & 0xFFFF) == 0 and self.visible:     # clicked elsewhere: close
            self._hide()
            return 0
        if msg == WM_COMMAND and (wparam & 0xFFFF) == ID_OPEN:
            self._hide()
            threading.Thread(target=self.open_chat, daemon=True).start()
            return 0
        if msg in (WM_CTLCOLOREDIT, WM_CTLCOLORSTATIC):
            fg = self.colors["accent"] if lparam == self.link else self.colors["text2"] if lparam == self.hint \
                else self.colors["text"]
            panel_bg = lparam in (self.edit, self.out)
            gdi32.SetTextColor(wparam, fg)
            gdi32.SetBkColor(wparam, self.colors["surface"] if panel_bg else self.colors["bg"])
            return self.brushes["surface"] if panel_bg else self.brushes["bg"]
        if msg == WM_CLOSE:
            self._hide()
            return 0
        if msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
