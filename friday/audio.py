"""One lock around every audio stream Friday opens or closes (fix of 2026-12-06).

Friday's daemon crashed inside PortAudio (libportaudio64bit.dll, access violation) while speech, the barge-in
microphone, push-to-talk and (when on) the wake/clap listener could open, start, stop and close streams on different
threads at the same moment, and push-to-talk's stop() could run twice at once (the silence timer and the hotkey) and
close the same stream twice. PortAudio is not safe for that. Every stream now opens and closes through here, one at a
time, and close() is safe to call twice. Reading and writing audio are not locked (that is safe and must stay fast).
"""
from __future__ import annotations

import threading

LOCK = threading.RLock()


def open_output(samplerate: int, channels: int = 1, dtype: str = "float32"):
    import sounddevice as sd
    with LOCK:
        s = sd.OutputStream(samplerate=samplerate, channels=channels, dtype=dtype)
        s.start()
        return s


def open_input(**kwargs):
    import sounddevice as sd
    with LOCK:
        s = sd.InputStream(**kwargs)
        s.start()
        return s


def close(stream) -> None:
    """Stop and close a stream once; a second call, a None or an already-broken stream is fine."""
    if stream is None:
        return
    with LOCK:
        if getattr(stream, "_friday_closed", False):
            return
        try:
            stream._friday_closed = True
        except AttributeError:
            pass
        for step in ("stop", "close"):
            try:
                getattr(stream, step)()
            except Exception:  # noqa: BLE001 — a device that vanished, or a stream PortAudio already closed
                pass
