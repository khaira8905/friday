"""Local brain: Ollama on this laptop (Local and Offline modes).

- Talks only to 127.0.0.1 / localhost (refuses any other host), so prompts, files, emails and memories never
  leave the laptop. Full data access like Claude mode; same tools, tiers and audit log.
- RAM guard: before loading the model, free RAM must be at least the budget (local.ram_budget_gb, default 4)
  + 1.5 GB, and the model must fit the budget. The heavy model (Local: Qwen) also needs 7.5 GB free
  (local.qwen_min_free_gb). keep_alive 2 minutes so it unloads when idle (Phase 37). The context (num_ctx) is
  capped at local.ctx (default 4096) and by what is left of the budget after the model's weights.
- Phase 37: Friday starts `ollama serve` itself when needed, with low-RAM settings, and stops it after 5 idle
  minutes (friday/brain/ollama_server.py).
- Replies stream: partial text is emitted as core event "partial" for the panel.
Standard library only.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from typing import TYPE_CHECKING
from urllib.parse import urlparse

import psutil

from friday.brain.base import REFUSAL_RX, SYSTEM_PROMPT, BrainResult, build_prompt

if TYPE_CHECKING:
    from friday.core import Friday, Task

GB = 1024 ** 3
DEFAULT_MODEL = "granite4.1:3b"     # = modes.LOCAL_MODELS["light"] (Phase 37 benchmark)
HEADROOM_GB = 1.5
KEEP_ALIVE = "2m"
HEAVY_MIN_FREE_GB = 7.5
MAX_ROUNDS = 12
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
LOCAL_NOTE = """

You are running as Friday's local brain on the user's own laptop. Tools are named without any prefix.
Keep replies short. If a task is too hard for you, say so plainly."""


class OllamaError(Exception):
    pass


def local_ram_mb() -> float:
    """RAM used by Ollama's processes (server + model runner), for the orb and panel."""
    total = 0
    for p in psutil.process_iter(["name"]):          # Round 9b: names first; memory only for Ollama's own processes
        try:                                          # (reading every process's memory took ~5 s on this laptop)
            if (p.info["name"] or "").lower().startswith(("ollama", "llama")):
                total += p.memory_info().rss
        except (psutil.Error, AttributeError):
            continue
    return round(total / 1024 / 1024, 1)


class OllamaBrain:
    name = "local"

    def __init__(self, core: "Friday"):
        self.core = core
        self.histories: dict[str, tuple[list[dict], float]] = {}

    # ---- settings ----------------------------------------------------------------------------------
    @property
    def host(self) -> str:
        h = str(self.core.settings.get("local.host", "http://127.0.0.1:11434")).rstrip("/")
        if urlparse(h).hostname not in LOCAL_HOSTS:
            raise OllamaError("local.host must be on this laptop (127.0.0.1); nothing may leave it in Local mode")
        return h

    @property
    def model(self) -> str:
        return str(self.core.settings.get("local.model", DEFAULT_MODEL))

    @property
    def budget_gb(self) -> float:
        return float(self.core.settings.get("local.ram_budget_gb", 4))

    # ---- HTTP ---------------------------------------------------------------------------------------
    def _get(self, path: str, timeout: float = 3) -> dict:
        from friday.brain.ollama_server import port_open
        if not port_open(self.host):           # Round 9b: a closed port answers in 0.3 s, not ~1.8 s per call
            raise OllamaError("Ollama isn't running or isn't installed")
        try:
            with urllib.request.urlopen(self.host + path, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as e:
            raise OllamaError("Ollama isn't running or isn't installed") from None   # plain words, no raw error

    def _model_entry(self) -> dict | None:
        want = self.model if ":" in self.model else self.model + ":latest"
        for m in self._get("/api/tags").get("models") or []:
            if m.get("name") in (want, self.model) or m.get("model") in (want, self.model):
                return m
        return None

    def ready(self) -> bool:
        return self.status()[0]

    def status(self) -> tuple[bool, str]:
        try:
            if self._model_entry() is None:
                return False, f"the model {self.model} isn't downloaded yet (ollama pull {self.model})"
        except OllamaError as e:
            return False, str(e)
        return True, ""

    def loaded(self) -> bool:
        try:
            names = {m.get("name") for m in self._get("/api/ps").get("models") or []}
        except OllamaError:
            return False
        return self.model in names or self.model + ":latest" in names

    def real_size(self, entry: dict) -> int:
        """The model's size in RAM: what Ollama reported the last time it was loaded (weights + runtime), if known,
        else the download size. Recorded after each load in state "local_loaded_sizes"."""
        seen = (self.core.state.get("local_loaded_sizes") or {}).get(self.model, 0)
        return max(int(entry.get("size") or 0), int(seen or 0))

    def remember_loaded_size(self) -> None:
        try:
            for m in self._get("/api/ps").get("models") or []:
                if m.get("name") in (self.model, self.model + ":latest") and m.get("size"):
                    sizes = dict(self.core.state.get("local_loaded_sizes") or {})
                    sizes[self.model] = int(m["size"])
                    self.core.state.set("local_loaded_sizes", sizes)
        except OllamaError:
            pass

    def ram_check(self, size_bytes: int) -> str:
        """'' if the model may load, else the reason to give the user."""
        from friday import modes
        size_gb = size_bytes / GB
        if modes.local_kind(self.core) in modes.HEAVY:
            need_heavy = float(self.core.settings.get("local.qwen_min_free_gb", HEAVY_MIN_FREE_GB))
            free = psutil.virtual_memory().available / GB
            if free < need_heavy:
                return (f"Local: Qwen ({self.model}) is heavy: it needs at least {need_heavy:g} GB free and "
                        f"{free:.1f} GB is free. Use Local: light, or close some apps.")
        if size_gb > self.budget_gb:
            return (f"The local model ({self.model}, {size_gb:.1f} GB) is bigger than your RAM budget "
                    f"({self.budget_gb:g} GB). Raise the budget in the panel or pick a smaller model.")
        free_gb = psutil.virtual_memory().available / GB
        need = self.budget_gb + HEADROOM_GB
        if free_gb < need:
            return (f"Not enough free RAM to load the local model: {free_gb:.1f} GB free, I need "
                    f"{need:.1f} GB (budget {self.budget_gb:g} GB + {HEADROOM_GB} GB headroom). "
                    "Close some apps, or say 'switch to Claude'.")
        return ""

    def num_ctx(self, size_bytes: int) -> int:
        """Context length that keeps weights + KV cache inside the budget (estimate, configurable)."""
        per_1k = float(self.core.settings.get("local.kv_gb_per_1k_tokens", 0.1))
        left = self.budget_gb - size_bytes / GB - 0.5           # 0.5 GB runtime overhead
        ctx = int(max(0.0, left) / per_1k) * 1024
        cap = int(self.core.settings.get("local.ctx", 4096) or 4096)          # Phase 37: 4096 unless edited
        return max(2048, min(ctx - ctx % 1024, cap, int(self.core.settings.get("local.max_ctx", 32768))))

    def _stream(self, body: dict, task: "Task") -> dict:
        """POST /api/chat with stream=True; returns the final assistant message. Watches the kill switch."""
        out: dict = {"content": "", "tool_calls": []}
        err: list = []

        def go():
            req = urllib.request.Request(self.host + "/api/chat", data=json.dumps(body).encode("utf-8"),
                                         headers={"Content-Type": "application/json"}, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=300) as r:
                    last = 0.0
                    for raw in r:
                        if self.core.cancel_event.is_set():
                            return
                        chunk = json.loads(raw.decode("utf-8") or "{}")
                        if chunk.get("error"):
                            raise OllamaError(chunk["error"])
                        msg = chunk.get("message") or {}
                        out["content"] += msg.get("content") or ""
                        out["tool_calls"] += msg.get("tool_calls") or []
                        if out["content"] and time.time() - last > 0.15:
                            last = time.time()
                            self.core.emit("partial", task=task.id, text=out["content"])
                    if out["content"]:
                        self.core.emit("partial", task=task.id, text=out["content"])   # final, unthrottled
            except urllib.error.HTTPError as e:
                err.append(OllamaError(f"Ollama error {e.code}: {e.read().decode('utf-8', 'replace')[:300]}"))
            except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, OllamaError) as e:
                err.append(e if isinstance(e, OllamaError) else OllamaError(f"Ollama not reachable: {e}"))

        t = threading.Thread(target=go, daemon=True, name="friday-ollama")
        t.start()
        while t.is_alive():
            t.join(0.2)
            if self.core.cancel_event.is_set():
                raise InterruptedError
        if err:
            raise err[0]
        return out

    # ---- conversation -------------------------------------------------------------------------------
    def tools(self) -> list[dict]:
        from friday.server import tool_list
        return [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                  "parameters": t["inputSchema"]}}
                for t in tool_list(self.core, brain="local")]

    def run(self, task: "Task") -> BrainResult:
        core = self.core
        from friday.brain import ollama_server
        srv = ollama_server.get(core)
        how = srv.ensure()                                     # Phase 37: start ollama serve only when needed
        if how not in ("running", "started", "external"):
            return BrainResult(False, error=how, model=self.model)
        try:
            entry = self._model_entry()
            if entry is None:
                return BrainResult(False, error=f"the local model {self.model} isn't downloaded", model=self.model)
            size = self.real_size(entry)
            if not self.loaded():
                why = self.ram_check(size)
                if why:
                    return BrainResult(True, text=why, model=self.model)
            ctx = self.num_ctx(size)
        except OllamaError as e:
            return BrainResult(False, error=str(e), model=self.model)
        hist, last = self.histories.get(task.channel, ([], 0.0))
        idle = float(core.settings.get("brain.session_idle_minutes", 30)) * 60
        messages = [{"role": "system", "content": SYSTEM_PROMPT + LOCAL_NOTE}]
        messages += hist[-16:] if hist and time.time() - last < idle else []
        messages.append({"role": "user", "content": build_prompt(core, task, "local")})
        task.tried.append(f"local {self.model} (num_ctx {ctx})")
        from friday.brain.local_tools import select
        no_tools = bool(task.flags.get("no_tools"))           # Round 9b: text-only calls (heartbeat, dictation)
        every, used = ([] if no_tools else self.tools()), set()
        try:
            for _ in range(MAX_ROUNDS):
                tools = select(every, task.text, keep=used) if every else []   # Phase 37: short list for 4096 ctx
                srv.touch()
                core.count_usage("local")
                msg = self._stream({"model": self.model, "messages": messages, "tools": tools, "stream": True,
                                    "keep_alive": KEEP_ALIVE, "options": {"num_ctx": ctx}}, task)
                messages.append({"role": "assistant", "content": msg["content"], "tool_calls": msg["tool_calls"]}
                                if msg["tool_calls"] else {"role": "assistant", "content": msg["content"]})
                if no_tools:
                    msg["tool_calls"] = []                     # a tool call it made up anyway is never run
                if not msg["tool_calls"]:
                    self.remember_loaded_size()
                    text = msg["content"].strip()
                    self.histories[task.channel] = ([m for m in messages[1:] if m["role"] != "tool"][-16:],
                                                    time.time())
                    if not no_tools:
                        from friday import convo
                        convo.after_turn(core, self, task.channel)   # Phase 43: compress long conversations
                    return BrainResult(bool(text), text=text, error="" if text else "empty reply", model=self.model,
                                       refused=bool(REFUSAL_RX.search(text[:200])))
                for call in msg["tool_calls"]:
                    fn = call.get("function") or {}
                    name, args = fn.get("name", ""), fn.get("arguments") or {}
                    used.add(name)
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except json.JSONDecodeError:
                            args = {}
                    task.tried.append(f"local -> {name}")
                    r = core.gate.call(name, dict(args), origin="brain:local", channel=task.channel)
                    text = "\n".join(c.get("text", "") for c in r["content"] if c.get("type") == "text") or "Done."
                    if any(c.get("type") == "image" for c in r["content"]):
                        text += "\n(An image was returned; the local model can't see images.)"
                    messages.append({"role": "tool", "tool_name": name,
                                     "content": text if r["ok"] else f"ERROR: {text}"})
                if core.cancel_event.is_set():
                    return BrainResult(False, error="cancelled", model=self.model)
            return BrainResult(False, error=f"the local model used more than {MAX_ROUNDS} tool rounds",
                               model=self.model)
        except InterruptedError:
            return BrainResult(False, error="cancelled", model=self.model)
        except OllamaError as e:
            return BrainResult(False, error=str(e), model=self.model)

    def cancel(self) -> None:
        pass  # run() watches core.cancel_event
