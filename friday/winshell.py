"""Windows shell helpers: Recycle Bin (send + restore), volume keys, screen lock."""
from __future__ import annotations

import ctypes
import os
import subprocess
from ctypes import wintypes

CREATE_NO_WINDOW = 0x08000000

FO_DELETE = 3
FOF_SILENT = 0x0004
FOF_NOCONFIRMATION = 0x0010
FOF_ALLOWUNDO = 0x0040
FOF_NOERRORUI = 0x0400


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_ushort),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def recycle(path: str) -> None:
    """Send a file or folder to the Recycle Bin (never a permanent delete)."""
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    op = _SHFILEOPSTRUCTW()
    op.wFunc = FO_DELETE
    op.pFrom = os.path.abspath(path) + "\0"
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if rc != 0 or op.fAnyOperationsAborted or os.path.exists(path):
        raise OSError(f"Recycle Bin operation failed (code {rc})")


_RESTORE_PS = r"""
$ErrorActionPreference = 'Stop'
$target = '{target}'
$dir = [IO.Path]::GetDirectoryName($target)
$leaf = [IO.Path]::GetFileName($target)
$stem = [IO.Path]::GetFileNameWithoutExtension($target)
$ext = [IO.Path]::GetExtension($target)
$sh = New-Object -ComObject Shell.Application
$bin = $sh.NameSpace(10)
$best = $null; $bestTime = [datetime]::MinValue
foreach ($i in $bin.Items()) {{
  $from = $i.ExtendedProperty('System.Recycle.DeletedFrom')
  if ($from -ine $dir) {{ continue }}
  $name = $i.Name
  if (($name -ieq $leaf) -or (($name -ieq $stem) -and ([IO.Path]::GetExtension($i.Path) -ieq $ext))) {{
    $when = $i.ExtendedProperty('System.Recycle.DateDeleted')
    if ($best -eq $null -or $when -gt $bestTime) {{ $best = $i; $bestTime = $when }}
  }}
}}
if ($best -eq $null) {{ Write-Output 'NOTFOUND'; exit 0 }}
$sh.NameSpace($dir).MoveHere($best, 0x14)
for ($k = 0; $k -lt 50; $k++) {{ if (Test-Path -LiteralPath $target) {{ Write-Output 'OK'; exit 0 }}; Start-Sleep -Milliseconds 200 }}
Write-Output 'TIMEOUT'
"""


def restore_from_recycle_bin(path: str) -> None:
    script = _RESTORE_PS.format(target=os.path.abspath(path).replace("'", "''"))
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                         capture_output=True, text=True, timeout=30, creationflags=CREATE_NO_WINDOW)
    status = (out.stdout or "").strip().splitlines()[-1:] or [""]
    if status[0] != "OK":
        raise OSError(f"could not restore {path} from the Recycle Bin ({status[0] or out.stderr.strip()[:200]})")


# ---- keys ----------------------------------------------------------------------------------
VK_VOLUME_MUTE, VK_VOLUME_DOWN, VK_VOLUME_UP = 0xAD, 0xAE, 0xAF
KEYEVENTF_KEYUP = 0x2


def press_key(vk: int, times: int = 1) -> None:
    for _ in range(times):
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)


def lock_workstation() -> None:
    if not ctypes.windll.user32.LockWorkStation():
        raise OSError("LockWorkStation failed")


def set_brightness(level: int) -> None:
    level = max(0, min(100, int(level)))
    ps = ("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods) | "
          f"Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1; Brightness={level}}} | Out-Null")
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                         capture_output=True, text=True, timeout=20, creationflags=CREATE_NO_WINDOW)
    if out.returncode != 0:
        raise OSError("this display does not support software brightness control")
