"""Orb popups (Phase 30), mixed into friday.orb.Orb and created on the orb's own window thread:

- the quick-action ring: right-click opens a radial menu of round buttons around the orb (voice, screen question,
  focus, DND, Amizone, mail, notes, mode, kill). Hover shows the label, click runs it, Esc / click outside closes it.
  The centre is fully transparent, so the orb stays visible (and clickable) inside the ring.
- the hover readout: resting the mouse on the orb shows a tiny status card (mode, next deadline, unread mail,
  attendance warnings, approvals waiting), from a cheap local callback (no network).
"""
from __future__ import annotations

import ctypes
import math
import threading
from ctypes import wintypes

from PIL import Image, ImageDraw, ImageFont

from friday.orb_win import WNDPROC, blit, blit_rect, kernel32, user32

RING_ITEMS = [("talk", "Voice", "MIC"), ("screen", "Ask about the screen", "SCR"), ("quiet:focus 50", "Focus 50 min", "FOC"),
              ("quiet:dnd 60", "Do not disturb", "DND"), ("tab:amizone", "Amizone", "AMZ"), ("tab:mail", "Mail", "MAIL"),
              ("tab:home", "Notes and home", "NOTE"), ("menu", "Mode and more…", "MODE"), ("kill", "Kill switch", "STOP")]
WM_MOUSEMOVE, WM_LBUTTONUP, WM_KEYDOWN, WM_ACTIVATE, WM_MOUSELEAVE = 0x200, 0x202, 0x100, 0x6, 0x2A3


class _TME(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("dwFlags", wintypes.DWORD), ("hwndTrack", wintypes.HWND),
                ("dwHoverTime", wintypes.DWORD)]


def _font(px: int):
    return ImageFont.load_default(size=max(8, px))


def ring_image(D: int, hover: int, accent=(255, 194, 61), items=RING_ITEMS) -> Image.Image:
    img = Image.new("RGBA", (D, D), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c, rr, br = D / 2, D * 0.38, D * 0.085
    d.ellipse((c - rr, c - rr, c + rr, c + rr), outline=accent + (60,), width=1)
    for i, (_, label, short) in enumerate(items):
        a = -math.pi / 2 + i * 2 * math.pi / len(items)
        x, y = c + math.cos(a) * rr, c + math.sin(a) * rr
        on = i == hover
        d.ellipse((x - br, y - br, x + br, y + br), fill=(12, 14, 18, 235), outline=accent + (255 if on else 150,),
                  width=2 if on else 1)
        d.text((x, y), short, fill=(255, 255, 255, 255) if on else accent + (230,), font=_font(int(br * 0.55)), anchor="mm")
    if 0 <= hover < len(items):
        label = items[hover][1]
        f = _font(int(D * 0.045))
        w = d.textlength(label, font=f) + 16
        d.rounded_rectangle((c - w / 2, D * 0.015, c + w / 2, D * 0.015 + D * 0.07), radius=6, fill=(12, 14, 18, 240),
                            outline=accent + (200,))
        d.text((c, D * 0.015 + D * 0.035), label, fill=(255, 255, 255, 255), font=f, anchor="mm")
    return img


def hit(D: int, x: float, y: float, n: int = len(RING_ITEMS)) -> int:
    c, rr, br = D / 2, D * 0.38, D * 0.085
    for i in range(n):
        a = -math.pi / 2 + i * 2 * math.pi / n
        if (x - c - math.cos(a) * rr) ** 2 + (y - c - math.sin(a) * rr) ** 2 <= (br * 1.15) ** 2:
            return i
    return -1


def card_image(lines: list[str], accent=(255, 194, 61), scale: float = 1.0) -> Image.Image:
    f = _font(int(12 * scale))
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    w = int(max(probe.textlength(s, font=f) for s in lines) + 20 * scale)
    lh = int(17 * scale)
    img = Image.new("RGBA", (w, lh * len(lines) + int(12 * scale)), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, img.width - 1, img.height - 1), radius=int(6 * scale), fill=(10, 12, 16, 238),
                        outline=accent + (170,))
    for i, s in enumerate(lines):
        d.text((int(10 * scale), int(6 * scale) + i * lh), s, fill=(230, 237, 243, 255) if i else accent + (255,), font=f)
    return img


class OrbPopups:
    ring_actions = None        # callable(action) set by the daemon
    hover_text = None          # callable() -> list[str], set by the daemon
    _ring = _card = None
    _ring_hover = -1
    _tracking = False

    def _popup_window(self, cls: str, proc, activate: bool):
        hinst = kernel32.GetModuleHandleW(None)

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]
        wc = WNDCLASSW(lpfnWndProc=proc, hInstance=hinst, lpszClassName=cls,
                       hCursor=user32.LoadCursorW(None, ctypes.c_void_p(32649 if activate else 32512)))
        user32.RegisterClassW(ctypes.byref(wc))
        ex = 0x80000 | 0x8 | 0x80 | (0 if activate else 0x8000000 | 0x20)   # layered, topmost, toolwindow
        return user32.CreateWindowExW(ex, cls, "", 0x80000000, 0, 0, 1, 1, None, None, hinst, None)

    # ---- clicks (moved from orb.py) ------------------------------------------------------------------------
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

    # ---- the classic right-click menu (also reached from the ring's 'Mode and more…') ----------------------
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

    # ---- the quick-action ring ------------------------------------------------------------------------------
    def open_ring(self) -> None:
        if self._ring is None:
            self._ring_proc = WNDPROC(self._ring_wndproc)
            self._ring = self._popup_window("FridayOrbRing", self._ring_proc, True)
        self.hover_leave()
        D = int(self.size * 3.4)
        l, t, r, b = self.rect()
        self._ring_d, self._ring_hover = D, -1
        x, y = (l + r) // 2 - D // 2, (t + b) // 2 - D // 2
        user32.SetWindowPos(self._ring, wintypes.HWND(-1), x, y, D, D, 0x0010 | 0x0040)   # NOACTIVATE off, SHOWWINDOW
        self._draw_ring()
        user32.SetForegroundWindow(self._ring)

    def _draw_ring(self) -> None:
        from friday import orb_art
        acc = tuple(int(v) for v in orb_art._colors("idle", orb_art._pal())[3])
        blit(self._ring, ring_image(self._ring_d, self._ring_hover, acc), self._ring_d)

    def close_ring(self) -> None:
        if self._ring:
            user32.ShowWindow(self._ring, 0)

    def _ring_wndproc(self, hwnd, msg, wparam, lparam):
        if msg in (WM_MOUSEMOVE, WM_LBUTTONUP):
            x, y = ctypes.c_short(lparam & 0xFFFF).value, ctypes.c_short((lparam >> 16) & 0xFFFF).value
            i = hit(self._ring_d, x, y)
            if msg == WM_MOUSEMOVE and i != self._ring_hover:
                self._ring_hover = i
                self._draw_ring()
            elif msg == WM_LBUTTONUP:
                self.close_ring()
                if i >= 0:
                    self._ring_run(RING_ITEMS[i][0])
            return 0
        if (msg == WM_KEYDOWN and wparam == 0x1B) or (msg == WM_ACTIVATE and (wparam & 0xFFFF) == 0):
            self.close_ring()                                     # Esc, or a click anywhere else
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _ring_run(self, action: str) -> None:
        if action == "menu":
            self._popup()                                          # the full menu (modes, mini, hide, quit)
        elif self.ring_actions:
            import threading
            threading.Thread(target=self.ring_actions, args=(action,), daemon=True).start()

    # ---- the hover readout ------------------------------------------------------------------------------------
    def hover_move(self) -> None:
        if not self._tracking:
            tme = _TME(ctypes.sizeof(_TME), 0x2, self.hwnd, 0)              # TME_LEAVE
            user32.TrackMouseEvent(ctypes.byref(tme))
            self._tracking = True
            self._show_card()

    def hover_leave(self) -> None:
        self._tracking = False
        if self._card:
            user32.ShowWindow(self._card, 0)

    def _show_card(self) -> None:
        if not self.hover_text or (self._ring and user32.IsWindowVisible(self._ring)):
            return
        try:
            lines = self.hover_text()
        except Exception:  # noqa: BLE001 — a status readout must never break the orb
            return
        if not lines:
            return
        if self._card is None:
            self._card_proc = WNDPROC(lambda h, m, w, l: user32.DefWindowProcW(h, m, w, l))
            self._card = self._popup_window("FridayOrbCard", self._card_proc, False)
        img = card_image(lines, scale=self.size / 68)
        l, t, r, b = self.rect()
        x = l - img.width - 8 if l - img.width - 8 > 0 else r + 8
        y = max(0, (t + b) // 2 - img.height // 2)
        user32.SetWindowPos(self._card, wintypes.HWND(-1), x, y, img.width, img.height, 0x0010 | 0x0040)
        blit_rect(self._card, img)
