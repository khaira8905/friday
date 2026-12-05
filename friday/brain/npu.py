"""Phase 49: "Local: NPU". A small INT4 model on the Intel AI Boost NPU through OpenVINO GenAI (experimental, behind
the `local.npu` setting, off by default).

Model: OpenVINO/Qwen2.5-1.5B-Instruct-int4-ov (INT4_SYM, group 128, the format the NPU accepts; Qwen2.5-1B/1.5B is on
Intel's NPU list since OpenVINO 2026.0). Downloaded once into %LOCALAPPDATA%\\Friday\\models\\npu\\<name>, every large
file checked against the SHA-256 Hugging Face publishes. Text only: OpenVINO GenAI's pipeline has no tool calling, so
NPU answers are chat only (no tools), and requests that need tools go to Claude through smart routing. The pipeline is
loaded on first use and dropped after 60 idle seconds; nothing leaves the laptop.
"""
from __future__ import annotations

import gc
import hashlib
import json
import os
import threading
import time
import urllib.request
from pathlib import Path

REPO = "OpenVINO/Qwen2.5-1.5B-Instruct-int4-ov"
NAME = "qwen2.5-1.5b-instruct-int4-ov"
UA = {"User-Agent": "friday-local"}
IDLE_S = 60.0


def model_dir(runtime: Path) -> Path:
    return Path(runtime) / "models" / "npu" / NAME


def installed(runtime: Path) -> bool:
    d = model_dir(runtime)
    return (d / "openvino_model.xml").exists() and (d / "openvino_model.bin").exists() and (d / ".complete").exists()


def device_ok() -> tuple[bool, str]:
    """Is an NPU usable by OpenVINO here? (Never updates or installs a driver.)"""
    try:
        import openvino as ov
    except ImportError:
        return False, "OpenVINO isn't installed (pip install openvino-genai)"
    try:
        c = ov.Core()
        if "NPU" not in c.available_devices:
            return False, "no NPU visible to OpenVINO (driver missing or too old)"
        return True, f"{c.get_property('NPU', 'FULL_DEVICE_NAME')} (arch {c.get_property('NPU', 'DEVICE_ARCHITECTURE')})"
    except Exception as e:  # noqa: BLE001
        return False, f"the NPU driver refused OpenVINO: {str(e)[:160]}"


def download(runtime: Path, log=print) -> Path:
    """Fetch the model files from Hugging Face (public, no login) and check the large ones' SHA-256."""
    d = model_dir(runtime)
    d.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(urllib.request.Request(f"https://huggingface.co/api/models/{REPO}?blobs=true",
                                                       headers=UA), timeout=60) as r:
        info = json.loads(r.read())
    for f in info["siblings"]:
        name = f["rfilename"]
        if "/" in name or name.startswith(".") or name.endswith(".md"):
            continue
        dest = d / name
        want = (f.get("lfs") or {}).get("sha256")
        if dest.exists() and dest.stat().st_size == f.get("size") and (not want or _sha(dest) == want):
            continue
        log(f"downloading {name} ({(f.get('size') or 0) / 2 ** 20:.0f} MB)")
        tmp = dest.with_suffix(dest.suffix + ".part")
        for attempt in range(3):                           # a dropped connection gets two more tries
            req = urllib.request.Request(f"https://huggingface.co/{REPO}/resolve/main/{name}", headers=UA)
            try:
                with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as out:
                    while chunk := r.read(1 << 20):
                        out.write(chunk)
            except OSError as e:
                log(f"  {name}: {e}; retrying")
                continue
            if tmp.stat().st_size == f.get("size", tmp.stat().st_size) and (not want or _sha(tmp) == want):
                break
            log(f"  {name}: incomplete or wrong checksum; retrying")
        else:
            tmp.unlink(missing_ok=True)
            raise ValueError(f"{name}: checksum mismatch after 3 tries, refused")
        os.replace(tmp, dest)
    (d / ".complete").write_text(time.strftime("%Y-%m-%d %H:%M"), encoding="utf-8")
    return d


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


class NpuModel:
    """Loaded on demand; generate() is serialised; dropped after IDLE_S without use."""

    def __init__(self, runtime: Path, device: str = "NPU"):
        self.dir, self.device = model_dir(runtime), device
        self.pipe = None
        self.last = 0.0
        self.load_s = 0.0
        self._lock = threading.Lock()

    def load(self):
        if self.pipe is None:
            import openvino_genai as og
            t = time.perf_counter()
            cfg = {"MAX_PROMPT_LEN": 1024, "MIN_RESPONSE_LEN": 256} if self.device == "NPU" else {}
            self.pipe = og.LLMPipeline(str(self.dir), self.device, **cfg)
            self.load_s = time.perf_counter() - t
        self.last = time.time()
        return self.pipe

    def generate(self, prompt: str, max_new_tokens: int = 200, on_text=None) -> dict:
        with self._lock:
            pipe = self.load()
            import openvino_genai as og
            cfg = og.GenerationConfig()
            cfg.max_new_tokens = max_new_tokens
            parts: list[str] = []
            first: list[float] = []
            t = time.perf_counter()

            def streamer(piece: str) -> bool:
                if not first:
                    first.append(time.perf_counter() - t)
                parts.append(piece)
                if on_text:
                    on_text("".join(parts))
                return False                                 # False = keep going

            pipe.start_chat()
            try:
                pipe.generate(prompt, cfg, streamer)
            finally:
                pipe.finish_chat()
            self.last = time.time()
            text = "".join(parts)
            return {"text": text.strip(), "first_s": round(first[0], 2) if first else None,
                    "seconds": round(time.perf_counter() - t, 2), "pieces": len(parts)}

    def maybe_unload(self) -> bool:
        if self.pipe is not None and time.time() - self.last > IDLE_S and not self._lock.locked():
            self.pipe = None
            gc.collect()
            return True
        return False


# ---- the brain side: "Local: NPU" answers (text only) ------------------------------------------------------------
MODEL_ID = "npu:qwen2.5-1.5b"
NPU_NOTE = """

You are running on the user's laptop NPU without tools. Answer from what you know, briefly. If the request needs a tool
(files, mail, the web, messages, Amizone), say in one sentence that Local: NPU can't do that and Claude can."""


def get(core) -> "NpuModel":
    if "npu" not in core.services:
        m = NpuModel(core.paths.runtime)
        core.services["npu"] = m
        core.on("tick", lambda **_: m.maybe_unload())
    return core.services["npu"]


def status(core) -> tuple[bool, str]:
    if not core.settings.get("local.npu", False):
        return False, "Local: NPU is off (experimental; turn it on in Settings > Models & usage)"
    if not installed(core.paths.runtime):
        return False, "the NPU model isn't downloaded yet"
    return device_ok()


def run(core, task):
    """One text-only answer on the NPU, streamed to the panel like the other brains."""
    from friday.brain.base import SYSTEM_PROMPT, BrainResult, build_prompt
    ok, why = status(core)
    if not ok:
        return BrainResult(False, error=why, model=MODEL_ID)
    prompt = SYSTEM_PROMPT + NPU_NOTE + "\n\n" + build_prompt(core, task, "local")
    core.count_usage("local")
    try:
        r = get(core).generate(prompt, 300, on_text=lambda t: core.emit("partial", task=task.id, text=t))
    except Exception as e:  # noqa: BLE001 — a driver or compile failure is reported, never crashes Friday
        return BrainResult(False, error=f"the NPU couldn't run the model: {str(e)[:200]}", model=MODEL_ID)
    task.tried.append(f"npu {MODEL_ID} ({r['seconds']} s)")
    return BrainResult(bool(r["text"]), text=r["text"], error="" if r["text"] else "empty reply", model=MODEL_ID)
