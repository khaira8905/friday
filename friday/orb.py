"""The floating orb: a tiny native, round, always-on-top window (per-pixel-alpha layered Win32 window).

Drawn with PIL, no browser engine, so it costs almost nothing while Friday idles.
Click: open the chat panel. Drag: move. Colour shows state; badges show pending approvals and the Gemini brain.
"""
from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes
from typing import Callable

from PIL import Image, ImageChops, ImageDraw, ImageFont

user32, gdi32, kernel32 = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.kernel32
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                                   wintypes.HINSTANCE, wintypes.LPVOID]
user32.SendMessageW.restype = LRESULT
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.GetDC.restype = wintypes.HDC
user32.GetDC.argtypes = [wintypes.HWND]
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.DragDetect.argtypes = [wintypes.HWND, wintypes.POINT]
user32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                       ctypes.POINTER(wintypes.SIZE), wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                       wintypes.COLORREF, ctypes.c_void_p, wintypes.DWORD]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p),
                                   wintypes.HANDLE, wintypes.DWORD]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

WS_POPUP = 0x80000000
WS_EX_LAYERED, WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80000, 0x8, 0x80, 0x08000000
WM_DESTROY, WM_CLOSE, WM_LBUTTONDOWN, WM_NCLBUTTONDOWN, WM_USER = 0x2, 0x10, 0x201, 0xA1, 0x400
WM_RENDER = WM_USER + 1
HTCAPTION, SW_SHOWNOACTIVATE = 2, 4

COLORS = {"idle": ((185, 200, 255), (108, 140, 255), (59, 79, 184)),
          "busy": ((200, 230, 255), (80, 170, 255), (30, 90, 190)),
          "attention": ((255, 224, 168), (245, 166, 35), (168, 106, 0)),
          "paused": ((221, 221, 221), (138, 143, 153), (85, 85, 85))}


class _BLEND(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


class _BMIH(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


def draw_orb(size: int, mood: str = "idle", pending: int = 0, gemini: bool = False) -> Image.Image:
    """Antialiased orb image (drawn 4x then downscaled)."""
    s = size * 4
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    hi, mid, lo = COLORS.get(mood, COLORS["idle"])
    c = s / 2
    glow = s * 0.48
    for i in range(24):  # soft outer glow
        r = glow - i * s * 0.004
        d.ellipse((c - r, c - r, c + r, c + r), fill=mid + (int(6 + i * 2.2),))
    core_r = s * 0.34
    steps = 60
    for i in range(steps):  # radial gradient, light from upper-left
        t = i / (steps - 1)
        r = core_r * (1 - t)
        col = tuple(int(lo[k] + (mid[k] - lo[k]) * min(1, t * 1.6) + (hi[k] - mid[k]) * max(0, t * 1.6 - 0.6))
                    for k in range(3))
        off = core_r * 0.28 * t
        d.ellipse((c - off - r, c - off - r, c - off + r, c - off + r), fill=col + (255,))
    font = ImageFont.load_default(size=int(s * 0.13))
    if pending:
        bx, by, br = s * 0.80, s * 0.20, s * 0.13
        d.ellipse((bx - br, by - br, bx + br, by + br), fill=(245, 166, 35, 255))
        d.text((bx, by), str(min(pending, 9)), fill=(0, 0, 0, 255), font=font, anchor="mm")
    if gemini:   # mode badge: True/"G" Gemini, "L" Local, "O" Offline
        letter = gemini if isinstance(gemini, str) else "G"
        fill = {"G": (26, 115, 232, 255), "L": (46, 160, 67, 255), "O": (110, 110, 120, 255)}.get(letter,
                                                                                               (26, 115, 232, 255))
        bx, by, br = s * 0.5, s * 0.86, s * 0.11
        d.rounded_rectangle((bx - br * 1.6, by - br, bx + br * 1.6, by + br), radius=br, fill=fill)
        d.text((bx, by), letter, fill=(255, 255, 255, 255), font=font, anchor="mm")
    return img.resize((size, size), Image.LANCZOS)


class Orb(threading.Thread):
    def __init__(self, on_click: Callable[[], None], logical_size: int = 64):
        super().__init__(daemon=True, name="friday-orb")
        self.on_click = on_click
        self.logical_size = logical_size
        self.mood, self.pending, self.gemini = "idle", 0, False
        self.hwnd = None
        self.size = logical_size
        self._ready = threading.Event()
        self._proc = WNDPROC(self._wndproc)  # keep a reference so it isn't garbage-collected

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
                       hCursor=user32.LoadCursorW(None, ctypes.c_void_p(32649)))  # IDC_HAND
        user32.RegisterClassW(ctypes.byref(wc))
        area = wintypes.RECT()
        user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)
        margin = int(16 * scale)
        x, y = area.right - self.size - margin, area.bottom - self.size - margin
        self.hwnd = user32.CreateWindowExW(WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                                           "FridayOrb", "Friday", WS_POPUP, x, y, self.size, self.size,
                                           None, None, hinst, None)
        self._render()
        user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
        self._ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_LBUTTONDOWN:
            pt = wintypes.POINT(ctypes.c_short(lparam & 0xFFFF).value, ctypes.c_short((lparam >> 16) & 0xFFFF).value)
            user32.ClientToScreen(hwnd, ctypes.byref(pt))
            if user32.DragDetect(hwnd, pt):
                user32.ReleaseCapture()
                user32.SendMessageW(hwnd, WM_NCLBUTTONDOWN, HTCAPTION, 0)
            else:
                threading.Thread(target=self.on_click, daemon=True).start()
            return 0
        if msg == WM_RENDER:
            self._render()
            return 0
        if msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _render(self) -> None:
        img = draw_orb(self.size, self.mood, self.pending, self.gemini)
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
        blend = _BLEND(0, 0, 255, 1)  # AC_SRC_OVER, AC_SRC_ALPHA
        user32.UpdateLayeredWindow(self.hwnd, screen, ctypes.byref(pos), ctypes.byref(size), mem,
                                   ctypes.byref(src), 0, ctypes.byref(blend), 2)  # ULW_ALPHA
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)

    # ---- called from any thread ----------------------------------------------------------------
    def set_state(self, mood: str, pending: int, gemini: bool) -> None:
        if (mood, pending, gemini) == (self.mood, self.pending, self.gemini):
            return
        self.mood, self.pending, self.gemini = mood, pending, gemini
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
