"""Smoke test (Round 9b section 4):  .venv\\Scripts\\python -m friday.smoke [--quick] [only ...]

Exercises every feature end to end in a throwaway Friday (temporary folder, test config, an in-memory vault), with
fakes for every outside service: no real message is sent, no account is logged into, nothing in the real FridayData,
vault or Chrome profiles is touched, and the running Friday is left alone. Kokoro and Whisper use the real downloaded
models (read-only) if they are there. One PASS / WARN / FAIL line per feature; exit code 1 on any FAIL.
`python -m friday.doctor --full` runs it after the health checks. --quick skips the browser and model checks.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS: list[tuple[str, str, str]] = []


class Skip(Exception):
    """A feature that can't be checked here (model not downloaded...): WARN, not FAIL."""


def sandbox(base: Path):
    from friday.paths import Paths
    home = base / "home"
    folders = {"Home": home, "Documents": home / "Documents", "Downloads": home / "Downloads",
               "Desktop": home / "Desktop", "LocalAppData": home / "AppData" / "Local"}
    for p in folders.values():
        p.mkdir(parents=True, exist_ok=True)
    root = base / "FridayRoot"
    (root / "config").mkdir(parents=True)
    (root / "friday").mkdir()
    for name in ("policy.yaml", "friday.yaml"):
        shutil.copy(ROOT / "config" / name, root / "config" / name)
    (root / "trusted_domains.yaml").write_text("domains:\n  127.0.0.1: smoke\n  localhost: smoke\n", encoding="utf-8")
    paths = Paths(root=root, folders=folders)
    paths.ensure()
    return paths


def isolate() -> None:
    """Never meet the running Friday, never start the real Ollama, never use the real vault."""
    os.environ.setdefault("FRIDAY_INSTANCE_TAG", f"-smoke{os.getpid()}")
    os.environ["FRIDAY_OLLAMA_EXE"] = ""
    os.environ["FRIDAY_HEADLESS"] = "1"
    import keyring
    sys.path.insert(0, str(ROOT))
    sys.path.insert(1, str(ROOT / "tests"))         # some test fakes import their helpers as top-level modules
    from tests.conftest import _MemoryKeyring
    keyring.set_keyring(_MemoryKeyring())


def call(core, tool: str, approve: bool | str = True, origin: str = "brain:claude", **args) -> dict:
    """A tool call through the real gate. Approval cards are answered (approve / reject) as the user would."""
    out: dict = {}
    t = threading.Thread(target=lambda: out.setdefault("r", core.gate.call(tool, args, origin=origin)), daemon=True)
    t.start()
    end = time.time() + 120
    while t.is_alive() and time.time() < end:
        for p in core.broker.list():
            core.broker.resolve(p["id"], approve if isinstance(approve, str) else "approve" if approve else "reject")
        t.join(0.05)
    if "r" not in out:
        raise AssertionError(f"{tool} did not finish")
    return out["r"]


def text(r: dict) -> str:
    return " ".join(c.get("text", "") for c in r["content"] if c.get("type") == "text")


def check(name: str, fn, core) -> None:
    t0 = time.time()
    try:
        status, detail = "PASS", (fn(core) or "ok")
    except Skip as e:
        status, detail = "WARN", str(e)
    except Exception as e:  # noqa: BLE001 — every check reports, none stops the run
        status, detail = "FAIL", f"{type(e).__name__}: {e}"[:300]
    ms = int((time.time() - t0) * 1000)
    RESULTS.append((status, name, detail))
    print(f"{status:<4}  {name:<16} {detail}  ({ms} ms)", flush=True)


def _close_all(core) -> None:
    for name, svc in list(core.services.items()):
        if name.startswith(("browser", "http")):
            for m in ("shutdown", "close"):
                if hasattr(svc, m):
                    try:
                        getattr(svc, m)()
                    except Exception:  # noqa: BLE001
                        pass
                    break


def run(only: list[str] | None = None, quick: bool = False) -> list[tuple[str, str, str]]:
    isolate()
    from friday import smoke_checks, smoke_live
    from friday.core import Friday
    RESULTS.clear()
    checks = smoke_checks.CHECKS + ([] if quick else smoke_live.CHECKS)
    with tempfile.TemporaryDirectory(prefix="friday-smoke-", ignore_cleanup_errors=True) as tmp:
        core = Friday(sandbox(Path(tmp)), start_worker=False)
        from friday import prefs                      # Round 10: the same result on battery or plugged in
        prefs.set_pref(core, "power.profile", "balanced")
        prefs.set_pref(core, "local.eco_on_battery", False)
        try:
            for name, fn in checks:
                if not only or name in only:
                    check(name, fn, core)
        finally:
            _close_all(core)
    return list(RESULTS)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    quick = "--quick" in argv
    only = [a for a in argv if not a.startswith("--")]
    print("Friday smoke test (sandboxed: nothing real is sent, opened or changed)\n")
    t0 = time.time()
    res = run(only, quick)
    fails = sum(1 for s, _, _ in res if s == "FAIL")
    warns = sum(1 for s, _, _ in res if s == "WARN")
    print(f"\n{len(res) - fails - warns} passed, {warns} warned, {fails} failed in {time.time() - t0:.0f} s.")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
