"""Screen questions: Ctrl+Alt+S -> drag a box -> saved to screens/ -> attached to the next chat message.

- The region picker runs as its own short-lived process (friday.snip) so its window can't disturb the daemon.
  It grabs the screen first, shows that frozen image dimmed, and saves only the box the user drew.
- Screenshots live in Friday's own screens/ folder (a deny zone for every path-based tool). The brain sees one
  only through get_screenshot(name), and only names that look like Friday's own files.
- Files older than screens.keep_hours (24) are deleted on startup and on every tick.
- Also used by the phone remote (/screen) for a full-screen capture.
"""
from __future__ import annotations

import io
import json
import re
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday

NAME_RX = re.compile(r"^screen-\d{8}-\d{6}(?:-\d+)?\.png$")
MAX_SIDE = 1568          # long side sent to a brain; keeps image tokens modest
CREATE_NO_WINDOW = 0x08000000
PICK_TIMEOUT = 120


def new_name(folder: Path) -> str:
    stem = "screen-" + datetime.now().strftime("%Y%m%d-%H%M%S")
    name, n = stem + ".png", 2
    while (folder / name).exists():
        name, n = f"{stem}-{n}.png", n + 1
    return name


def valid_name(name: str) -> bool:
    return bool(NAME_RX.match(name or ""))


def grab_full() -> bytes:
    """All monitors as one PNG (mss, physical pixels)."""
    import mss
    import mss.tools
    with (getattr(mss, "MSS", None) or mss.mss)() as sct:
        shot = sct.grab(sct.monitors[0])
        return mss.tools.to_png(shot.rgb, shot.size)


def shrink(png: bytes, max_side: int = MAX_SIDE) -> bytes:
    from PIL import Image
    img = Image.open(io.BytesIO(png))
    if max(img.size) <= max_side:
        return png
    img.thumbnail((max_side, max_side))
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()


def cleanup(folder: Path, keep_hours: float) -> int:
    cutoff = time.time() - keep_hours * 3600
    n = 0
    for p in Path(folder).glob("*.png"):
        try:
            if p.stat().st_mtime < cutoff:
                p.unlink()
                n += 1
        except OSError:
            pass
    return n


class ScreenQuestions:
    def __init__(self, core: "Friday"):
        self.core = core
        self.folder = core.paths.screens
        self._busy = threading.Lock()
        core.on("hotkeys", lambda bindings: bindings.__setitem__(
            core.settings.get("hotkeys.screen_question", "ctrl+alt+s"), self.pick))
        core.on("tick", lambda **_: self.cleanup())
        self.cleanup()

    def cleanup(self) -> int:
        return cleanup(self.folder, float(self.core.settings.get("screens.keep_hours", 24)))

    def pick(self) -> str | None:
        """Runs the region picker; returns the saved file name (or None if cancelled)."""
        if not self._busy.acquire(blocking=False):
            return None
        try:
            from friday.brain.claude_cli import pythonw
            self.folder.mkdir(parents=True, exist_ok=True)
            name = new_name(self.folder)
            try:
                out = subprocess.run([pythonw(), "-m", "friday.snip", str(self.folder / name)],
                                     capture_output=True, text=True, timeout=PICK_TIMEOUT,
                                     cwd=str(self.core.paths.root), creationflags=CREATE_NO_WINDOW)
                result = json.loads((out.stdout or "{}").strip().splitlines()[-1] or "{}")
            except (subprocess.TimeoutExpired, json.JSONDecodeError, IndexError, OSError):
                result = {}
            if not result.get("saved") or not (self.folder / name).exists():
                return None
            self.attach(name)
            return name
        finally:
            self._busy.release()

    def attach(self, name: str) -> None:
        self.core.pending_screens.append(name)
        self.core.audit.log("screen_capture", {"name": name}, "-", "user", "saved region to screens/",
                            origin="user", channel="desktop")
        self.core.say(f"Screenshot attached ({name}). Ask me about it, for example \"what's this error?\"")
        panel = self.core.services.get("panel")
        if panel:
            panel.open()
        self.core.emit("state")


def load(core: "Friday", name: str) -> bytes:
    if not valid_name(name):
        raise ValueError("not one of Friday's screenshots")
    p = core.paths.screens / name
    if not p.is_file():
        raise FileNotFoundError("that screenshot is gone (they are deleted after 24 hours)")
    return p.read_bytes()
