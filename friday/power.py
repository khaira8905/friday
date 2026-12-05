"""Phase 48: Windows Efficiency mode (EcoQoS) and below-normal priority for Friday's background processes and Ollama.

SetProcessInformation(ProcessPowerThrottling, EXECUTION_SPEED) asks Windows to run a process on efficient cores at a
low clock (what Task Manager calls Efficiency mode); SetPriorityClass(BELOW_NORMAL) lets the user's own apps go first.
Only a Friday window the user is typing into (the panel, or Quick Ask in the daemon) gets normal priority, found with a
foreground-change hook (no polling). The Performance profile turns efficiency off (normal priority everywhere).
Only Friday's own processes are touched: the daemon, the panel (and its WebView2 helpers) and the Ollama server Friday
started (and its model runners). No admin rights are needed for one's own processes.
"""
from __future__ import annotations

import ctypes
import os
import threading
from ctypes import wintypes

k32 = ctypes.windll.kernel32
user32 = ctypes.windll.user32

ProcessPowerThrottling = 4
EXECUTION_SPEED = 0x1
NORMAL, BELOW_NORMAL = 0x20, 0x4000
PROCESS_SET_INFORMATION, PROCESS_QUERY_LIMITED_INFORMATION = 0x0200, 0x1000
EVENT_SYSTEM_FOREGROUND = 0x0003
WINEVENTPROC = ctypes.WINFUNCTYPE(None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND, wintypes.LONG, wintypes.LONG,
                                  wintypes.DWORD, wintypes.DWORD)


class _PPTS(ctypes.Structure):
    _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]


k32.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
k32.OpenProcess.restype = wintypes.HANDLE
k32.GetCurrentProcess.restype = wintypes.HANDLE
k32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
k32.GetPriorityClass.argtypes = [wintypes.HANDLE]
k32.CloseHandle.argtypes = [wintypes.HANDLE]


def set_efficiency(pid: int | None, on: bool) -> bool:
    """Efficiency mode + below-normal priority on (True) or normal priority, no throttling (False)."""
    own = pid is None or pid == os.getpid()
    h = k32.GetCurrentProcess() if own else k32.OpenProcess(PROCESS_SET_INFORMATION | PROCESS_QUERY_LIMITED_INFORMATION,
                                                             False, int(pid))
    if not h:
        return False
    try:
        st = _PPTS(1, EXECUTION_SPEED, EXECUTION_SPEED if on else 0)
        ok = bool(k32.SetProcessInformation(h, ProcessPowerThrottling, ctypes.byref(st), ctypes.sizeof(st)))
        return bool(k32.SetPriorityClass(h, BELOW_NORMAL if on else NORMAL)) and ok
    finally:
        if not own:
            k32.CloseHandle(h)


def priority_of(pid: int | None = None) -> int:
    own = pid is None or pid == os.getpid()
    h = k32.GetCurrentProcess() if own else k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not h:
        return 0
    try:
        return int(k32.GetPriorityClass(h))
    finally:
        if not own:
            k32.CloseHandle(h)


def _tree(pid: int) -> set[int]:
    try:
        import psutil
        return {pid} | {c.pid for c in psutil.Process(pid).children(recursive=True)}
    except Exception:  # noqa: BLE001
        return set()


class Manager:
    """Keeps Friday's processes in Efficiency mode except the one the user is typing into."""

    def __init__(self, core, setter=set_efficiency):
        self.core, self.setter = core, setter
        self.fg_pid = 0
        self.applied: dict[int, bool] = {}
        self._lock = threading.Lock()
        self._hook_proc = WINEVENTPROC(self._on_foreground)

    def groups(self) -> list[set[int]]:
        """Friday's process groups: the daemon, the panel (launcher, interpreter, WebView2), Ollama (server, runners)."""
        out = [{os.getpid()}]
        panel = self.core.services.get("panel")
        proc = getattr(panel, "proc", None)
        if proc is not None and proc.poll() is None:
            out.append(_tree(proc.pid))
        srv = self.core.services.get("ollama_server")
        sp = getattr(srv, "proc", None)
        if sp is not None and sp.poll() is None:
            out.append(_tree(sp.pid))
        return [g for g in out if g]

    def efficient(self) -> bool:
        from friday import profiles
        return bool(profiles.get(self.core, "efficiency"))

    def apply(self) -> dict[int, bool]:
        eff = self.efficient()
        with self._lock:
            want: dict[int, bool] = {}
            for g in self.groups():
                focused = self.fg_pid in g
                for pid in g:
                    want[pid] = eff and not focused
            for pid, on in want.items():
                if self.applied.get(pid) != on and self.setter(pid, on):
                    self.applied[pid] = on
            self.applied = {p: v for p, v in self.applied.items() if p in want}
            return dict(self.applied)

    def foreground(self, pid: int) -> None:
        """The foreground window now belongs to `pid`: re-apply only when focus moves into or out of Friday."""
        before = any(self.fg_pid in g for g in self.groups())
        self.fg_pid = int(pid)
        if before or any(self.fg_pid in g for g in self.groups()):
            self.apply()

    def _on_foreground(self, hook, event, hwnd, obj, child, thread, ms) -> None:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        try:
            self.foreground(int(pid.value))
        except Exception:  # noqa: BLE001 — a hook callback must never raise
            pass

    def watch(self) -> threading.Thread:
        def loop() -> None:
            hook = user32.SetWinEventHook(EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND, None, self._hook_proc,
                                          0, 0, 0)
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            if hook:
                user32.UnhookWinEvent(hook)
        t = threading.Thread(target=loop, daemon=True, name="friday-focus")
        t.start()
        return t


def install(core) -> Manager:
    m = Manager(core)
    core.services["power"] = m
    m.apply()
    m.watch()
    core.on("profile", lambda **_: m.apply())
    core.on("tick", lambda **_: m.apply())         # new processes (panel opened, Ollama runner) join within 30 s
    core.on("panel_started", lambda **_: m.apply())
    core.on("ollama_started", lambda **_: m.apply())
    return m
