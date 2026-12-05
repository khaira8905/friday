"""Phase 48 measurements against the RUNNING Friday (guardian tool, not part of Friday).

  .venv\\Scripts\\python scripts\\perf_scenarios.py idle [seconds]
  .venv\\Scripts\\python scripts\\perf_scenarios.py panel [seconds]   open time, CPU/RAM with the panel open, close
  .venv\\Scripts\\python scripts\\perf_scenarios.py ollama MODEL THREADS [seconds] [--eco]
        a local model answering for `seconds` (Ollama started here with Friday's settings; tokens/s, CPU, RAM)

Prints one JSON line per scenario (also appended to FridayData\\perf\\scenarios.jsonl).
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from friday import instance, perf  # noqa: E402
from friday.paths import Paths  # noqa: E402

PATHS = Paths()
OUT = Path(os.environ["USERPROFILE"]) / "FridayData" / "perf"
user32 = ctypes.windll.user32


def save(row: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    row["t"] = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(OUT / "scenarios.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    print(json.dumps(row))


def idle(seconds: float) -> None:
    r = perf.sample(PATHS.root, PATHS.run_dir, seconds)
    save({"scenario": "idle", "rows": r["rows"], "threads": r["threads"][:5], "system": r["system_cpu"]})


def panel(seconds: float) -> None:
    t0 = time.perf_counter()
    instance.signal_open(PATHS.run_dir, "home")
    hwnd = 0
    while time.perf_counter() - t0 < 30 and not hwnd:
        hwnd = user32.FindWindowW(None, "Friday panel")
        time.sleep(0.02)
    shown = time.perf_counter() - t0
    time.sleep(3)
    r = perf.sample(PATHS.root, PATHS.run_dir, seconds)
    user32.PostMessageW(hwnd, 0x0010, 0, 0)            # WM_CLOSE: the panel process ends, WebView2 with it
    time.sleep(6)
    left = perf.processes(PATHS.root).get("panel", [])
    save({"scenario": "panel", "open_s": round(shown, 2), "rows": r["rows"], "threads": r["threads"][:5],
          "system": r["system_cpu"], "panel_procs_after_close": len(left)})


def ollama(model: str, threads: int, seconds: float, eco: bool) -> None:
    from friday.brain.ollama_server import ollama_exe, port_open, server_env
    env = dict(os.environ, **server_env(2048))
    env.pop("OLLAMA_ORIGINS", None)
    proc = None
    if not port_open("http://127.0.0.1:11434"):
        proc = subprocess.Popen([ollama_exe(), "serve"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=0x08000000)
        for _ in range(80):
            if port_open("http://127.0.0.1:11434"):
                break
            time.sleep(0.25)
    stats = {"tokens": 0, "eval_s": 0.0, "first_token_s": None, "replies": 0}
    stop = time.time() + seconds

    def ask():
        prompt = "Explain in about 150 words why laptops get hot when running AI models."
        while time.time() < stop:
            opts = {"num_ctx": 2048, "num_predict": 200, "temperature": 0}
            if threads > 0:                            # 0 = Ollama's own default (the "before" baseline)
                opts["num_thread"] = threads
            body = {"model": model, "prompt": prompt, "stream": False, "keep_alive": "60s", "options": opts}
            t = time.perf_counter()
            req = urllib.request.Request("http://127.0.0.1:11434/api/generate", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=600) as r:
                d = json.loads(r.read())
            stats["replies"] += 1
            stats["tokens"] += d.get("eval_count", 0)
            stats["eval_s"] += d.get("eval_duration", 0) / 1e9
            if stats["first_token_s"] is None:
                stats["first_token_s"] = round((d.get("load_duration", 0) + d.get("prompt_eval_duration", 0)) / 1e9, 2)
            if eco:
                for p in perf.processes(PATHS.root).get("ollama", []):
                    from friday import power
                    power.set_efficiency(p.pid, True)
            stats["wall_s"] = round(time.perf_counter() - t, 1)

    th = threading.Thread(target=ask, daemon=True)
    th.start()
    time.sleep(8)                                      # past the model load
    r = perf.sample(PATHS.root, PATHS.run_dir, max(10.0, seconds - 12))
    th.join(seconds + 300)
    tps = round(stats["tokens"] / stats["eval_s"], 1) if stats["eval_s"] else 0
    save({"scenario": f"ollama {model} t={threads}{' eco' if eco else ''}", "tok_s": tps, **stats,
          "rows": r["rows"], "system": r["system_cpu"], "temp_c": perf.temperature_c()})
    if proc is not None:
        import psutil
        for p in psutil.Process(proc.pid).children(recursive=True) + [psutil.Process(proc.pid)]:
            try:
                p.terminate()
            except psutil.Error:
                pass


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "idle"
    if what == "idle":
        idle(float(sys.argv[2]) if len(sys.argv) > 2 else 60)
    elif what == "panel":
        panel(float(sys.argv[2]) if len(sys.argv) > 2 else 30)
    elif what == "ollama":
        ollama(sys.argv[2], int(sys.argv[3]), float(sys.argv[4]) if len(sys.argv) > 4 else 60, "--eco" in sys.argv)
