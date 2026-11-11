"""Local models on disk (Phase 37): list them with their size, and remove one (confirm-tier, user only).

local_model_remove is in policy.yaml's confirm list (added 2026-11-06 at the user's request). It is never shown to
any brain (claude=False, gemini=False; the local brain uses the claude list), so only the user's own click in the
Mode tab can start it, and the approval card shows the model and how much disk it frees.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import TYPE_CHECKING

from friday.tools.base import Assessment, S, ToolError, tool

if TYPE_CHECKING:
    from friday.core import Friday

NAME_RX = re.compile(r"^[a-z0-9][a-z0-9._\-/]*(:[a-z0-9._\-]+)?$")
GB = 1024 ** 3


def _req(core: "Friday", path: str, body: dict | None = None, method: str = "GET", timeout: float = 5) -> dict:
    host = core.brains["local"].host
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(host + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        raise ToolError(f"Ollama said {e.code}: {e.read().decode('utf-8', 'replace')[:200]}") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise ToolError(f"Ollama isn't running ({e}); pick a local mode first") from None


def listing(core: "Friday") -> dict:
    """Models on disk with size, Friday's name for them, and whether they're loaded now."""
    from friday import modes
    kinds = {m: k for k, m in modes.local_models(core).items() if k in modes.LOCAL_LABELS}
    tags = _req(core, "/api/tags").get("models") or []
    try:
        loaded = {m.get("name") for m in _req(core, "/api/ps").get("models") or []}
    except ToolError:
        loaded = set()
    current = core.brains["local"].model
    rows = []
    for m in sorted(tags, key=lambda m: -int(m.get("size") or 0)):
        name = m.get("name") or m.get("model") or ""
        kind = kinds.get(name, "")
        rows.append({"name": name, "size_gb": round(int(m.get("size") or 0) / GB, 2),
                     "label": modes.LOCAL_LABELS.get(kind, ""), "heavy": kind in modes.HEAVY,
                     "loaded": name in loaded, "current": name == current,
                     "params": (m.get("details") or {}).get("parameter_size", ""),
                     "quant": (m.get("details") or {}).get("quantization_level", "")})
    return {"models": rows, "total_gb": round(sum(r["size_gb"] for r in rows), 2)}


def _assess(args: dict, core: "Friday") -> Assessment:
    name = str(args.get("name", ""))
    try:
        size = next((m["size_gb"] for m in listing(core)["models"] if m["name"] == name), None)
    except ToolError:
        size = None
    return Assessment(tier="confirm", title=f"Remove the local model {name}",
                      payload={"model": name, "frees": f"{size:g} GB of disk" if size is not None else "unknown",
                               "note": "You can download it again later with: ollama pull " + name})


@tool("local_model_remove", "Remove a downloaded local (Ollama) model from disk. User only, asks first.",
      {"name": S}, ["name"], assess=_assess, claude=False, gemini=False)
def local_model_remove(args: dict, core: "Friday"):
    name = str(args.get("name", "")).strip()
    if not NAME_RX.match(name):
        raise ToolError("that isn't a model name")
    names = {m["name"] for m in listing(core)["models"]}
    if name not in names:
        raise ToolError(f"{name} isn't downloaded")
    if name == core.brains["local"].model:
        raise ToolError(f"{name} is the model local mode uses now; pick another one in the Mode tab first")
    _req(core, "/api/delete", {"model": name}, method="DELETE", timeout=60)
    return f"Removed {name}."
