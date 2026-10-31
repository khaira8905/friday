"""Panel assets served from memory (Phase 31: faster panel open).

The page's 15+ <script src="/ui/js/..."> tags are served as ONE bundle (the same files, concatenated in the same
order, each still in strict mode inside its own file text), and every asset is cached in memory until its file
changes. index.html on disk keeps the individual tags, so editing a file needs no build step.
"""
from __future__ import annotations

import re
import threading
from pathlib import Path

UI_DIR = Path(__file__).resolve().parent / "ui"
SCRIPT_RX = re.compile(r'<script src="/ui/js/([a-z0-9_]+\.js)"></script>\s*')
_cache: dict[str, tuple[float, bytes]] = {}
_lock = threading.Lock()


def _read(p: Path) -> bytes:
    key, mt = str(p), p.stat().st_mtime
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] == mt:
            return hit[1]
    data = p.read_bytes()
    with _lock:
        _cache[key] = (mt, data)
    return data


def scripts() -> list[str]:
    return SCRIPT_RX.findall(_read(UI_DIR / "index.html").decode("utf-8"))


def index_html() -> bytes:
    """index.html with its script tags replaced by one bundle tag (versioned by the files' change times)."""
    html = _read(UI_DIR / "index.html").decode("utf-8")
    names = SCRIPT_RX.findall(html)
    if not names:
        return html.encode("utf-8")
    version = int(max((UI_DIR / "js" / n).stat().st_mtime for n in names))
    first = SCRIPT_RX.search(html)
    html = SCRIPT_RX.sub("", html)
    html = html[:first.start()] + f'<script src="/ui/js/bundle.js?v={version}"></script>\n' + html[first.start():]
    return html.encode("utf-8")


def bundle() -> bytes:
    parts = []
    for n in scripts():
        parts.append(f"/* ---- {n} ---- */\n".encode() + _read(UI_DIR / "js" / n) + b"\n;\n")
    return b"".join(parts)


def asset(name: str) -> bytes | None:
    """Bytes for /ui/<name>, or None if it isn't a file inside the UI folder."""
    if name == "js/bundle.js":
        return bundle()
    p = (UI_DIR / name).resolve()
    if UI_DIR not in p.parents or not p.is_file():
        return None
    return _read(p)
