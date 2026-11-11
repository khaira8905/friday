"""Phase 37 benchmark: small local models on this laptop, the way Friday uses them.

    .venv\\Scripts\\python scripts\\bench_local.py granite4.1:3b llama3.2:3b lfm3:1.7b [--json out.json]

Starts `ollama serve` with Friday's low-RAM settings (friday/brain/ollama_server.py) unless one is running, then for
each model: cold load time, loaded RAM (Ollama's processes, private bytes, and /api/ps size), warm first-token
time, tokens/s, and 10 Friday tasks (5 chat, 5 tool calls, one of each in Hindi) using Friday's own system prompt and
the same short tool list a real local request gets. Tool calls are only checked, never run. Nothing leaves the
laptop.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psutil  # noqa: E402

HOST = "http://127.0.0.1:11434"
MIN_FREE_GB = 1.5          # abort a model's run if free RAM drops below this
GB = 2 ** 30


def free_gb() -> float:
    return psutil.virtual_memory().available / GB


def ollama_procs() -> list:
    return [p for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower().startswith(("ollama", "llama"))]
CHAT = [   # (prompt, check on the reply text)
    ("What is the capital of Australia? Answer in one word.", lambda t: "canberra" in t.lower()),
    ("What is 17 times 23? Reply with just the number.", lambda t: "391" in t),
    ("Translate 'good morning' into French. Just the translation.", lambda t: "bonjour" in t.lower()),
    ("Give me one short tip for studying for an exam, in one sentence.", lambda t: 15 < len(t) < 400),
    ("मुझे पढ़ाई के लिए एक छोटा सुझाव हिंदी में दो।", lambda t: len(re.findall(r"[ऀ-ॿ]", t)) >= 10),
]
TOOLS = [  # (prompt, tool expected, check on its arguments)
    ("What time is it right now?", "time_now", lambda a: True),
    ("Open Notepad.", "open_app", lambda a: "notepad" in json.dumps(a).lower()),
    ("Remind me to call mom at 6 pm today.", "reminder_add", lambda a: "mom" in json.dumps(a).lower()),
    ("Remember that my locker key is in the blue notebook.", "remember", lambda a: "blue" in json.dumps(a).lower()),
    ("कल सुबह 8 बजे मुझे गणित की परीक्षा के लिए याद दिलाना।", "reminder_add", lambda a: len(json.dumps(a)) > 10),
]


def post(path: str, body: dict, timeout: float = 900) -> dict:
    req = urllib.request.Request(HOST + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def get(path: str) -> dict:
    with urllib.request.urlopen(HOST + path, timeout=10) as r:
        return json.loads(r.read())


def ollama_ram() -> tuple[float, float]:
    rss = priv = 0
    for p in psutil.process_iter(["name"]):
        try:
            if (p.info["name"] or "").lower().startswith(("ollama", "llama")):
                m = p.memory_full_info()
                rss += m.rss
                priv += getattr(m, "private", m.uss)
        except psutil.Error:
            continue
    return round(rss / 2 ** 20), round(priv / 2 ** 20)


def unload_all() -> None:
    for m in get("/api/ps").get("models") or []:
        post("/api/generate", {"model": m["name"], "keep_alive": 0})
    for _ in range(50):
        if not get("/api/ps").get("models"):
            return
        time.sleep(0.2)


def sandbox_core():
    from friday.core import Friday
    from friday.paths import ROOT, Paths
    base = Path(tempfile.mkdtemp(prefix="bench"))
    home = base / "home"
    folders = {k: home / v for k, v in {"Home": "", "Documents": "Documents", "Downloads": "Downloads",
                                         "Desktop": "Desktop", "LocalAppData": "AppData/Local"}.items()}
    for p in folders.values():
        p.mkdir(parents=True, exist_ok=True)
    root = base / "R"
    (root / "config").mkdir(parents=True)
    (root / "friday").mkdir()
    for n in ("policy.yaml", "friday.yaml"):
        shutil.copy(ROOT / "config" / n, root / "config" / n)
    paths = Paths(root=root, folders=folders)
    paths.ensure()
    return Friday(paths, start_worker=False)


TASK_TIMEOUT_S = 240        # a task that takes longer counts as failed (it doesn't stop the run)


def ask(model: str, opts: dict, system: str, prompt: str, tools: list) -> tuple[dict, float]:
    t0 = time.time()
    try:
        r = post("/api/chat", {"model": model, "stream": False, "keep_alive": "10m", "tools": tools,
                               "options": {**opts, "num_predict": 300},     # replies capped: no endless generation
                               "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]},
                 timeout=TASK_TIMEOUT_S)
    except (TimeoutError, OSError) as e:
        if free_gb() < MIN_FREE_GB:
            raise
        r = {"message": {"content": ""}, "error": f"no answer in {TASK_TIMEOUT_S} s ({type(e).__name__})"}
    return r, round(time.time() - t0, 1)


def bench(model: str, core, opts: dict) -> dict:
    from friday.brain.base import SYSTEM_PROMPT
    from friday.brain.local_tools import select
    from friday.brain.ollama import LOCAL_NOTE
    every = core.brains["local"].tools()
    system = SYSTEM_PROMPT + LOCAL_NOTE
    unload_all()
    idle_rss, idle_priv = ollama_ram()
    t0 = time.time()
    post("/api/chat", {"model": model, "messages": [{"role": "user", "content": "Say OK."}], "stream": False,
                       "keep_alive": "10m", "options": opts})
    cold = time.time() - t0
    ps = next((m for m in get("/api/ps").get("models") or [] if m["name"] == model), {})
    rss, priv = ollama_ram()
    req = urllib.request.Request(HOST + "/api/chat", json.dumps({
        "model": model, "messages": [{"role": "user", "content": "Write two sentences about the monsoon in India."}],
        "stream": True, "keep_alive": "10m", "options": opts}).encode(), {"Content-Type": "application/json"})
    t0, first, final = time.time(), None, {}
    with urllib.request.urlopen(req, timeout=900) as resp:
        for line in resp:
            c = json.loads(line or b"{}")
            if first is None and (c.get("message") or {}).get("content"):
                first = time.time() - t0
            if c.get("done"):
                final = c
    tps = final.get("eval_count", 0) / max(final.get("eval_duration", 1) / 1e9, 1e-9)
    results = []
    for prompt, check in CHAT:
        r, s = ask(model, opts, system, prompt, select(every, prompt))
        msg = r.get("message") or {}
        text = (msg.get("content") or "").strip()
        results.append({"kind": "chat", "prompt": prompt, "ok": bool(text) and check(text), "s": s,
                        "prompt_tokens": r.get("prompt_eval_count"), "reply": text[:160],
                        "got": [c["function"]["name"] for c in msg.get("tool_calls") or []]})
    for prompt, want, check in TOOLS:
        r, s = ask(model, opts, system, prompt, select(every, prompt))
        calls = (r.get("message") or {}).get("tool_calls") or []
        got = [(c["function"]["name"], c["function"].get("arguments") or {}) for c in calls]
        ok = any(n == want and check(a if isinstance(a, dict) else {}) for n, a in got)
        results.append({"kind": "tool", "prompt": prompt, "ok": ok, "s": s, "want": want,
                        "prompt_tokens": r.get("prompt_eval_count"), "got": [{"name": n, "args": a} for n, a in got],
                        "reply": ((r.get("message") or {}).get("content") or "")[:160]})
    unload_all()
    return {"model": model, "cold_load_s": round(cold, 1), "ps_size_mb": round((ps.get("size") or 0) / 2 ** 20),
            "ollama_rss_mb": rss, "ollama_private_mb": priv, "idle_rss_mb": idle_rss, "idle_private_mb": idle_priv,
            "first_token_s": round(first or 0, 2), "tokens_per_s": round(tps, 1),
            "chat_pass": sum(r["ok"] for r in results if r["kind"] == "chat"),
            "tool_pass": sum(r["ok"] for r in results if r["kind"] == "tool"),
            "task_s": round(sum(r["s"] for r in results) / len(results), 1), "tasks": results}


def run_one(model: str, core, opts: dict) -> dict:
    """One model with its own `ollama serve`: free-RAM check first, watchdog during, server fully stopped after."""
    import threading
    from friday.brain.ollama_server import OllamaServer
    if ollama_procs():
        raise SystemExit("another Ollama is running; stop it first so each model gets a fresh server")
    srv = OllamaServer(core, host=HOST)
    print("ollama:", srv.ensure(), flush=True)
    if not srv.ours():
        raise SystemExit("couldn't start Friday's own ollama serve")
    stop, low = threading.Event(), {}
    try:
        size = next((m.get("size", 0) for m in get("/api/tags").get("models") or [] if m["name"] == model), 0) / GB
        need = size + MIN_FREE_GB
        print(f"free RAM {free_gb():.1f} GB, model {size:.1f} GB on disk, need {need:.1f} GB", flush=True)
        if free_gb() < need:
            return {"model": model, "aborted": f"not enough free RAM before loading ({free_gb():.1f} GB < {need:.1f} GB)"}

        def watch():
            while not stop.wait(0.5):
                f = free_gb()
                low["min"] = min(low.get("min", 99.0), f)
                if f < MIN_FREE_GB:
                    low["hit"] = round(f, 2)
                    srv.stop()                               # unloads the model at once; the request then fails
                    return
        threading.Thread(target=watch, daemon=True).start()
        try:
            row = bench(model, core, opts)
        except Exception:  # noqa: BLE001
            if "hit" in low:
                return {"model": model, "aborted": f"free RAM fell to {low['hit']} GB (< {MIN_FREE_GB} GB); stopped"}
            raise
        row["min_free_gb"] = round(low.get("min", free_gb()), 2)
        return row
    finally:
        stop.set()
        srv.stop()
        for _ in range(40):
            if not ollama_procs():
                break
            time.sleep(0.25)
        print("ollama stopped:", not ollama_procs(), f"free RAM {free_gb():.1f} GB", flush=True)


def main(argv: list[str]) -> int:
    out = None
    if "--json" in argv:
        out = argv[argv.index("--json") + 1]
        argv = [a for a in argv if a not in ("--json", out)]
    models = argv or ["granite4.1:3b", "llama3.2:3b", "lfm3:1.7b"]
    core = sandbox_core()
    opts = {"num_ctx": 4096, "temperature": 0}
    rows = []
    try:
        for m in models:
            print(f"--- {m}", flush=True)
            row = run_one(m, core, opts)
            rows.append(row)
            print(json.dumps({k: v for k, v in row.items() if k != "tasks"}), flush=True)
            for t in row.get("tasks", []):
                print(f"   {'PASS' if t['ok'] else 'fail'} {t['kind']:4} {t['s']:6}s  {t['prompt'][:46]}  "
                      f"{json.dumps(t.get('got'), ensure_ascii=False)[:90]}  {t.get('reply', '')[:50]!r}", flush=True)
    finally:
        pass
    if out:
        Path(out).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
