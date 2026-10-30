"""Report Friday's RAM: the daemon process and everything it started (WebView2, Chrome, claude...).

    .venv\\Scripts\\python -m friday.ramcheck
"""
from __future__ import annotations

import sys

import psutil

from friday.paths import Paths


def measure() -> tuple[list[tuple[str, int, float, float]], float, float]:
    pid = int((Paths().run_dir / "friday.pid").read_text().strip())
    root = psutil.Process(pid)
    procs = [root] + root.children(recursive=True)
    # The venv's python.exe/pythonw.exe is a launcher; include its parent if that is a Friday launcher.
    parent = root.parent()
    if parent and parent.name().lower().startswith("python"):
        procs.insert(0, parent)
    rows, uss_total, rss_total = [], 0.0, 0.0
    for p in procs:
        try:
            mi = p.memory_full_info()
            uss, rss = mi.uss / 2**20, mi.rss / 2**20
        except psutil.Error:
            continue
        rows.append((p.name(), p.pid, uss, rss))
        uss_total += uss
        rss_total += rss
    return rows, uss_total, rss_total


def main() -> int:
    try:
        rows, uss, rss = measure()
    except (FileNotFoundError, psutil.NoSuchProcess, ValueError):
        print("Friday is not running.")
        return 1
    for name, pid, u, r in rows:
        print(f"{name:28} pid {pid:>6}  private {u:7.1f} MB   working set {r:7.1f} MB")
    print(f"{'TOTAL':28} {'':10}  private {uss:7.1f} MB   working set {rss:7.1f} MB   (target < 300 MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
