"""Phase 48: leftovers from an earlier run are removed when Friday starts and when it quits.

Only Friday's own processes are touched:
  - panels and their WebView2 helpers (matched by command line: instance.cleanup_strays, since round 8);
  - the Ollama server Friday started last time (its pid is kept in run/ollama.pid, checked to still be `ollama serve`),
    and Ollama model runners whose parent is gone (orphans hold the model in RAM for nothing);
  - Friday's Python helpers (friday.panel, friday.mcp_server) running from this folder whose parent is gone.
The user's own Ollama app, its server and runners with a living parent, and every other Python program are left alone.
"""
from __future__ import annotations

import os
from pathlib import Path

import psutil

HELPERS = ("friday.panel", "friday.mcp_server")


def _orphan(p: psutil.Process) -> bool:
    try:
        ppid = p.ppid()
        if not ppid:
            return True
        parent = psutil.Process(ppid)
        return parent.create_time() > p.create_time()      # the pid was reused: the real parent is gone
    except psutil.NoSuchProcess:
        return True
    except psutil.Error:
        return False


def _module(cmd: list[str]) -> str:
    for i, a in enumerate(cmd[:-1]):
        if a == "-m":
            return cmd[i + 1]
    return ""


def leftovers(root: Path, run_dir: Path, keep: set[int] | None = None) -> list[psutil.Process]:
    keep = set(keep or ()) | {os.getpid()}
    try:
        keep |= {p.pid for p in psutil.Process(os.getpid()).parents()}
    except psutil.Error:
        pass
    ours = _recorded_ollama(run_dir)
    found: list[psutil.Process] = []
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        if p.info["pid"] in keep:
            continue
        name, cmd = (p.info["name"] or "").lower(), p.info["cmdline"] or []
        joined = " ".join(cmd).lower()
        try:
            if name.startswith(("ollama", "llama")):
                if p.info["pid"] == ours and "serve" in joined:
                    found.append(p)
                elif "runner" in joined and _orphan(p):
                    found.append(p)
            elif name.startswith("python") and _module(cmd) in HELPERS and _orphan(p):
                if Path(p.cwd()).resolve() == Path(root).resolve():
                    found.append(p)
        except (psutil.Error, OSError):
            continue
    return found


def _recorded_ollama(run_dir: Path) -> int:
    try:
        return int((Path(run_dir) / "ollama.pid").read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return 0


def record_ollama(run_dir: Path, pid: int | None) -> None:
    f = Path(run_dir) / "ollama.pid"
    try:
        if pid:
            f.write_text(str(pid), encoding="ascii")
        else:
            f.unlink(missing_ok=True)
    except OSError:
        pass


def run(root: Path, run_dir: Path, webview_dir: Path, keep: set[int] | None = None) -> dict:
    """Remove every leftover; returns counts by kind (for the daemon log)."""
    from friday import instance
    out = {"panels": 0, "ollama": 0, "helpers": 0}
    try:
        out["panels"] = instance.cleanup_strays(root, webview_dir, frozenset(keep or ()))
    except Exception:  # noqa: BLE001
        pass
    procs = leftovers(root, run_dir, keep)
    for p in procs:
        kind = "ollama" if (p.info.get("name") or "").lower().startswith(("ollama", "llama")) else "helpers"
        try:
            for c in p.children(recursive=True):
                c.kill()
            p.kill()
            out[kind] += 1
        except psutil.Error:
            pass
    psutil.wait_procs(procs, timeout=3)
    record_ollama(run_dir, None)
    return out
