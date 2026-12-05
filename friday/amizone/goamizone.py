"""Phase 50 (experimental, OFF by default): go-amizone as a backup way to sync.

go-amizone (github.com/ditsuke/go-amizone, v0.8.0) ships a ready Windows binary, `amizone-api-server`, kept in
Friday\\tools\\go-amizone (not in git; SHA-256 in PROGRESS.md). When `amizone.go_backup` is on and the extension isn't
connected, the sync job starts it bound to 127.0.0.1 on a random free port (its default would be 0.0.0.0:8081, so the
address is always passed), reads attendance, current courses, today's classes and current results with the user's
saved login (HTTP basic auth to localhost only), applies them like any sync, and stops it. Friday only ever calls GET
endpoints: the binary's feedback-filling and Wi-Fi registration endpoints are never used.

The binary logs in to Amizone itself, so Amizone's Cloudflare check may refuse it; a live test needs the user's login.
"""
from __future__ import annotations

import base64
import json
import socket
import subprocess
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday

EXE = "amizone-api-server_windows_amd64.exe"
SHA256 = "16400A3360BDB640397E9ADE2D270AC35CAFAFA72EEE6CEC8FF78B7AD53D43E7"
READ_ONLY = ("/api/v1/attendance", "/api/v1/courses", "/api/v1/exam_result", "/api/v1/class_schedule/")
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def exe_path(root: Path) -> Path:
    return Path(root) / "tools" / "go-amizone" / EXE


def installed(root: Path) -> bool:
    return exe_path(root).exists()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, exe: Path, port: int | None = None):
        self.exe, self.port = Path(exe), port or free_port()
        self.proc: subprocess.Popen | None = None

    def args(self) -> list[str]:
        return [str(self.exe), "--address", f"127.0.0.1:{self.port}"]          # never its 0.0.0.0 default

    def start(self, wait: float = 15.0) -> bool:
        env = {"AMIZONE_API_ADDRESS": f"127.0.0.1:{self.port}", "SYSTEMROOT": "C:\\Windows"}
        self.proc = subprocess.Popen(self.args(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
                                     cwd=str(self.exe.parent), creationflags=0x08000000)
        end = time.time() + wait
        while time.time() < end:
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.3).close()
                return True
            except OSError:
                if self.proc.poll() is not None:
                    return False
                time.sleep(0.2)
        return False

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None


def get(base: str, path: str, user: str, password: str, timeout: float = 60) -> dict:
    if not path.startswith(READ_ONLY):
        raise ValueError("Friday only reads from go-amizone")
    auth = base64.b64encode(f"{user}:{password}".encode()).decode()
    req = urllib.request.Request(base + path, headers={"Authorization": f"Basic {auth}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def snapshot(att: dict, courses: dict, classes: dict, results: dict, today: datetime | None = None) -> dict:
    """go-amizone's JSON -> the same snapshot shape the scraper and the extension produce."""
    out: dict = {"courses": [], "marks": [], "timetable": []}
    for r in att.get("records") or []:
        course, a = r.get("course") or {}, r.get("attendance") or {}
        if course.get("code"):
            out["courses"].append({"code": course["code"], "name": course.get("name", ""), "faculty": "",
                                   "attended": int(a.get("attended") or 0), "total": int(a.get("held") or 0)})
    day = DAYS[(today or datetime.now()).weekday()]
    for k in classes.get("classes") or []:
        start, end = str(k.get("start_time") or k.get("start") or ""), str(k.get("end_time") or k.get("end") or "")
        out["timetable"].append({"day": day, "start": start[11:16] if "T" in start else start[:5],
                                 "end": end[11:16] if "T" in end else end[:5],
                                 "code": (k.get("course") or {}).get("code", ""), "room": k.get("room", ""),
                                 "faculty": k.get("faculty", "")})
    for r in results.get("course_wise") or []:
        course, score = r.get("course") or {}, r.get("score") or {}
        if course.get("code") and score.get("grade"):
            out["marks"].append({"code": course["code"], "item": f"Result {score['grade']}",
                                 "score": float(score.get("grade_point") or 0), "max": 10.0})
    out["course_list"] = len(courses.get("courses") or [])
    return out


def fetch(core: "Friday", server: Server | None = None) -> dict:
    """One backup sync. Returns the snapshot (or raises with a plain reason)."""
    from friday.tools.amizone_ext import _vault_login
    creds = _vault_login(core)
    if creds is None:
        raise RuntimeError("go-amizone needs your saved Amizone login (python -m friday.amizone.setup)")
    srv = server or Server(exe_path(core.paths.root))
    if not srv.start():
        raise RuntimeError("go-amizone didn't start")
    try:
        base, today = f"http://127.0.0.1:{srv.port}", datetime.now()
        parts = [get(base, p, *creds) for p in ("/api/v1/attendance", "/api/v1/courses",
                                                today.strftime("/api/v1/class_schedule/%Y/%m/%d"), "/api/v1/exam_result")]
    finally:
        srv.stop()
    snap = snapshot(*parts, today=today)
    snap.pop("course_list", None)
    return snap


def maybe_sync(core: "Friday") -> str:
    """The sync job's backup path: only when turned on, installed, and the extension isn't connected."""
    from friday.amizone import bridge
    if not core.settings.get("amizone.go_backup", False) or not installed(core.paths.root):
        return ""
    if bridge.get(core).connected():
        return ""
    from friday.amizone.sync import get as get_sync
    snap = fetch(core)
    r = get_sync(core).apply_snapshot(snap, source="go-amizone")
    return f"go-amizone backup sync: {len(snap['courses'])} courses, {r['changes']} changes"
