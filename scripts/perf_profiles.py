r"""Guardian tool: Friday's idle CPU, wake-ups and RAM in each power profile (Phase 48 finish step).

For each profile: quit Friday, set `power.profile` in data/state.json (Friday is stopped, so nothing races the write),
start Friday, let it settle, measure 60 s with friday.perf, and print one line. Ends with Friday running in `auto`.
    .venv\Scripts\python scripts\perf_profiles.py [seconds]
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from friday import perf  # noqa: E402
from friday.paths import Paths  # noqa: E402
from friday.state import State  # noqa: E402

PY, PYW = ROOT / ".venv" / "Scripts" / "python.exe", ROOT / ".venv" / "Scripts" / "pythonw.exe"


def restart(profile: str) -> None:
    subprocess.run([str(PY), "-m", "friday.quit"], cwd=str(ROOT), capture_output=True, timeout=60)
    time.sleep(8)
    st = State(Paths().data / "state.json")
    prefs = dict(st.get("prefs") or {})
    prefs["power.profile"] = profile
    st.set("prefs", prefs)
    subprocess.Popen([str(PYW), "-m", "friday"], cwd=str(ROOT), creationflags=0x08000000)
    time.sleep(45)


def main(seconds: float) -> None:
    paths, out = Paths(), []
    for profile in ("eco", "balanced", "performance", "auto"):
        restart(profile)
        if profile == "auto":
            break
        r = perf.sample(paths.root, paths.run_dir, seconds)
        d = next((x for x in r["rows"] if x["component"] == "daemon"), {})
        w = next((x for x in r["rows"] if x["component"] == "watchdog"), {})
        out.append({"profile": profile, "daemon_cpu": d.get("cpu"), "daemon_wake": d.get("wake_s"),
                    "daemon_ram": d.get("ram_mb"), "watchdog_ram": w.get("ram_mb"), "system": r["system_cpu"]})
        print(json.dumps(out[-1]), flush=True)


if __name__ == "__main__":
    main(float(sys.argv[1]) if len(sys.argv) > 1 else 60)
