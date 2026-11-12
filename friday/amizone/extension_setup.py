"""Registers the native-messaging host for the "Friday for Amizone" extension (Phase 36).

    .venv\\Scripts\\python -m friday.amizone.extension_setup            register (Chrome and Brave)
    .venv\\Scripts\\python -m friday.amizone.extension_setup --id ID    also allow this extension ID
    .venv\\Scripts\\python -m friday.amizone.extension_setup --remove   unregister

The extension's manifest carries a public key, so Chrome gives the unpacked extension the same ID on every PC
(computed here the way Chrome does it). The host manifest goes to %LOCALAPPDATA%\\Friday\\native-host\\ with
allowed_origins limited to that ID; the registry entries (user-approved 2026-11-06) are per-user, no admin:
    HKCU\\Software\\Google\\Chrome\\NativeMessagingHosts\\com.friday.amizone
    HKCU\\Software\\BraveSoftware\\Brave-Browser\\NativeMessagingHosts\\com.friday.amizone
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXT_DIR = ROOT / "extension" / "amizone"
HOST_BAT = ROOT / "extension" / "host" / "friday_amizone_host.bat"
HOST_NAME = "com.friday.amizone"
REG_KEYS = (r"Software\Google\Chrome\NativeMessagingHosts", r"Software\BraveSoftware\Brave-Browser\NativeMessagingHosts")
ID_RX = re.compile(r"^[a-p]{32}$")


def extension_id(manifest: Path = EXT_DIR / "manifest.json") -> str:
    """Chrome's ID for an extension with a "key": sha256 of the DER public key, first 32 hex digits as a-p."""
    key = json.loads(Path(manifest).read_text(encoding="utf-8"))["key"]
    digest = hashlib.sha256(base64.b64decode(key)).hexdigest()[:32]
    return "".join(chr(ord("a") + int(c, 16)) for c in digest)


def host_dir() -> Path:
    from friday.paths import Paths
    return Paths().runtime / "native-host"


def allowed_ids() -> list[str]:
    ids = [extension_id()]
    try:
        ids += [i for i in json.loads((host_dir() / "extra_ids.json").read_text(encoding="utf-8")) if ID_RX.match(i)]
    except (OSError, ValueError, TypeError):
        pass
    return sorted(set(ids))


def host_manifest(ids: list[str]) -> dict:
    return {"name": HOST_NAME, "description": "Friday for Amizone: hands Amizone pages to Friday on this laptop",
            "path": str(HOST_BAT), "type": "stdio", "allowed_origins": [f"chrome-extension://{i}/" for i in ids]}


def register(extra: list[str] | None = None) -> Path:
    import winreg
    d = host_dir()
    d.mkdir(parents=True, exist_ok=True)
    extra = [i for i in (extra or []) if ID_RX.match(i)]
    if extra:
        (d / "extra_ids.json").write_text(json.dumps(sorted(set(extra))), encoding="utf-8")
    path = d / f"{HOST_NAME}.json"
    path.write_text(json.dumps(host_manifest(allowed_ids()), indent=2), encoding="utf-8")
    for base in REG_KEYS:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{base}\{HOST_NAME}") as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, str(path))
    return path


def unregister() -> None:
    import winreg
    for base in REG_KEYS:
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, rf"{base}\{HOST_NAME}")
        except OSError:
            pass


def registered() -> dict[str, str]:
    import winreg
    out = {}
    for base in REG_KEYS:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{base}\{HOST_NAME}") as k:
                out[base.split("\\")[1]] = winreg.QueryValueEx(k, "")[0]
        except OSError:
            pass
    return out


def browser_dirs() -> dict[str, Path]:
    import os
    la = Path(os.environ.get("LOCALAPPDATA", ""))
    return {"Chrome": la / "Google" / "Chrome" / "User Data", "Brave": la / "BraveSoftware" / "Brave-Browser" / "User Data"}


def installed_in(dirs: dict[str, Path] | None = None) -> list[dict]:
    """Browser profiles where the extension is loaded: [{browser, profile, id, allowed}]. Reads only the extension
    list of each profile's preferences file (ids and folder paths), nothing else."""
    found, ok = [], set(allowed_ids())
    for browser, base in (dirs or browser_dirs()).items():
        for pref in sorted(base.glob("*/Secure Preferences")) + sorted(base.glob("*/Preferences")):
            try:
                st = json.loads(pref.read_text(encoding="utf-8-sig")).get("extensions", {}).get("settings", {}) or {}
            except (OSError, ValueError, AttributeError):
                continue
            for eid, v in st.items():
                path = str((v or {}).get("path") or "").replace("/", "\\").lower()
                if eid in ok or path.endswith("extension\\amizone"):
                    found.append({"browser": browser, "profile": pref.parent.name, "id": eid, "allowed": eid in ok})
    return found


def check() -> tuple[str, str]:
    """(PASS|WARN, one line) for the doctor and --check."""
    reg = registered()
    if len(reg) < len(REG_KEYS) or not HOST_BAT.exists() or not (host_dir() / f"{HOST_NAME}.json").exists():
        return "WARN", "helper not registered (run: python -m friday.amizone.extension_setup)"
    found = installed_in()
    if not found:
        return "WARN", ("helper registered, but the extension isn't loaded in any Chrome or Brave profile "
                        "(chrome://extensions > Developer mode > Load unpacked > Friday\\extension\\amizone)")
    wrong = [f for f in found if not f["allowed"]]
    if wrong:
        return "WARN", (f"extension loaded in {wrong[0]['browser']} with another ID; run: python -m "
                        f"friday.amizone.extension_setup --id {wrong[0]['id']}")
    return "PASS", "extension loaded in " + ", ".join(f"{f['browser']} ({f['profile']})" for f in found)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--check" in argv:
        level, line = check()
        print(f"{level}: {line}")
        return 0 if level == "PASS" else 1
    if "--remove" in argv:
        unregister()
        print("Removed the Friday for Amizone host from Chrome and Brave.")
        return 0
    extra = [argv[i + 1] for i, a in enumerate(argv) if a == "--id" and i + 1 < len(argv)]
    bad = [i for i in extra if not ID_RX.match(i)]
    if bad:
        print(f"Not an extension ID: {bad[0]} (32 letters a-p, from chrome://extensions)")
        return 2
    path = register(extra)
    print(f"Registered {HOST_NAME} for Chrome and Brave (per user, no admin).")
    print(f"  Host manifest: {path}")
    print(f"  Allowed extension: {', '.join(allowed_ids())}")
    print("Check that chrome://extensions shows the same ID under 'Friday for Amizone'. If it shows another one, run "
          "this again with  --id <that ID>.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
