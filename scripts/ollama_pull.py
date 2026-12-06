"""Guardian tool: pull Ollama models through Friday's own `ollama serve` (never the Ollama CLI, which starts the
Ollama tray app on 0.40). Usage: .venv\\Scripts\\python scripts\\ollama_pull.py MODEL [MODEL...] [--max-gb 2]"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from friday.brain.ollama_server import ollama_exe, port_open, server_env  # noqa: E402

HOST = "http://127.0.0.1:11434"


def main(argv: list[str]) -> int:
    max_gb = float(argv[argv.index("--max-gb") + 1]) if "--max-gb" in argv else 2.0
    models = [a for a in argv if not a.startswith("--") and not a.replace(".", "").isdigit()]
    proc = None
    if not port_open(HOST):
        env = dict(os.environ, **server_env())
        env.pop("OLLAMA_ORIGINS", None)
        proc = subprocess.Popen([ollama_exe(), "serve"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=0x08000000)
        for _ in range(80):
            if port_open(HOST):
                break
            time.sleep(0.25)
    failed = 0
    try:
        for m in models:
            req = urllib.request.Request(HOST + "/api/pull", data=json.dumps({"model": m, "stream": True}).encode(),
                                         headers={"Content-Type": "application/json"})
            total = 0
            with urllib.request.urlopen(req, timeout=3600) as r:
                for line in r:
                    d = json.loads(line or b"{}")
                    total = max(total, int(d.get("total") or 0))
                    if total > max_gb * 2 ** 30:
                        print(f"{m}: {total / 2 ** 30:.2f} GB is over the {max_gb} GB limit; stopped", flush=True)
                        failed += 1
                        break
                    if d.get("error"):
                        print(f"{m}: {d['error']}", flush=True)
                        failed += 1
                        break
                    if d.get("status") == "success":
                        print(f"{m}: pulled ({total / 2 ** 30:.2f} GB)", flush=True)
        with urllib.request.urlopen(HOST + "/api/tags", timeout=10) as r:
            for m in json.loads(r.read()).get("models", []):
                print(f"  have {m['name']}: {m['size'] / 2 ** 30:.2f} GB")
    finally:
        if proc is not None:
            import psutil
            for p in psutil.Process(proc.pid).children(recursive=True) + [psutil.Process(proc.pid)]:
                try:
                    p.terminate()
                except psutil.Error:
                    pass
    return 1 if failed else 0          # 2026-12-06: a failed pull used to exit 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
