"""2026-11-06 bug: every click on the orb or tray opened another panel window (or browser tab).

Single instance for the daemon (mutex + "open" event for a second start), one panel (its own mutex; the launcher
focuses the open window), stray cleanup matched by command line. Mutex names carry FRIDAY_INSTANCE_TAG (conftest),
so none of this touches a real Friday running on the laptop.
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

import pytest

from friday import instance
from friday.panel_launcher import PanelLauncher, ui_request

ROOT = Path(__file__).resolve().parent.parent
u32 = ctypes.WinDLL("user32", use_last_error=True)
u32.CreateWindowExW.restype = wintypes.HWND
u32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                                wintypes.HINSTANCE, wintypes.LPVOID]


def _hold_mutex_code(name: str) -> str:
    return ("import ctypes,sys,time;k=ctypes.WinDLL('kernel32');k.CreateMutexW.restype=ctypes.c_void_p;"
            f"h=k.CreateMutexW(None,False,{name!r});print('held',flush=True);time.sleep(60)")


def _wait(pred, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.02)
    return pred()


# ---- mutexes ---------------------------------------------------------------------------------------------------
def test_claim_is_exclusive_across_processes_and_a_crash_leaves_no_stale_lock():
    name = instance.PANEL + "-stale"
    p = subprocess.Popen([sys.executable, "-c", _hold_mutex_code(name)], stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "held"
        assert instance.held_elsewhere(name)
        assert not instance.claim(name)                    # another process has it
        p.kill()                                           # "crash": no clean release
        p.wait(5)
        assert _wait(lambda: not instance.held_elsewhere(name))
        assert instance.claim(name)                        # Windows released it with the dead process
        assert instance.claim(name)                        # idempotent inside one process
    finally:
        instance.release(name)
        if p.poll() is None:
            p.kill()


def test_panel_process_refuses_to_start_while_another_panel_holds_the_lock():
    assert instance.claim(instance.PANEL)
    try:
        t0 = time.time()
        r = subprocess.run([sys.executable, "-m", "friday.panel"], cwd=str(ROOT), input='{"port": 1, "token": "x"}\n',
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 3, r.stderr                  # ALREADY_OPEN, before any window is created
        assert time.time() - t0 < 30
    finally:
        instance.release(instance.PANEL)


# ---- a second start -------------------------------------------------------------------------------------------
def test_second_start_signals_the_running_daemon_and_exits(tmp_path):
    got: list[str] = []
    stop = threading.Event()
    instance.listen(tmp_path, got.append, stop)
    try:
        time.sleep(0.1)
        assert instance.signal_open(tmp_path, "Mail")
        assert _wait(lambda: got == ["mail"])
        assert instance.signal_open(tmp_path, "../../etc")      # junk tab names are dropped, the open still happens
        assert _wait(lambda: got == ["mail", ""])
    finally:
        stop.set()


def test_daemon_main_does_not_start_a_second_friday(monkeypatch):
    from friday import daemon
    calls = []
    monkeypatch.setattr(instance, "claim", lambda name: False)
    monkeypatch.setattr(instance, "signal_open", lambda run_dir, tab="": calls.append(run_dir) or True)
    monkeypatch.setattr(daemon, "Friday", lambda *a, **k: pytest.fail("a second Friday was built"))
    assert daemon.main() == 0 and len(calls) == 1


def test_old_or_garbled_open_requests_are_ignored(tmp_path):
    (tmp_path / instance.REQUEST_FILE).write_text('{"tab": "mail", "t": 1}', encoding="utf-8")
    assert instance.read_request(tmp_path) == "" and not (tmp_path / instance.REQUEST_FILE).exists()
    (tmp_path / instance.REQUEST_FILE).write_text("not json", encoding="utf-8")
    assert instance.read_request(tmp_path) == ""


# ---- the launcher ---------------------------------------------------------------------------------------------
class FakeProc:
    def __init__(self):
        self.pid, self.alive, self.killed = os.getpid(), True, False

    def poll(self):
        return None if self.alive else 0

    def kill(self):
        self.alive, self.killed = False, True

    def wait(self, *_):
        return 0

    def terminate(self):
        self.alive = False


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _launcher(core, window_after: float = 0.0, clock=None):
    """A launcher whose 'panel' gets a window `window_after` seconds after it is spawned."""
    spawned: list[FakeProc] = []
    focused: list[int] = []
    t_spawn = {}

    def spawn():
        time.sleep(0.05)                     # widen the race window
        spawned.append(FakeProc())
        t_spawn["t"] = time.time()
        return spawned[-1]

    def finder(_pids):
        return 4242 if spawned and time.time() - t_spawn["t"] >= window_after else 0

    pl = PanelLauncher(core, orb=None, spawn=spawn, finder=finder, focuser=focused.append,
                       clock=clock or time.monotonic)
    return pl, spawned, focused


def test_rapid_repeated_clicks_open_one_panel(core):
    pl, spawned, focused = _launcher(core, window_after=0.2)
    threads = [threading.Thread(target=pl.open, kwargs={"user": True}) for _ in range(40)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(spawned) == 1
    time.sleep(0.25)
    for _ in range(10):
        assert pl.open(user=True) == "focused"
    assert len(spawned) == 1 and len(focused) >= 10 and set(focused) == {4242}   # early clicks may focus too


def test_two_sources_at_once_open_one_panel_and_the_last_tab_wins(core):
    pl, spawned, _ = _launcher(core)
    sources = [lambda: pl.open(user=True), lambda: pl.open(user=True, tab="mail"),
               lambda: pl.open(user=True, tab="palette"), lambda: pl.open(), lambda: pl.open(user=True, tab="amizone")]
    threads = [threading.Thread(target=f) for f in sources * 4]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(spawned) == 1
    pl.open(user=True, tab="mail")
    assert ui_request(core)["tab"] == "mail" and len(spawned) == 1


def test_a_hung_panel_with_no_window_is_replaced_not_duplicated(core, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(instance, "cleanup_strays", lambda *a, **k: 0)
    pl, spawned, _ = _launcher(core, window_after=1e9, clock=clock)    # never gets a window
    assert pl.open(user=True) == "spawned"
    assert pl.open(user=True) == "starting"
    clock.t += 25                                                        # past START_GRACE
    assert pl.open(user=True) == "spawned"
    assert spawned[0].killed and len([p for p in spawned if p.alive]) == 1


def test_a_closed_panel_is_opened_again(core):
    pl, spawned, _ = _launcher(core)
    pl.open(user=True)
    spawned[0].alive = False                                             # the user closed it
    assert pl.open(user=True) == "spawned" and len(spawned) == 2


# ---- focusing a real window: minimised and maximised -------------------------------------------------------------
@pytest.fixture
def real_window():
    box, ready = {}, threading.Event()

    def run():
        h = u32.CreateWindowExW(0, "STATIC", "Friday panel", 0x10CF0000, 120, 120, 420, 300, None, None, None, None)
        box["hwnd"], box["tid"] = h, ctypes.windll.kernel32.GetCurrentThreadId()
        ready.set()
        msg = wintypes.MSG()
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u32.TranslateMessage(ctypes.byref(msg))
            u32.DispatchMessageW(ctypes.byref(msg))
        u32.DestroyWindow(h)

    t = threading.Thread(target=run, daemon=True)
    t.start()
    assert ready.wait(5) and box["hwnd"]
    yield box["hwnd"]
    u32.PostThreadMessageW(box["tid"], 0x0012, 0, 0)                    # WM_QUIT
    t.join(5)


def test_open_while_minimised_restores_the_window(real_window):
    u32.ShowWindow(real_window, 6)                                       # SW_MINIMIZE
    assert _wait(lambda: u32.IsIconic(real_window))
    assert instance.focus(real_window) in ("focused", "flashed")
    assert _wait(lambda: not u32.IsIconic(real_window)) and u32.IsWindowVisible(real_window)


def test_open_while_maximised_keeps_it_maximised(real_window):
    u32.ShowWindow(real_window, 3)                                       # SW_MAXIMIZE
    assert _wait(lambda: u32.IsZoomed(real_window))
    assert instance.focus(real_window) in ("focused", "flashed")
    time.sleep(0.1)
    assert u32.IsZoomed(real_window) and not u32.IsIconic(real_window)


def test_find_window_only_matches_friday_s_own_processes(real_window):
    assert instance.find_window("Friday panel", {os.getpid()}) == real_window
    assert instance.find_window("Friday panel", {1}) == 0                # same title, other process: never
    assert instance.focus(0) == "gone"


# ---- strays -----------------------------------------------------------------------------------------------------
def test_stray_matching_is_by_command_line_and_folder(tmp_path):
    root = tmp_path / "FridayRoot"
    assert instance.is_friday_panel(["pythonw.exe", "-m", "friday.panel"], str(root), r"C:\Py\pythonw.exe", root)
    assert instance.is_friday_panel(["x", "-m", "friday.panel"], "C:\\", str(root / ".venv" / "Scripts" / "pythonw.exe"),
                                    root)
    assert not instance.is_friday_panel(["pythonw.exe", "-m", "friday.panel"], "C:\\elsewhere", r"C:\Py\p.exe", root)
    assert not instance.is_friday_panel(["pythonw.exe", "-m", "friday.panelx"], str(root), "", root)
    assert not instance.is_friday_panel(["pythonw.exe", "-m", "friday"], str(root), "", root)
    wv = tmp_path / "rt" / "panel-webview"
    ours = ["msedgewebview2.exe", "--embedded-browser-webview=1", f'--user-data-dir="{wv}\\EBWebView"']
    assert instance.is_friday_webview(ours, wv)
    assert not instance.is_friday_webview(["msedgewebview2.exe", "--webview-exe-name=ms-teams.exe",
                                           r"--user-data-dir=C:\Users\x\AppData\Local\Teams\EBWebView"], wv)


def test_cleanup_kills_friday_s_stray_panels_only(tmp_path):
    root, other = tmp_path / "FridayRoot", tmp_path / "other"
    root.mkdir(), other.mkdir()
    base = getattr(sys, "_base_executable", sys.executable)
    cmd = [base, "-c", "import time; time.sleep(60)", "-m", "friday.panel"]
    stray = subprocess.Popen(cmd, cwd=str(root))
    bystander = subprocess.Popen(cmd, cwd=str(other))
    try:
        assert _wait(lambda: stray.pid in {p.pid for p in instance.strays(root, tmp_path / "wv")}, 5)
        assert instance.cleanup_strays(root, tmp_path / "wv") >= 1
        assert _wait(lambda: stray.poll() is not None)
        assert bystander.poll() is None                                  # not Friday's folder: untouched
        assert instance.strays(root, tmp_path / "wv", keep={bystander.pid}) == []
    finally:
        for p in (stray, bystander):
            if p.poll() is None:
                p.kill()


# ---- start.bat mode: one browser tab ------------------------------------------------------------------------------
def test_browser_panel_reuses_the_open_tab(core):
    from friday.console import BrowserPanel
    clock, opened = Clock(), []
    bp = BrowserPanel(core, opener=opened.append, clock=clock)
    core.port, core.ui_token = 1234, "t"
    assert bp.open(user=True) == "spawned"
    for _ in range(5):                                                   # the old bug: 5 more tabs
        clock.t += 1
        core.ui_seen = clock.t                                           # the tab is polling
        assert bp.open(user=True, tab="mail") == "focused"
    assert len(opened) == 1 and ui_request(core)["focus"] and ui_request(core)["tab"] == "mail"
    clock.t += 60                                                        # tab closed (no polls)
    assert bp.open(user=True) == "spawned" and len(opened) == 2


def test_telegram_open_alone_shows_the_panel(core):
    from friday.telegram.bot import PhoneRemote
    calls = []

    class P:
        def open(self, **kw):
            calls.append(kw)
            return "focused"

    core.services["panel"] = P()
    bot = PhoneRemote.__new__(PhoneRemote)
    bot.core = core
    assert "already open" in bot._open("", {})
    assert "already open" in bot._open("panel mail", {})
    assert calls == [{"user": True, "tab": ""}, {"user": True, "tab": "mail"}]
