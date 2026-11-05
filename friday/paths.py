"""Filesystem locations for Friday."""
from __future__ import annotations

import ctypes
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

_KNOWN_FOLDERS = {
    "Documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
    "Downloads": "374DE290-123F-4565-9164-39C4925E467B",
    "Desktop": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641",
    "LocalAppData": "F1B32785-6FBA-4FCF-9D55-7B8E7F157091",
    "Home": "5E6C858F-0E22-4760-9AFE-EA3317B67173",
}


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def known_folder(name: str) -> Path:
    """Real location of a Windows known folder (handles OneDrive redirection)."""
    return known_folder_id(_KNOWN_FOLDERS[name], name)


def known_folder_id(folder_id: str, name: str = "") -> Path:
    """SHGetKnownFolderPath for a KNOWNFOLDERID (also used for OneDrive's root, friday/onedrive.py)."""
    u = uuid.UUID(folder_id)
    guid = _GUID(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:]))
    out = ctypes.c_wchar_p()
    hr = ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out))
    if hr != 0:
        raise OSError(f"SHGetKnownFolderPath({name or folder_id}) failed: {hr & 0xFFFFFFFF:#x}")
    try:
        return Path(out.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(out)


class Paths:
    def __init__(self, root: Path | None = None, folders: dict[str, Path] | None = None,
                 runtime: Path | None = None):
        self.root = Path(root or ROOT)
        self.config = self.root / "config"
        self.policy_file = self.config / "policy.yaml"
        self.settings_file = self.config / "friday.yaml"
        self.data = self.root / "data"
        self.logs = self.root / "logs"
        self.escalations = self.root / "escalations"
        self.screens = self.root / "screens"
        self.routines = self.root / "routines"
        self.schedules_file = self.root / "schedules.yaml"
        self.folders = {k: Path(v) for k, v in (folders or {n: known_folder(n) for n in _KNOWN_FOLDERS}).items()}
        self.folders["FridayRoot"] = self.root
        # Friday's own files (backups, screenshots, its write zone) live outside OneDrive (2026-11-01, user request):
        # Documents is often redirected into OneDrive, which would sync them to the cloud.
        self.folders.setdefault("FridayData", self.folders["Home"] / "FridayData")
        self.runtime = Path(runtime or self.folders["LocalAppData"] / "Friday")
        self.chrome_profile = self.runtime / "chrome-profile"
        self.brave_profile = self.runtime / "brave-profile"
        self.brain_cwd = self.runtime / "brain"
        self.run_dir = self.runtime / "run"

    @property
    def documents(self) -> Path:
        return self.folders["Documents"]

    @property
    def downloads(self) -> Path:
        return self.folders["Downloads"]

    @property
    def desktop(self) -> Path:
        return self.folders["Desktop"]

    @property
    def friday_downloads(self) -> Path:
        return self.downloads / "Friday"

    @property
    def fridaydata(self) -> Path:
        """Friday's write zone for documents, backups and screenshots ({FridayData} in policy.yaml)."""
        return self.folders["FridayData"]

    @property
    def backups(self) -> Path:
        return self.fridaydata / "backups"

    @property
    def screenshots(self) -> Path:
        return self.fridaydata / "screenshots"

    @property
    def papers(self) -> Path:
        return self.friday_downloads / "papers"

    def ensure(self) -> None:
        for d in (self.data, self.logs, self.logs / "daily", self.escalations, self.screens,
                  self.routines, self.runtime, self.chrome_profile, self.brain_cwd, self.run_dir,
                  self.friday_downloads, self.fridaydata, self.papers):
            d.mkdir(parents=True, exist_ok=True)
