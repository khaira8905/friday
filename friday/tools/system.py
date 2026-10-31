"""Local system tools: time, apps, folders, URLs, volume, brightness, lock, notifications."""
from __future__ import annotations

import os
import re
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from friday import winshell
from friday.policy import PolicyDenied
from friday.tools.base import I, S, Assessment, ToolError, tool

if TYPE_CHECKING:
    from friday.core import Friday

# Opening any of these would run code rather than show a document.
EXEC_EXT = {".exe", ".bat", ".cmd", ".com", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh",
            ".msi", ".msp", ".scr", ".lnk", ".url", ".reg", ".hta", ".cpl", ".jar", ".msc", ".pif",
            ".application", ".appref-ms", ".gadget", ".inf", ".sct", ".dll", ".py", ".pyw", ".sys"}
BLOCKED_APPS = re.compile(r"\b(cmd|command prompt|powershell|pwsh|terminal|regedit|registry editor|mmc|"
                          r"group policy|gpedit|services\.msc|task scheduler)\b", re.I)


@tool("time_now", "Current local date and time.")
def time_now(args: dict, core: "Friday"):
    return datetime.now().strftime("%A %d %B %Y, %I:%M %p")


def _start_menu_dirs() -> list[Path]:
    return [Path(os.environ.get("ProgramData", r"C:\ProgramData")) / r"Microsoft\Windows\Start Menu\Programs",
            Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs"]


def find_app(name: str, core: "Friday") -> str | None:
    key = name.lower().strip()
    mapped = (core.settings.get("apps", {}) or {}).get(key)
    if mapped:
        return str(mapped)
    best, best_score = None, 0
    for d in _start_menu_dirs():
        if not d.is_dir():
            continue
        for root, _, files in os.walk(d):
            for f in files:
                if not f.lower().endswith(".lnk"):
                    continue
                stem = f[:-4].lower()
                if "uninstall" in stem:
                    continue
                score = 3 if stem == key else 2 if stem.startswith(key) else 1 if key in stem.split() or key in stem else 0
                if score > best_score:
                    best, best_score = os.path.join(root, f), score
    return best


def _assess_app(args: dict, core: "Friday") -> Assessment:
    if BLOCKED_APPS.search(args["name"]):
        raise PolicyDenied("Friday does not open shells or system admin tools")
    return Assessment()


@tool("open_app", "Open an installed Windows app by name (e.g. 'notepad', 'vs code', 'spotify').",
      {"name": S}, ["name"], assess=_assess_app)
def open_app(args: dict, core: "Friday"):
    target = find_app(args["name"], core)
    if not target:
        raise ToolError(f"couldn't find an app called '{args['name']}'")
    if BLOCKED_APPS.search(os.path.basename(target)):
        raise PolicyDenied("Friday does not open shells or system admin tools")
    try:
        os.startfile(target)
    except OSError:
        alt = None if target.lower().endswith(".lnk") else find_app(Path(target).stem, core)
        if not alt or alt == target:
            raise ToolError(f"couldn't start '{args['name']}'")
        os.startfile(alt)
    return f"Opened {args['name']}"


def _assess_path(args: dict, core: "Friday") -> Assessment:
    p = core.policy.check_read(args["path"])
    if os.path.splitext(p)[1].lower() in EXEC_EXT:
        raise PolicyDenied("Friday does not run programs or scripts from files")
    return Assessment()


@tool("open_path", "Open a document or folder from the read zones with its default app.", {"path": S},
      ["path"], assess=_assess_path)
def open_path(args: dict, core: "Friday"):
    p = core.policy.check_read(args["path"])
    if not os.path.exists(p):
        raise ToolError("not found")
    os.startfile(p)
    return f"Opened {args['path']}"


def _assess_url(args: dict, core: "Friday") -> Assessment:
    if urlparse(args["url"]).scheme not in ("http", "https"):
        raise PolicyDenied("only http and https links can be opened")
    return _assess_new_site(args["url"], core)


def remember_site(url: str, core: "Friday") -> None:
    """Called from run(): a new site got here only after the user approved it (or typed it themselves)."""
    from friday.trust import trust
    t = trust(core)
    if t.needs_approval(url):
        t.approved(url)


def _assess_new_site(url: str, core: "Friday") -> Assessment:
    """Policy web.approve_new_domains: a site never approved and not from a search result asks once."""
    from friday.tools.base import call_origin
    from friday.tools.extras import focus_check
    from friday.trust import host_of, trust
    focus_check(core, url)   # focus mode blocks listed sites for everyone, the user included
    if call_origin.get() == "user":
        return Assessment()   # the user typed this command themselves; that is the approval
    if trust(core).needs_approval(url):
        return Assessment(tier="confirm", title=f"Open a page on a new site: {host_of(url) or url}",
                          payload={"URL": url, "Site": host_of(url),
                                   "Note": "Approving adds this site to trusted_domains.yaml (you can edit it)"})
    return Assessment()


@tool("open_url", "Open a web link in the user's normal browser (for the user to look at).", {"url": S},
      ["url"], assess=_assess_url)
def open_url(args: dict, core: "Friday"):
    remember_site(args["url"], core)
    webbrowser.open(args["url"])
    return f"Opened {args['url']}"


@tool("set_volume", "Change the system volume. action: up, down, mute, set (with level 0-100).",
      {"action": {"type": "string", "enum": ["up", "down", "mute", "set"]}, "level": I}, ["action"])
def set_volume(args: dict, core: "Friday"):
    action = args["action"]
    if action == "up":
        winshell.press_key(winshell.VK_VOLUME_UP, 5)
    elif action == "down":
        winshell.press_key(winshell.VK_VOLUME_DOWN, 5)
    elif action == "mute":
        winshell.press_key(winshell.VK_VOLUME_MUTE)
    else:
        level = max(0, min(100, int(args.get("level", 50))))
        winshell.press_key(winshell.VK_VOLUME_DOWN, 50)
        winshell.press_key(winshell.VK_VOLUME_UP, round(level / 2))
        return f"Volume set to about {level}%"
    return f"Volume {action}"


@tool("set_brightness", "Set screen brightness 0-100.", {"level": I}, ["level"])
def set_brightness(args: dict, core: "Friday"):
    winshell.set_brightness(int(args["level"]))
    return f"Brightness set to {int(args['level'])}%"


@tool("lock_screen", "Lock the Windows session.")
def lock_screen(args: dict, core: "Friday"):
    winshell.lock_workstation()
    return "Screen locked"


@tool("notify", "Show a Windows notification to the user.", {"title": S, "message": S}, ["message"])
def notify(args: dict, core: "Friday"):
    core.notify(args.get("title") or "Friday", args["message"])
    return "Notification shown"
