"""Phase 45: light screen memory. Opt-in (`screenmem.enabled`, off by default).

While on: the active app and window title are logged whenever they change (checked every 2 s), and every
`screenmem.ocr_minutes` (2) the active window is read with the local Windows OCR engine. Everything is stored in
data/screenmem.db, each row's content encrypted with DPAPI, and deleted after `screenmem.keep_days` (7).

Never recorded: password managers, banking/payment/checkout pages, incognito/InPrivate windows, Windows security
screens, Friday's own windows, and anything on the user's own list (`screenmem.exclude`). A pause hotkey
(Ctrl+Alt+P) and a red dot on the orb while recording. Searching is local; the tool screen_memory_search gives the
brain only the matching snippets, and it is never offered to Gemini.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import time
from datetime import date, datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday

APPS = {"keepass.exe", "keepassxc.exe", "1password.exe", "bitwarden.exe", "lastpass.exe", "dashlane.exe", "enpass.exe",
        "nordpass.exe", "roboform.exe", "lockapp.exe", "logonui.exe", "consent.exe", "credentialuibroker.exe"}
TITLES = re.compile(r"password|passkey|\bbank|net ?banking|\bpay(?:ment)?s?\b|checkout|\bupi\b|wallet|incognito|"
                    r"inprivate|private (?:browsing|window)|1password|bitwarden|keepass|\botp\b", re.I)
POLL_S = 2.0
QUIET_WORDS = {"the", "what", "was", "that", "saw", "see", "did", "where", "when", "kya", "tha", "mein", "link", "url",
               "site", "website", "yesterday", "today", "in", "on", "of", "to", "my", "me", "it", "at", "is", "and",
               "kal", "aaj", "dekha", "wala", "woh", "jo"}


def excluded(core: "Friday", app: str, title: str, pid: int = 0) -> str:
    """Why this window is never recorded ('' = it may be)."""
    if app in APPS:
        return "a password manager or a Windows security screen"
    if TITLES.search(title or ""):
        return "a password, banking, payment or private window"
    from friday.tools.desktop import _own_pids
    if pid and pid in _own_pids():
        return "one of Friday's own windows"
    for word in core.settings.get("screenmem.exclude") or []:
        w = str(word).strip().lower()
        if w and (w in app.lower() or w in (title or "").lower()):
            return "on your exclusion list"
    return ""


class Store:
    def __init__(self, path):
        self._lock = threading.Lock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS rows(id INTEGER PRIMARY KEY, t REAL, kind TEXT, blob BLOB)")
        self.db.execute("CREATE INDEX IF NOT EXISTS rows_t ON rows(t)")
        self.db.commit()

    def add(self, kind: str, app: str, title: str, text: str = "", t: float | None = None) -> None:
        from friday.secure import protect
        blob = protect(json.dumps({"app": app, "title": title, "text": text}).encode("utf-8"))
        with self._lock:
            self.db.execute("INSERT INTO rows(t, kind, blob) VALUES (?,?,?)", (t or time.time(), kind, blob))
            self.db.commit()

    def rows(self, since: float = 0.0) -> list[dict]:
        from friday.secure import unprotect
        with self._lock:
            raw = self.db.execute("SELECT t, kind, blob FROM rows WHERE t >= ? ORDER BY t", (since,)).fetchall()
        out = []
        for t, kind, blob in raw:
            try:
                out.append({"t": t, "kind": kind, **json.loads(unprotect(blob).decode("utf-8"))})
            except (OSError, ValueError):
                continue
        return out

    def cleanup(self, keep_days: float, now: float | None = None) -> int:
        with self._lock:
            n = self.db.execute("DELETE FROM rows WHERE t < ?", ((now or time.time()) - keep_days * 86400,)).rowcount
            self.db.commit()
        return n

    def clear(self) -> None:
        with self._lock:
            self.db.execute("DELETE FROM rows")
            self.db.commit()
            self.db.execute("VACUUM")

    def count(self) -> int:
        with self._lock:
            return self.db.execute("SELECT COUNT(*) FROM rows").fetchone()[0]


class ScreenMemory:
    def __init__(self, core: "Friday", foreground=None, read_window=None):
        from friday import focuswin
        self.core = core
        self.store = Store(core.paths.data / "screenmem.db")
        self._fg = foreground or focuswin.foreground          # tests pass fakes
        self._read = read_window or self._ocr_window
        self.last_key: tuple | None = None
        self.last_ocr = 0.0
        self.last_hash = ""
        self.recording = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        core.on("tick", lambda **_: self.sync())
        core.on("hotkeys", lambda bindings: bindings.__setitem__(
            core.settings.get("hotkeys.screen_memory_pause", "ctrl+alt+p"), self.toggle_pause))

    # ---- on/off -------------------------------------------------------------------------------
    def wanted(self) -> bool:
        from friday import profiles                         # Phase 48: paused in Eco and by the heat guard
        on = bool(self.core.settings.get("screenmem.enabled", False)) and not self.core.state.get("screenmem_paused")
        return on and profiles.allows(self.core, "screenmem")

    def sync(self) -> None:
        """Called on every tick: follow the setting, and clean up old rows."""
        alive = bool(self._thread and self._thread.is_alive())
        if self.wanted() and not alive:
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, daemon=True, name="friday-screenmem")
            self._thread.start()
        elif not self.wanted() and alive:
            self._stop.set()
        self._set_recording(self.wanted())
        self.store.cleanup(self.keep_days())

    def toggle_pause(self) -> None:
        paused = not self.core.state.get("screenmem_paused")
        self.core.state.set("screenmem_paused", paused)
        if self.core.settings.get("screenmem.enabled", False):
            self.core.notify("Screen memory", "Paused. Press Ctrl+Alt+P again to resume." if paused else "Recording again.")
        self.sync()

    def _set_recording(self, on: bool) -> None:
        if on != self.recording:
            self.recording = on
            self.core.emit("screenmem", on=on)                  # the orb's red dot

    def keep_days(self) -> float:
        try:
            return max(1.0, min(30.0, float(self.core.settings.get("screenmem.keep_days", 7))))
        except (TypeError, ValueError):
            return 7.0

    def ocr_every(self) -> float:
        try:
            return max(1.0, min(30.0, float(self.core.settings.get("screenmem.ocr_minutes", 2)))) * 60
        except (TypeError, ValueError):
            return 120.0

    # ---- recording ----------------------------------------------------------------------------
    def _loop(self) -> None:
        while not self._stop.wait(POLL_S):
            if not self.wanted():
                break
            c0 = time.process_time()
            try:
                self.step()
            except Exception:  # noqa: BLE001 — a bad window or OCR hiccup never stops the recorder
                pass
            self._count("cpu_s", time.process_time() - c0)

    def step(self, now: float | None = None) -> None:
        now = now or time.time()
        w = self._fg()
        if w is None or excluded(self.core, w.app, w.title, w.pid):
            return
        key = (w.app, w.title)
        if key != self.last_key:
            self.last_key = key
            self.store.add("switch", w.app, w.title, t=now)
        if now - self.last_ocr >= self.ocr_every():
            self.last_ocr = now
            text = (self._read(w) or "").strip()[:6000]
            h = hashlib.sha1(f"{w.app}|{w.title}|{text}".encode()).hexdigest()
            if text and h != self.last_hash:
                self.last_hash = h
                self.store.add("ocr", w.app, w.title, text, t=now)
                self._count("ocr", 1)

    def _ocr_window(self, w) -> str:
        import tempfile
        from pathlib import Path

        from friday import vision
        from friday.features import desk
        png, _ = vision.capture(w.hwnd)
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False, dir=str(self.core.paths.runtime)) as f:
            f.write(png)
        try:
            return desk.ocr(f.name)
        finally:
            Path(f.name).unlink(missing_ok=True)

    def _count(self, key: str, n: float) -> None:
        s = self.core.state.get("screenmem_stats") or {}
        if s.get("date") != date.today().isoformat():
            s = {"date": date.today().isoformat(), "cpu_s": 0.0, "ocr": 0}
        s[key] = round(float(s.get(key, 0)) + n, 3)
        self.core.state.set("screenmem_stats", s)

    # ---- searching ----------------------------------------------------------------------------
    def search(self, query: str, days: float | None = None, limit: int = 8) -> list[dict]:
        low_q = (query or "").lower()
        words = [w for w in re.findall(r"[\w./:-]{2,}", low_q) if w not in QUIET_WORDS]
        wants_link = any(w in low_q for w in ("link", "url", "site", "website"))
        since = time.time() - (days or self.keep_days()) * 86400
        until = time.time() + 1
        midnight = datetime.combine(date.today(), datetime.min.time()).timestamp()
        if re.search(r"\byesterday\b|\bkal\b", low_q):
            since, until = midnight - 86400, midnight
        elif re.search(r"\btoday\b|\baaj\b", low_q):
            since = midnight
        hits = []
        for r in self.store.rows(since):
            if r["t"] >= until:
                continue
            hay = f"{r['app']} | {r['title']} | {r.get('text', '')}"
            low = hay.lower()
            score = sum(low.count(w) for w in words)
            links = re.findall(r"(?:https?://|www\.)[^\s|]+|\b[\w-]+\.(?:com|in|org|net|edu|io)\b[^\s|]*", hay)
            if wants_link and links:
                score += 2 if score else 0
            if score <= 0:
                continue
            first = next((low.find(w) for w in words if low.find(w) >= 0), 0)
            hits.append({"score": score, "when": datetime.fromtimestamp(r["t"]).strftime("%a %d %b %H:%M"),
                         "app": r["app"], "title": r["title"][:100],
                         "snippet": hay[max(0, first - 120): first + 200].replace("\n", " "), "links": links[:5]})
        return sorted(hits, key=lambda h: -h["score"])[:limit]

    def stats(self) -> dict:
        try:
            size = (self.core.paths.data / "screenmem.db").stat().st_size
        except OSError:
            size = 0
        return {"rows": self.store.count(), "disk_kb": round(size / 1024, 1),
                "today": self.core.state.get("screenmem_stats") or {}, "recording": self.recording,
                "paused": bool(self.core.state.get("screenmem_paused")),
                "enabled": bool(self.core.settings.get("screenmem.enabled", False))}


def get(core: "Friday") -> ScreenMemory:
    if "screenmem" not in core.services:
        core.services["screenmem"] = ScreenMemory(core)
    return core.services["screenmem"]
