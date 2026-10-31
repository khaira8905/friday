"""Win32 declarations for the orb window (split out of orb.py; no behaviour of its own)."""
from __future__ import annotations

import ctypes
from ctypes import wintypes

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


def motion_allowed() -> bool:
    """False on battery saver or when Windows animations are turned off (reduce motion)."""
    anim = wintypes.BOOL(1)
    user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(anim), 0)    # SPI_GETCLIENTAREAANIMATION
    p = _POWER()
    saver = bool(kernel32.GetSystemPowerStatus(ctypes.byref(p)) and p.SystemStatusFlag & 1)
    return bool(anim.value) and not saver


def blit(hwnd, img, size: int, alpha: int = 255) -> None:
    """Push one square RGBA frame to the layered window (premultiplied alpha; `alpha` is the whole-orb opacity)."""
    blit_rect(hwnd, img, alpha)


def blit_rect(hwnd, img, alpha: int = 255) -> None:
    """Push an RGBA image of any size to a layered window."""
    from PIL import Image, ImageChops
    w, h = img.size
    r, g, b, a = img.split()
    img = Image.merge("RGBA", (ImageChops.multiply(r, a), ImageChops.multiply(g, a), ImageChops.multiply(b, a), a))
    data = img.tobytes("raw", "BGRA")
    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(screen)
    bmi = _BMIH(biSize=ctypes.sizeof(_BMIH), biWidth=w, biHeight=-h, biPlanes=1, biBitCount=32)
    bits = ctypes.c_void_p()
    hbmp = gdi32.CreateDIBSection(mem, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
    ctypes.memmove(bits, data, len(data))
    old = gdi32.SelectObject(mem, hbmp)
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    pos, sz, src = wintypes.POINT(rect.left, rect.top), wintypes.SIZE(w, h), wintypes.POINT(0, 0)
    blend = _BLEND(0, 0, max(20, min(255, alpha)), 1)
    user32.UpdateLayeredWindow(hwnd, screen, ctypes.byref(pos), ctypes.byref(sz), mem, ctypes.byref(src), 0,
                               ctypes.byref(blend), 2)
    gdi32.SelectObject(mem, old)
    gdi32.DeleteObject(hbmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(None, screen)


GWL_EXSTYLE, WS_EX_TRANSPARENT = -20, 0x20
user32.GetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]


def set_topmost(hwnd, on: bool) -> None:
    after = wintypes.HWND(-1 if on else -2)                      # HWND_TOPMOST / HWND_NOTOPMOST
    user32.SetWindowPos(hwnd, after, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)


def set_click_through(hwnd, on: bool) -> None:
    """Click-through: mouse clicks pass to the window underneath (the orb can't be clicked until it's turned off)."""
    ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    want = (ex | WS_EX_TRANSPARENT) if on else (ex & ~WS_EX_TRANSPARENT)
    if want != ex:
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, want)


def fullscreen_app_running() -> bool:
    """True while a full-screen game, video or presentation is in front (Windows' own notification-state check)."""
    state = ctypes.c_int(0)
    try:
        if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
            return False
    except (AttributeError, OSError):
        return False
    return state.value in (2, 3, 4)          # QUNS_BUSY, QUNS_RUNNING_D3D_FULL_SCREEN, QUNS_PRESENTATION_MODE


def _modulate(img: Image.Image, amp: float) -> Image.Image:
    """Voice reactivity without re-rendering: brighten and grow the frame a little with the level."""
    from PIL import Image, ImageEnhance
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
