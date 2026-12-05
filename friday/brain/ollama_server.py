"""Friday runs Ollama itself, only while a local mode needs it (Phase 37).

- `ollama serve` is started by Friday when a local mode is chosen (or the local brain is asked something), with the
  low-RAM settings below, and stopped after 5 idle minutes. Ollama's own tray app no longer starts at login.
- If an Ollama server is already listening (for example the user started the Ollama app), Friday uses it and
  leaves it alone: it only ever stops a server it started itself.
- Settings for the server Friday starts (all are Ollama's own environment variables):
    OLLAMA_HOST=127.0.0.1:11434   on this laptop only
    OLLAMA_MAX_LOADED_MODELS=1    one model in RAM at a time
    OLLAMA_NUM_PARALLEL=1         one request at a time (each parallel slot needs its own context memory)
    OLLAMA_KEEP_ALIVE=60s         a model unloads 60 seconds after its last reply (Phase 49)
    OLLAMA_CONTEXT_LENGTH=4096    default context (local.ctx, editable); each request also caps num_ctx
    OLLAMA_FLASH_ATTENTION=1      less memory for attention (supported by this Ollama)
    OLLAMA_KV_CACHE_TYPE=q8_0     quantised KV cache, about half of f16 (needs flash attention)
    OLLAMA_NO_CLOUD=1             no Ollama cloud models or web search: local means local
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

IDLE_STOP_S = 120          # Phase 49: models unload after 60 s; the server follows after 2 min
START_WAIT_S = 20
CREATE_NO_WINDOW = 0x08000000


def port_open(host: str, timeout: float = 0.3) -> bool:
    """Is anything listening on Ollama's port? On Windows a refused connection to a closed local port takes ~1.8 s
    (SYN retries); this answers in at most `timeout`."""
    import socket
    from urllib.parse import urlparse
    u = urlparse(host)
    try:
        socket.create_connection((u.hostname or "127.0.0.1", u.port or 11434), timeout=timeout).close()
        return True
    except OSError:
        return False


def ollama_exe() -> str | None:
    if "FRIDAY_OLLAMA_EXE" in os.environ:              # tests set it empty: they never start the real Ollama
        return os.environ["FRIDAY_OLLAMA_EXE"] or None
    found = shutil.which("ollama")
    if found:
        return found
    p = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
    return str(p) if p.exists() else None


def server_env(ctx: int = 4096, keep_alive: str = "60s") -> dict:
    return {"OLLAMA_HOST": "127.0.0.1:11434", "OLLAMA_MAX_LOADED_MODELS": "1", "OLLAMA_NUM_PARALLEL": "1",
            "OLLAMA_KEEP_ALIVE": keep_alive, "OLLAMA_CONTEXT_LENGTH": str(int(ctx)), "OLLAMA_FLASH_ATTENTION": "1",
            "OLLAMA_KV_CACHE_TYPE": "q8_0", "OLLAMA_NO_CLOUD": "1"}


class OllamaServer:
    def __init__(self, core, host: str | None = None, exe=None, clock=time.monotonic):
        self.core, self._host, self.clock = core, host, clock
        self.exe = exe if exe is not None else ollama_exe()
        self.proc: subprocess.Popen | None = None
        self.last_used = clock()
        self._lock = threading.Lock()

    @property
    def host(self) -> str:
        if self._host:
            return self._host.rstrip("/")
        try:
            return self.core.brains["local"].host            # local.host (always 127.0.0.1)
        except Exception:  # noqa: BLE001
            return "http://127.0.0.1:11434"

    def managed(self) -> bool:
        """Friday only starts Ollama on its standard port; another local.host is someone else's server."""
        from urllib.parse import urlparse
        return (urlparse(self.host).port or 11434) == 11434

    def up(self, timeout: float = 1.5) -> bool:
        # Round 9b: on Windows a refused connection to a closed local port takes ~1.8 s (SYN retries), which made
        # every switch to Offline take 3.6 s. A 0.3 s port probe answers "not running" at once.
        if not port_open(self.host):
            return False
        try:
            with urllib.request.urlopen(self.host + "/api/version", timeout=timeout) as r:
                return r.status == 200
        except OSError:
            return False

    def ours(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def touch(self) -> None:
        self.last_used = self.clock()

    def ensure(self) -> str:
        """Make sure a server is listening. Returns "running", "started", "external" or an error message."""
        self.touch()
        with self._lock:
            if self.ours() and self.up():
                return "running"
            if self.up():
                return "external"
            if not self.managed():
                return f"Ollama isn't running at {self.host}"
            if not self.exe:
                return "Ollama isn't installed (https://ollama.com/download)"
            ctx = int(self.core.settings.get("local.ctx", 4096) or 4096)
            env = dict(os.environ, **server_env(ctx))
            env.pop("OLLAMA_ORIGINS", None)       # Phase 38: never widen Ollama's CORS (default: local pages only)
            try:
                self.proc = subprocess.Popen([self.exe, "serve"], env=env, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
            except OSError as e:
                return f"couldn't start Ollama: {e}"
            end = time.time() + START_WAIT_S
            while time.time() < end:
                if self.up(0.5):
                    self.core.audit.log("ollama_serve", {"ctx": ctx}, "-", "auto", "started for local mode",
                                        origin="system")
                    self.core.emit("ollama_started")      # Phase 48: Efficiency mode for the server and runners
                    from friday import cleanup
                    cleanup.record_ollama(self.core.paths.run_dir, self.proc.pid)   # removed at the next start
                    return "started"
                if self.proc.poll() is not None:
                    break
                time.sleep(0.25)
            self.stop()
            return "Ollama didn't start (is another program using port 11434?)"

    def stop(self) -> bool:
        """Stop the server Friday started (and its model runners). Never touches anyone else's Ollama."""
        if not self.ours():
            self.proc = None
            return False
        try:
            import psutil
            parent = psutil.Process(self.proc.pid)
            kids = parent.children(recursive=True)
            for p in kids + [parent]:
                try:
                    p.terminate()
                except psutil.Error:
                    pass
            psutil.wait_procs(kids + [parent], timeout=5)
        except Exception:  # noqa: BLE001
            try:
                self.proc.kill()
            except OSError:
                pass
        self.proc = None
        from friday import cleanup
        cleanup.record_ollama(self.core.paths.run_dir, None)
        self.core.audit.log("ollama_serve", {}, "-", "auto", "stopped (idle, quit or cooling down)", origin="system")
        return True

    def tick(self) -> None:
        """Core tick (30 s): stop our server after IDLE_STOP_S without use, or when no local mode is active."""
        if not self.ours():
            return
        from friday import modes
        idle = self.clock() - self.last_used
        if idle >= IDLE_STOP_S or (modes.current(self.core) not in ("local", "offline") and idle >= 60):
            busy = self.core.current is not None and self.core.brain_name == "local"
            if not busy:
                self.stop()


def get(core) -> OllamaServer:
    if "ollama_server" not in core.services:
        srv = OllamaServer(core)
        core.services["ollama_server"] = srv
        core.on("tick", lambda **_: srv.tick())
    return core.services["ollama_server"]
