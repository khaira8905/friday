"""Desktop app tools (Windows UI Automation), under the same tiers as the browser.

- Never acts in apps listed in policy `desktop.never_apps` (shells, regedit, Task Manager, Settings, UAC...)
  or windows whose title matches `desktop.never_title_patterns`, nor in Friday's own windows.
- Clicking a button whose name matches `desktop.confirm_button_pattern` is raised to confirm.
- Typing is always confirm-tier; password/OTP/PIN/card fields are refused (a handoff to the user).
- Window text is untrusted data.
"""
from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING

import psutil

from friday import desktop
from friday.policy import PolicyDenied
from friday.tools.base import B, I, S, Assessment, ToolError, tool, untrusted

if TYPE_CHECKING:
    from friday.core import Friday

SECRET_FIELD = re.compile(r"pass(word|code)?|\bpin\b|otp|one[- ]time|cvv|card number|security code|"
                          r"secret|token|api.?key", re.I)


FRIENDLY = {"chrome.exe": "Chrome", "msedge.exe": "Edge", "firefox.exe": "Firefox", "whatsapp.exe": "WhatsApp",
            "whatsapp.root.exe": "WhatsApp", "telegram.exe": "Telegram", "code.exe": "VS Code",
            "explorer.exe": "File Explorer", "notepad.exe": "Notepad", "winword.exe": "Word", "excel.exe": "Excel",
            "powerpnt.exe": "PowerPoint", "outlook.exe": "Outlook", "olk.exe": "Outlook", "hxoutlook.exe": "Mail",
            "spotify.exe": "Spotify", "discord.exe": "Discord", "acrobat.exe": "Acrobat", "acrord32.exe": "Acrobat",
            "applicationframehost.exe": "Windows app", "ms-teams.exe": "Teams", "teams.exe": "Teams",
            "zoom.exe": "Zoom", "vlc.exe": "VLC", "calculatorapp.exe": "Calculator", "mspaint.exe": "Paint"}


def app_label(app: str) -> str:
    """'chrome.exe' -> 'Chrome'; unknown apps -> the program name without .exe."""
    return FRIENDLY.get(app.lower()) or (app[:-4] if app.lower().endswith(".exe") else app).capitalize()


def hide_titles(core: "Friday") -> bool:
    """Policy gemini.redact_window_titles (approved by the user 2026-11-01): while the Gemini brain is the caller,
    window titles (which can name your files, chats and pages) are replaced by the app name."""
    from friday.tools.base import call_origin
    return call_origin.get().startswith("brain:gemini") and         bool(core.policy.section("gemini", {}).get("redact_window_titles"))


def label(w: desktop.Win, core: "Friday") -> str:
    return app_label(w.app) if hide_titles(core) else w.title


def _own_pids() -> set[int]:
    me = psutil.Process(os.getpid())
    try:
        return {me.pid} | {c.pid for c in me.children(recursive=True)}
    except psutil.Error:
        return {me.pid}


def protected_reason(w: desktop.Win, core: "Friday") -> str | None:
    rules = core.policy.section("desktop", {})
    if w.app in {a.lower() for a in rules.get("never_apps") or ()}:
        return f"Friday never acts in {w.app}"
    for pat in rules.get("never_title_patterns") or ():
        if re.search(pat, w.title, re.I):
            return f"Friday never acts in the window '{w.title[:60]}'"
    if w.pid in _own_pids():
        return "that is one of Friday's own windows"
    return None


def _window(args: dict, core: "Friday") -> desktop.Win:
    try:
        w = desktop.find_window(args.get("window") or "")
    except LookupError as e:
        if hide_titles(core):   # the error lists matching titles; give numbers and app names instead
            raise ToolError("no single window matches; call desktop_list_windows and use the number") from None
        raise ToolError(str(e)) from None
    reason = protected_reason(w, core)
    if reason:
        raise PolicyDenied(f"Friday never acts in that {app_label(w.app)} window" if hide_titles(core) else reason)
    return w


def _element(w: desktop.Win, args: dict) -> desktop.El:
    try:
        return desktop.backend.element(w, int(args["ref"]))
    except (LookupError, ValueError) as e:
        raise ToolError(str(e)) from None


@tool("desktop_list_windows", "List open app windows: number, title and app. Use the number or app name as "
      "'window' in the other desktop tools.")
def desktop_list_windows(args: dict, core: "Friday"):
    lines = []
    for w in desktop.backend.windows():
        mark = "  (protected: Friday won't act here)" if protected_reason(w, core) else ""
        lines.append(f"{w.hwnd}: {app_label(w.app)} ({w.app}){mark}" if hide_titles(core)
                     else f"{w.hwnd}: {w.title[:80]} ({w.app}){mark}")
    return untrusted("\n".join(lines) or "No open windows.", "window titles")


@tool("desktop_read_window", "Read the buttons, fields and text of an app window, each with a [ref] number "
      "for desktop_click / desktop_type. window: number, app name or part of the title.",
      {"window": S}, ["window"])
def desktop_read_window(args: dict, core: "Friday"):
    w = _window(args, core)
    try:
        els = desktop.backend.elements(w)
    except Exception as e:  # noqa: BLE001 — UIA errors are many and varied
        raise ToolError(f"could not read that window: {e}") from None
    body = "\n".join(e.line() for e in els) or "(no readable elements)"
    return untrusted(f"Window: {w.title} ({w.app})\n{body}", f"app window {w.app}")


def _assess_click(args: dict, core: "Friday") -> Assessment:
    w = _window(args, core)
    el = _element(w, args)
    pat = core.policy.section("desktop", {}).get("confirm_button_pattern") or ""
    risky = bool(pat) and bool(re.search(rf"\b(?:{pat})\b", el.name, re.I))
    return Assessment(tier="confirm" if risky else "auto", title=f"Click '{el.name}' in {w.app}",
                      payload={"window": w.title, "app": w.app, "button": el.name}, submit=risky)


@tool("desktop_click", "Click a button, menu item, checkbox or link in an app window by its [ref] from "
      "desktop_read_window. Send/save/delete/OK-style buttons ask the user first.",
      {"window": S, "ref": I}, ["window", "ref"], assess=_assess_click)
def desktop_click(args: dict, core: "Friday"):
    w = _window(args, core)
    el = _element(w, args)
    if not el.enabled:
        raise ToolError(f"'{el.name}' is disabled")
    desktop.backend.click(w, el)
    return f"Clicked '{el.name}' in {label(w, core)}. Read the window again to see what changed."


def _assess_type(args: dict, core: "Friday") -> Assessment:
    w = _window(args, core)
    el = _element(w, args)
    if el.password or SECRET_FIELD.search(el.name):
        raise PolicyDenied("Friday never types passwords, PINs or OTPs; ask the user to type it (request_handoff)")
    text = str(args.get("text") or "")
    return Assessment(tier="confirm", title=f"Type into '{el.name or el.kind}' in {w.app}",
                      payload={"window": w.title, "app": w.app, "field": el.name or el.kind, "text": text,
                               "press_enter": bool(args.get("enter"))},
                      submit=bool(args.get("enter")))


@tool("desktop_type", "Type text into a field of an app window (replaces its content). enter=true presses Enter "
      "afterwards. Always asks the user first; never for password, PIN or OTP fields.",
      {"window": S, "ref": I, "text": S, "enter": B}, ["window", "ref", "text"], assess=_assess_type)
def desktop_type(args: dict, core: "Friday"):
    w = _window(args, core)
    el = _element(w, args)
    if el.password or SECRET_FIELD.search(el.name):
        raise PolicyDenied("Friday never types passwords, PINs or OTPs")
    desktop.backend.type(w, el, str(args["text"]), bool(args.get("enter")))
    return f"Typed into '{el.name or el.kind}' in {label(w, core)}."


def _app_windows(args: dict, core: "Friday") -> list[desktop.Win]:
    name = (args.get("name") or "").strip().lower()
    if not name:
        raise ToolError("which app?")
    wins = desktop.backend.windows()
    app = name if name.endswith(".exe") else name + ".exe"
    hits = [w for w in wins if w.app == app] or [w for w in wins if name in w.title.lower()]
    if not hits:
        raise ToolError(f"no open window matches '{args['name']}'")
    if len({w.app for w in hits}) > 1:
        raise ToolError("that matches several apps: " + ", ".join(sorted({w.app for w in hits})) + ". Be more exact.")
    for w in hits:
        reason = protected_reason(w, core)
        if reason:
            raise PolicyDenied(reason)
    if hits[0].app == "explorer.exe" and name in ("explorer", "explorer.exe", "file explorer"):
        hits = [w for w in hits if w.title]   # only folder windows; the taskbar has no title
    return hits


def _assess_close(args: dict, core: "Friday") -> Assessment:
    hits = _app_windows(args, core)
    return Assessment(tier="confirm", title=f"Close {hits[0].app}",
                      payload={"app": hits[0].app, "windows": [w.title for w in hits]})


@tool("close_app", "Close an app's windows politely (like clicking X; the app may ask to save). Always asks first.",
      {"name": S}, ["name"], assess=_assess_close)
def close_app(args: dict, core: "Friday"):
    hits = _app_windows(args, core)
    for w in hits:
        desktop.backend.close(w)
    return f"Asked {len(hits)} {hits[0].app} window(s) to close."
