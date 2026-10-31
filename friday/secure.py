"""Encryption at rest with Windows DPAPI (Phase 25): data only this Windows user on this PC can read.

Used for private memories, contacts, clipboard history and any Gmail cache. Secrets (tokens, passwords) still live
only in Windows Credential Manager; this protects ordinary-but-personal data files.
"""
from __future__ import annotations

import ctypes
import json
from ctypes import wintypes
from pathlib import Path
from typing import Any

MAGIC = b"FDP1"


class _BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes) -> _BLOB:
    buf = ctypes.create_string_buffer(data, len(data))
    return _BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))


def _out(b: _BLOB) -> bytes:
    try:
        return ctypes.string_at(b.pbData, b.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(b.pbData)


def protect(data: bytes) -> bytes:
    out = _BLOB()
    if not ctypes.windll.crypt32.CryptProtectData(ctypes.byref(_blob(data)), "Friday", None, None, None, 0x1,
                                                  ctypes.byref(out)):
        raise OSError("DPAPI encryption failed")
    return MAGIC + _out(out)


def unprotect(data: bytes) -> bytes:
    if not data.startswith(MAGIC):
        raise ValueError("not DPAPI data written by Friday")
    out = _BLOB()
    if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(_blob(data[len(MAGIC):])), None, None, None, None,
                                                    0x1, ctypes.byref(out)):
        raise OSError("DPAPI decryption failed (another user or PC?)")
    return _out(out)


def save_json(path: Path, obj: Any) -> None:
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(protect(json.dumps(obj, ensure_ascii=False).encode("utf-8")))
    tmp.replace(path)


def load_json(path: Path, default: Any = None) -> Any:
    path = Path(path)
    if not path.exists():
        return default
    raw = path.read_bytes()
    if not raw.startswith(MAGIC):        # an older plain-JSON file: read it; it is re-encrypted on next save
        return json.loads(raw.decode("utf-8"))
    return json.loads(unprotect(raw).decode("utf-8"))
