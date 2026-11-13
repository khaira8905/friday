"""The window and control the user is in right now, and typing into it (Phase 41 dictation; Phase 47 screen awareness).

foreground()        -> desktop.Win of the foreground window (Win32, fast)
focused_control()   -> {"kind", "name", "password", "hwnd"} through UI Automation (one COM call)
type_text(text)     -> types Unicode text with SendInput (newlines as Enter), into whatever has focus
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

import psutil

from friday.desktop import Win

user32 = ctypes.windll.user32
INPUT_KEYBOARD, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, VK_RETURN = 1, 0x2, 0x4, 0x0D
ULONG_PTR = ctypes.c_size_t


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _MOUSEINPUT(ctypes.Structure):          # only here so the union has the size Windows expects
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _U(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", _MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def foreground() -> Win | None:
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        app = psutil.Process(pid.value).name().lower()
    except psutil.Error:
        app = "?"
    return Win(int(hwnd), buf.value, app, pid.value)


def focused_control() -> dict:
    """What has keyboard focus. password=True for password boxes (UIA IsPassword); `unknown` if UIA didn't answer."""
    try:
        import comtypes
        comtypes.CoInitialize()
        from pywinauto.uia_defines import IUIA
        from pywinauto.uia_element_info import UIAElementInfo
        el = IUIA().iuia.GetFocusedElement()
        info = UIAElementInfo(el)
        return {"kind": info.control_type or "", "name": (info.name or "")[:120],
                "password": bool(el.CurrentIsPassword), "hwnd": int(info.handle or 0)}
    except Exception:  # noqa: BLE001 — no UIA answer: the caller decides what "can't tell" means
        return {"kind": "", "name": "", "password": False, "hwnd": 0, "unknown": True}


def _key(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
    return INPUT(INPUT_KEYBOARD, _U(ki=KEYBDINPUT(vk, scan, flags, 0, 0)))


def type_text(text: str) -> int:
    """Type `text` into the focused control. Returns the number of characters sent (0 if Windows refused)."""
    events: list[INPUT] = []
    for ch in text.replace("\r\n", "\n"):
        if ch == "\n":
            events += [_key(VK_RETURN), _key(VK_RETURN, flags=KEYEVENTF_KEYUP)]
            continue
        b = ch.encode("utf-16-le")
        for i in range(0, len(b), 2):                     # characters outside the BMP are two UTF-16 units
            unit = int.from_bytes(b[i:i + 2], "little")
            events += [_key(scan=unit, flags=KEYEVENTF_UNICODE),
                       _key(scan=unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)]
    if not events:
        return 0
    arr = (INPUT * len(events))(*events)
    sent = user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))
    return len(text) if sent == len(events) else 0
