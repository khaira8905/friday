"""Phase 44: the vision fallback's eyes and hands. When UI Automation or Playwright can't find an element, the brain can
look at one window as a screenshot with a lettered grid (columns A-L, rows 1-8), name a cell (and a spot in it, 1-9
like a phone keypad), and Friday clicks or types there, then takes a second screenshot so the brain can check.

Pure pieces (tested without a screen): cell geometry and the grid overlay. Screen pieces: capture a window, click,
type. Captures and clicks run with this thread set to per-monitor DPI awareness, so window rectangles, mss pixels and
the mouse all use the same physical coordinates (the orb's own DPI mode is untouched).
"""
from __future__ import annotations

import ctypes
import io
import re
import time
from contextlib import contextmanager
from ctypes import wintypes

COLS, ROWS = 12, 8
LETTERS = "ABCDEFGHIJKL"
CELL_RX = re.compile(r"^([A-La-l])\s*([1-8])$")
PAY_RX = re.compile(r"\b(pay(?:ment)?|checkout|card number|upi|net ?banking|bank|wallet|billing)\b", re.I)


def parse_cell(cell: str) -> tuple[int, int]:
    m = CELL_RX.match((cell or "").strip())
    if not m:
        raise ValueError("a cell is a letter A-L and a row 1-8, like 'D5'")
    return LETTERS.index(m.group(1).upper()), int(m.group(2)) - 1


def point(width: int, height: int, cell: str, spot: int = 5) -> tuple[int, int]:
    """Pixel inside a width x height image for a cell and a keypad spot (1 top-left ... 5 centre ... 9 bottom-right)."""
    c, r = parse_cell(cell)
    if not 1 <= int(spot) <= 9:
        raise ValueError("spot is 1-9 like a phone keypad (5 is the centre)")
    cw, ch = width / COLS, height / ROWS
    fx = (0.2, 0.5, 0.8)[(int(spot) - 1) % 3]
    fy = (0.2, 0.5, 0.8)[(int(spot) - 1) // 3]
    return int(c * cw + fx * cw), int(r * ch + fy * ch)


def overlay(png: bytes) -> bytes:
    """The screenshot with a thin grid and a label in every cell."""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.open(io.BytesIO(png)).convert("RGBA")
    w, h = img.size
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for i in range(1, COLS):
        x = int(i * w / COLS)
        d.line([(x, 0), (x, h)], fill=(255, 0, 140, 150), width=1)
    for j in range(1, ROWS):
        y = int(j * h / ROWS)
        d.line([(0, y), (w, y)], fill=(255, 0, 140, 150), width=1)
    try:
        font = ImageFont.truetype("segoeuib.ttf", max(11, min(18, int(h / ROWS / 4))))
    except OSError:
        font = ImageFont.load_default()
    for i in range(COLS):
        for j in range(ROWS):
            label = f"{LETTERS[i]}{j + 1}"
            x, y = int(i * w / COLS) + 2, int(j * h / ROWS) + 2
            box = d.textbbox((x, y), label, font=font)
            d.rectangle([box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1], fill=(0, 0, 0, 160))
            d.text((x, y), label, fill=(255, 255, 255, 230), font=font)
    out = io.BytesIO()
    Image.alpha_composite(img, layer).convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()


# ---- the screen ---------------------------------------------------------------------------------------------------
user32 = ctypes.windll.user32
user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]


@contextmanager
def physical_pixels():
    """Per-monitor DPI awareness for this thread only (restored afterwards)."""
    try:
        old = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        old = None
    try:
        yield
    finally:
        if old:
            user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(old))


def rect(hwnd: int) -> tuple[int, int, int, int]:
    r = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        raise LookupError("that window is gone")
    return r.left, r.top, r.right, r.bottom


def capture(hwnd: int) -> tuple[bytes, tuple[int, int, int, int]]:
    """(PNG of the window as it is on screen, its rectangle in physical pixels)."""
    import mss
    import mss.tools
    with physical_pixels():
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)                         # SW_RESTORE
            time.sleep(0.3)
        left, top, right, bottom = rect(hwnd)
        if right - left < 20 or bottom - top < 20:
            raise LookupError("that window is too small or off screen to look at")
        with (getattr(mss, "MSS", None) or mss.mss)() as sct:
            shot = sct.grab({"left": left, "top": top, "width": right - left, "height": bottom - top})
            return mss.tools.to_png(shot.rgb, shot.size), (left, top, right, bottom)


def front(hwnd: int) -> bool:
    user32.keybd_event(0x12, 0, 0, 0)                          # an Alt tap lets this process take the focus
    user32.keybd_event(0x12, 0, 2, 0)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.25)
    return user32.GetForegroundWindow() == hwnd


def click_at(x: int, y: int) -> None:
    with physical_pixels():
        user32.SetCursorPos(int(x), int(y))
        time.sleep(0.05)
        user32.mouse_event(0x0002, 0, 0, 0, 0)                 # left down
        user32.mouse_event(0x0004, 0, 0, 0, 0)                 # left up
