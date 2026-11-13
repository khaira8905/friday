"""Phase 39: Settings > Speech. Voice list, preview, stop, and the user-clicked download of the Kokoro files.

Only Kokoro's built-in voices can be chosen (ids are checked against the voices file); there is no way to add a voice.
"""
from __future__ import annotations

import threading
from typing import TYPE_CHECKING

from friday import tts
from friday.webapi import get, post

if TYPE_CHECKING:
    from friday.core import Friday

_job = {"running": False, "progress": "", "error": ""}


def _folder(core: "Friday"):
    return core.paths.runtime / "models" / "kokoro"


def _speaker(core: "Friday"):
    return getattr(core.services.get("voice"), "speaker", None)


def _sapi_names() -> list[str]:
    try:
        import pythoncom
        import pyttsx3
        pythoncom.CoInitialize()
        engine = pyttsx3.init()
        out = [v.name for v in engine.getProperty("voices")]
        engine.stop()
        return out
    except Exception:  # noqa: BLE001 — no SAPI voices available
        return []


@get("/api/voices")
def voices(core: "Friday", q: dict) -> dict:
    sp = _speaker(core)
    engine = sp.engine if sp else tts.Engine(_folder(core))
    return {"voices": _sapi_names(), "kokoro": engine.voices(), "installed": engine.available(),
            "loaded": engine.loaded, "fallback": sp.broken if sp else "", "stats": dict(sp.stats) if sp else {},
            "install": dict(_job)}


@post("/api/voice/preview")
def preview(core: "Friday", body: dict) -> dict:
    sp = _speaker(core)
    if sp is None:
        return {"ok": False, "error": "voice is not available in this session"}
    known = {v["id"] for v in sp.engine.voices()}
    opts: dict = {}
    voice, mix = str(body.get("voice") or ""), str(body.get("mix") or "")
    if voice:
        if voice not in known or (mix and mix not in known):
            return {"ok": False, "error": "unknown voice"}
        try:
            opts = {"voice": voice, "mix": mix, "speed": min(2.0, max(0.5, float(body.get("speed") or 1))),
                    "mix_percent": min(100.0, max(0.0, float(body.get("mix_percent") or 0)))}
        except (TypeError, ValueError):
            return {"ok": False, "error": "invalid speed or blend"}
    sp.preview(opts)
    return {"ok": True, "engine": "kokoro" if sp.kokoro_ok() else "sapi"}


@post("/api/voice/stop")
def stop(core: "Friday", body: dict) -> dict:
    sp = _speaker(core)
    return {"ok": True, "stopped": bool(sp and sp.stop("panel"))}


@post("/api/voice/install")
def install(core: "Friday", body: dict) -> dict:
    """The user clicked Download: fetch the two model files (fixed URL, SHA-256 checked) into the runtime folder."""
    from friday import modes
    if modes.offline(core):
        return {"ok": False, "error": "Offline mode is on; switch mode to download the voice"}
    if _job["running"]:
        return {"ok": True, "running": True}
    _job.update(running=True, progress="starting", error="")

    def run() -> None:
        try:
            tts.download(_folder(core), lambda n, got, total: _job.update(
                progress=f"{n}: {got >> 20} of {total >> 20} MB"))
            _job.update(progress="installed")
            sp = _speaker(core)
            if sp:
                sp.broken = ""
        except Exception as e:  # noqa: BLE001 — network or checksum failure: reported in the panel
            from friday import errors
            _job.update(error=errors.explain(e, "downloading the voice"))
        finally:
            _job.update(running=False)
    core.audit.log("voice_install", {"files": list(tts.FILES)}, "-", "user", "clicked in the panel", origin="user")
    threading.Thread(target=run, daemon=True, name="friday-voice-install").start()
    return {"ok": True, "running": True}
