"""Friday, a personal Windows desktop agent.

Every HTTPS call Friday makes (urllib: Gmail, Gemini, Telegram, research) verifies certificates against the Windows
certificate store via `truststore`, so it keeps working when antivirus HTTPS scanning (e.g. AVG Web Shield) re-signs
traffic with its own root, and when it doesn't. Verification is never turned off.
"""
import os as _os

# numpy's OpenBLAS reserves memory per possible thread (about 550 MB of committed memory on this 24-thread build).
# Friday does no heavy linear algebra in numpy (speech models run in ONNX Runtime / CTranslate2 with their own
# thread pools), so one BLAS thread is enough. Must be set before numpy is first imported.
_os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

try:
    if _os.environ.get("FRIDAY_PANEL") == "1":      # the panel only talks to 127.0.0.1: skip it, opens faster
        raise ImportError("not needed in the panel process")
    import truststore as _truststore

    _truststore.inject_into_ssl()
    TRUSTSTORE = True
except Exception:  # noqa: BLE001 — without it Python's default (which also reads the Windows store) is used
    TRUSTSTORE = False
