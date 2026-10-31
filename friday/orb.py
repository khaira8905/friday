"""The floating orb (Phase 19): a tiny native, round, always-on-top layered Win32 window.

Native on purpose: an always-open WebView2 orb measured ~445 MB working set, which alone breaks the 300 MB idle
budget, while this one costs a few MB. Frames come from friday.orb_art (cached loops), played with a Win32
timer at the state's fps (<= 30). Animation stops completely while hidden, on battery saver, or when Windows
"show animations" is off (reduce motion): a single still frame is shown instead.

Click: open the panel. Double-click: push-to-talk. Right-click: quick actions. Drag: move; it snaps to the
nearest screen edge and the position is remembered. Drop a file on it: ask about that file.
"""
from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes
from typing import Callable

from PIL import Image, ImageChops

from friday import orb_art

user32, gdi32, kernel32, shell32 = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.kernel32, ctypes.windll.shell32
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
for fn, res, args in [
    (user32.DefWindowProcW, LRESULT, [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]),
    (user32.CreateWindowExW, wintypes.HWND, [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                             ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                             wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]),
    (user32.SendMessageW, LRESULT, [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]),
    (user32.PostMessageW, wintypes.BOOL, [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]),
    (user32.GetDC, wintypes.HDC, [wintypes.HWND]), (user32.ReleaseDC, ctypes.c_int, [wintypes.HWND, wintypes.HDC]),
    (user32.GetWindowRect, wintypes.BOOL, [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]),
    (user32.ClientToScreen, wintypes.BOOL, [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]),
    (user32.DragDetect, wintypes.BOOL, [wintypes.HWND, wintypes.POINT]),
    (user32.UpdateLayeredWindow, wintypes.BOOL, [wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                                  ctypes.POINTER(wintypes.SIZE), wintypes.HDC,
                                                  ctypes.POINTER(wintypes.POINT), wintypes.COLORREF, ctypes.c_void_p,
                                                  wintypes.DWORD]),
    (user32.SetTimer, ctypes.c_size_t, [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]),
    (user32.KillTimer, wintypes.BOOL, [wintypes.HWND, ctypes.c_size_t]),
    (user32.CreatePopupMenu, wintypes.HMENU, []),
    (user32.AppendMenuW, wintypes.BOOL, [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]),
    (user32.TrackPopupMenu, wintypes.BOOL, [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                            wintypes.HWND, ctypes.c_void_p]),
    (user32.MonitorFromWindow, wintypes.HANDLE, [wintypes.HWND, wintypes.DWORD]),
    (gdi32.CreateCompatibleDC, wintypes.HDC, [wintypes.HDC]),
    (gdi32.CreateDIBSection, wintypes.HBITMAP, [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                                ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]),
    (gdi32.SelectObject, wintypes.HGDIOBJ, [wintypes.HDC, wintypes.HGDIOBJ]),
    (gdi32.DeleteObject, wintypes.BOOL, [wintypes.HGDIOBJ]), (gdi32.DeleteDC, wintypes.BOOL, [wintypes.HDC]),
    (shell32.DragQueryFileW, wintypes.UINT, [wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]),
    (shell32.DragFinish, None, [wintypes.HANDLE]), (shell32.DragAcceptFiles, None, [wintypes.HWND, wintypes.BOOL]),
]:
    fn.restype, fn.argtypes = res, args
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

WS_POPUP = 0x80000000
WS_EX_LAYERED, WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE, WS_EX_ACCEPTFILES = 0x80000, 0x8, 0x80, 0x8000000, 0x10
WM_DESTROY, WM_CLOSE, WM_TIMER, WM_LBUTTONDOWN, WM_RBUTTONUP = 0x2, 0x10, 0x113, 0x201, 0x205
WM_NCLBUTTONDOWN, WM_EXITSIZEMOVE, WM_DROPFILES, WM_USER = 0xA1, 0x232, 0x233, 0x400
WM_RENDER = WM_USER + 1
HTCAPTION, SW_SHOWNOACTIVATE, SW_HIDE = 2, 4, 0
ANIM_TIMER, SNAP_PX, MARGIN_PX = 1, 40, 12


class _BLEND(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


class _BMIH(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD)]


class _POWER(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte), ("BatteryLifePercent", ctypes.c_ubyte),
                ("SystemStatusFlag", ctypes.c_ubyte), ("BatteryLifeTime", wintypes.DWORD),
                ("BatteryFullLifeTime", wintypes.DWORD)]


MORPH_S = 0.25
SIZES = {"small": 52, "medium": 68, "large": 92}


def _modulate(img: Image.Image, amp: float) -> Image.Image:
    """Voice reactivity without re-rendering: brighten and grow the frame a little with the level."""
    from PIL import ImageEnhance
    s = img.size[0]
    out = ImageEnhance.Brightness(img).enhance(1 + 0.35 * amp)
    grow = int(s * (1 + 0.06 * amp))
    if grow > s:
        big = out.resize((grow, grow), Image.BILINEAR)
        o = (grow - s) // 2
        out = big.crop((o, o, o + s, o + s))
    return out


def snap(rect: tuple[int, int, int, int], work: tuple[int, int, int, int], threshold: int = SNAP_PX,
         margin: int = MARGIN_PX) -> tuple[int, int]:
    """Top-left after a drop: pulled to an edge within `threshold`, and always kept fully on the work area."""
    l, t, r, b = rect
    wl, wt, wr, wb = work
    w, h = r - l, b - t
    x, y = l, t
    if l - wl < threshold:
        x = wl + margin
    elif wr - r < threshold:
        x = wr - w - margin
    if t - wt < threshold:
        y = wt + margin
    elif wb - b < threshold:
        y = wb - h - margin
    return max(wl, min(x, wr - w)), max(wt, min(y, wb - h))


def motion_allowed() -> bool:
    """False on battery saver or when Windows animations are turned off (reduce motion)."""
    anim = wintypes.BOOL(1)
    user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(anim), 0)    # SPI_GETCLIENTAREAANIMATION
    p = _POWER()
    saver = bool(kernel32.GetSystemPowerStatus(ctypes.byref(p)) and p.SystemStatusFlag & 1)
    return bool(anim.value) and not saver


class Orb(threading.Thread):
    def __init__(self, on_click: Callable[[], None], logical_size: int = 64, position: tuple[int, int] | None = None,
                 on_double_click: Callable[[], None] | None = None, on_drop: Callable[[list[str]], None] | None = None,
                 on_moved: Callable[[int, int], None] | None = None,
                 menu: Callable[[], list] | None = None, on_menu: Callable[[str], None] | None = None):
        super().__init__(daemon=True, name="friday-orb")
        self.on_click, self.on_double_click, self.on_drop = on_click, on_double_click, on_drop
        self.on_moved, self.menu, self.on_menu = on_moved, menu, on_menu
        self.logical_size, self.position = logical_size, position
        self.state, self.pending, self.badge = "idle", 0, ""
        self.level = self._kick = 0.0
        self.hwnd = None
        self.size = logical_size
        self.hidden = False
        self._frame = 0
        self._fps = 0
        self._motion = True
        self._motion_checked = 0.0
        self._error_until = 0.0
        self._click_timer: threading.Timer | None = None
        self._morph_from: Image.Image | None = None
        self._morph_t0 = 0.0
        self._last_img: Image.Image | None = None
        self._ready = threading.Event()
        self._proc = WNDPROC(self._wndproc)

    # ---- window thread -----------------------------------------------------------------------------
    def run(self) -> None:
        user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        scale = user32.GetDpiForSystem() / 96 or 1.0
        self.size = int(self.logical_size * scale)
        hinst = kernel32.GetModuleHandleW(None)

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]

        user32.LoadCursorW.restype = wintypes.HANDLE
        wc = WNDCLASSW(lpfnWndProc=self._proc, hInstance=hinst, lpszClassName="FridayOrb",
                       hCursor=user32.LoadCursorW(None, ctypes.c_void_p(32649)))
        user32.RegisterClassW(ctypes.byref(wc))
        work = self._work()
        x, y = self.position or (work[2] - self.size - MARGIN_PX, work[3] - self.size - MARGIN_PX)
        x, y = snap((x, y, x + self.size, y + self.size), work, threshold=0)    # keep it on screen
        self.hwnd = user32.CreateWindowExW(WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
                                           | WS_EX_ACCEPTFILES, "FridayOrb", "Friday", WS_POPUP, x, y,
                                           self.size, self.size, None, None, hinst, None)
        shell32.DragAcceptFiles(self.hwnd, True)
        self._apply()
        user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
        self._ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _work(self) -> tuple[int, int, int, int]:
        mi = _MONITORINFO(cbSize=ctypes.sizeof(_MONITORINFO))
        mon = user32.MonitorFromWindow(self.hwnd, 2) if self.hwnd else None     # MONITOR_DEFAULTTONEAREST
        if mon and user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
            r = mi.rcWork
        else:
            r = wintypes.RECT()
            user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0)
        return r.left, r.top, r.right, r.bottom

    def _state_now(self) -> str:
        return "error" if time.time() < self._error_until else self.state

    def _apply(self) -> None:
        """(Re)start or stop the animation timer for the current state, then draw."""
        if time.time() - self._motion_checked > 5:
            self._motion, self._motion_checked = motion_allowed(), time.time()
        st = self._state_now()
        scale = user32.GetDpiForSystem() / 96 or 1.0
        if int(self.logical_size * scale) != self.size and self.hwnd:   # size changed in Settings
            self.size = int(self.logical_size * scale)
            r = self.rect()
            user32.SetWindowPos(self.hwnd, 0, r[0], r[1], self.size, self.size, 0x0004 | 0x0010)
        fps = orb_art.FPS.get(st, 0) if (self._motion and not self.hidden) else 0
        if self._morph_from is not None and not fps and self._motion and not self.hidden:
            fps = 30                                                  # keep ticking until the morph ends
        if fps != self._fps:
            user32.KillTimer(self.hwnd, ANIM_TIMER)
            if fps:
                user32.SetTimer(self.hwnd, ANIM_TIMER, int(1000 / fps), None)
            self._fps = fps
        self._render()

    def _image(self) -> Image.Image:
        """The cached loop frame for the state, with only cheap live changes (brightness/scale for the voice) and a
        short crossfade from the previous state so changes morph instead of snapping."""
        st = self._state_now()
        frames = orb_art.loop(st, self.size, self.badge, self.pending)
        img = frames[self._frame % len(frames)] if self._fps else frames[len(frames) // 3 % len(frames)]
        amp = self.level if st == "listening" else self._kick if st == "speaking" else 0.0
        if st == "speaking":
            self._kick *= 0.85
        if amp > 0.02:
            img = _modulate(img, amp)
        if self._morph_from is not None:
            k = (time.time() - self._morph_t0) / MORPH_S
            if k >= 1:
                self._morph_from = None
            elif self._morph_from.size == img.size:
                img = Image.blend(self._morph_from, img, max(0.0, k))
        self._last_img = img
        return img

    def _begin_morph(self) -> None:
        if self._last_img is not None:
            self._morph_from, self._morph_t0 = self._last_img, time.time()

    def set_look(self, theme: str, accent: str, logical_size: int) -> None:
        """Theme or size changed (Settings): new frames come from the cache or are rendered once."""
        orb_art.set_theme(theme, accent)
        self.logical_size = logical_size
        self._post()

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_TIMER and wparam == ANIM_TIMER:
            self._frame += 1
            if self._error_until and time.time() >= self._error_until:
                self._error_until = 0.0
                self._apply()
            else:
                self._render()
                if self._morph_from is None and self._fps and not orb_art.FPS.get(self._state_now(), 0):
                    self._apply()                                     # morph done in a still state: stop ticking
            return 0
        if msg == WM_LBUTTONDOWN:
            pt = wintypes.POINT(ctypes.c_short(lparam & 0xFFFF).value, ctypes.c_short((lparam >> 16) & 0xFFFF).value)
            user32.ClientToScreen(hwnd, ctypes.byref(pt))
            if user32.DragDetect(hwnd, pt):
                user32.ReleaseCapture()
                user32.SendMessageW(hwnd, WM_NCLBUTTONDOWN, HTCAPTION, 0)
            else:
                self._click()
            return 0
        if msg == WM_EXITSIZEMOVE:
            r = self.rect()
            x, y = snap(r, self._work())
            user32.SetWindowPos(hwnd, 0, x, y, 0, 0, 0x0001 | 0x0004 | 0x0010)
            if self.on_moved:
                threading.Thread(target=self.on_moved, args=(x, y), daemon=True).start()
            return 0
        if msg == WM_RBUTTONUP:
            self._popup()
            return 0
        if msg == WM_DROPFILES:
            paths = []
            for i in range(shell32.DragQueryFileW(wparam, 0xFFFFFFFF, None, 0)):
                buf = ctypes.create_unicode_buffer(1024)
                shell32.DragQueryFileW(wparam, i, buf, 1024)
                paths.append(buf.value)
            shell32.DragFinish(wparam)
            if paths and self.on_drop:
                threading.Thread(target=self.on_drop, args=(paths,), daemon=True).start()
            return 0
        if msg == WM_RENDER:
            self._apply()
            return 0
        if msg == WM_DESTROY:
            user32.KillTimer(hwnd, ANIM_TIMER)
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _click(self) -> None:
        """Single click opens the panel; a second click within the double-click time means push-to-talk."""
        if self._click_timer and self._click_timer.is_alive():
            self._click_timer.cancel()
            self._click_timer = None
            if self.on_double_click:
                threading.Thread(target=self.on_double_click, daemon=True).start()
            return
        self._click_timer = threading.Timer(user32.GetDoubleClickTime() / 1000, self.on_click)
        self._click_timer.daemon = True
        self._click_timer.start()

    def _popup(self) -> None:
        if not self.menu:
            return
        actions: dict[int, str] = {}

        def build(items) -> int:
            h = user32.CreatePopupMenu()
            for item in items:
                if item == "-":
                    user32.AppendMenuW(h, 0x800, 0, None)                      # MF_SEPARATOR
                elif isinstance(item[1], list):
                    user32.AppendMenuW(h, 0x10, build(item[1]), item[0])      # MF_POPUP
                else:
                    label, action, checked = (list(item) + [False])[:3]
                    actions[len(actions) + 1] = action
                    user32.AppendMenuW(h, 0x8 if checked else 0, len(actions), label)   # MF_CHECKED
            return h
        hmenu = build(self.menu())
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self.hwnd)
        cmd = user32.TrackPopupMenu(hmenu, 0x100 | 0x80, pt.x, pt.y, 0, self.hwnd, None)   # RETURNCMD | NONOTIFY
        user32.DestroyMenu(hmenu)
        if cmd in actions and self.on_menu:
            threading.Thread(target=self.on_menu, args=(actions[cmd],), daemon=True).start()

    def _render(self) -> None:
        img = self._image()
        r, g, b, a = img.split()
        img = Image.merge("RGBA", (ImageChops.multiply(r, a), ImageChops.multiply(g, a), ImageChops.multiply(b, a), a))
        data = img.tobytes("raw", "BGRA")
        screen = user32.GetDC(None)
        mem = gdi32.CreateCompatibleDC(screen)
        bmi = _BMIH(biSize=ctypes.sizeof(_BMIH), biWidth=self.size, biHeight=-self.size, biPlanes=1, biBitCount=32)
        bits = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(mem, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        ctypes.memmove(bits, data, len(data))
        old = gdi32.SelectObject(mem, hbmp)
        rect = wintypes.RECT()
        user32.GetWindowRect(self.hwnd, ctypes.byref(rect))
        pos, size, src = wintypes.POINT(rect.left, rect.top), wintypes.SIZE(self.size, self.size), wintypes.POINT(0, 0)
        blend = _BLEND(0, 0, 255, 1)
        user32.UpdateLayeredWindow(self.hwnd, screen, ctypes.byref(pos), ctypes.byref(size), mem,
                                   ctypes.byref(src), 0, ctypes.byref(blend), 2)
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)

    # ---- called from any thread -------------------------------------------------------------------
    def set_state(self, state: str, pending: int = 0, badge: str = "") -> None:
        if (state, pending, badge) == (self.state, self.pending, self.badge):
            return
        if state != self.state:
            self._begin_morph()
        self.state, self.pending, self.badge = state, pending, badge
        self._post()

    def set_level(self, level: float) -> None:
        self.level = max(0.0, min(1.0, level))

    def kick(self) -> None:
        self._kick = 1.0

    def flash_error(self, seconds: float = 1.2) -> None:
        self._error_until = time.time() + seconds
        self._post()

    def set_hidden(self, hidden: bool) -> None:
        self.hidden = hidden
        if self.hwnd:
            user32.ShowWindow(self.hwnd, SW_HIDE if hidden else SW_SHOWNOACTIVATE)
        self._post()

    def _post(self) -> None:
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_RENDER, 0, 0)

    def rect(self) -> tuple[int, int, int, int]:
        r = wintypes.RECT()
        if self.hwnd:
            user32.GetWindowRect(self.hwnd, ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom

    def wait_ready(self, timeout: float = 3.0) -> bool:
        return self._ready.wait(timeout)

    def close(self) -> None:
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)


def draw_orb(size: int, mood: str = "idle", pending: int = 0, gemini: bool | str = False) -> Image.Image:
    """Older entry point (tests/tools): one still frame. `gemini` may be a mode badge letter."""
    badge = gemini if isinstance(gemini, str) else ("G" if gemini else "")
    state = {"busy": "thinking", "attention": "approval"}.get(mood, mood)
    return orb_art.frame(state, size, 0.3, badge, pending)
