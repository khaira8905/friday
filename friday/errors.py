"""Plain errors (Round 9b section 4): every error the user sees is one sentence that says what failed and what to do
next. No exception class names, tracebacks or file paths ever reach the chat, Telegram or the panel; the raw detail
goes to the audit log for the guardian instead.

    explain(e)            -> sentence for an exception
    brain_error(text)     -> sentence for a failed brain call (claude -p, Gemini, Ollama)
    clean_reply(text)     -> a reply with any raw error text in it rewritten (last line of defence)
"""
from __future__ import annotations

import re

DOCTOR = "If it keeps happening, run .venv\\Scripts\\python -m friday.doctor and bring the result to the guardian."

# (pattern in the class name or message, what failed, what to do) — first match wins
RULES: list[tuple[str, str, str]] = [
    (r"timed? ?out|timeout", "It took too long and was stopped.", "Try again in a moment."),
    (r"connection(refused|reset|error|aborted)|urlerror|gaierror|getaddrinfo|network is unreachable|no route",
     "Friday couldn't reach the internet or the service.", "Check the connection, then ask again."),
    (r"certificate|ssl", "A secure connection failed (certificate check).",
     "If security software scans HTTPS on this PC, allow Friday's traffic, then ask again."),
    (r"permissionerror|access is denied|winerror 5\b|being used by another process|winerror 32",
     "Windows blocked access to a file because another program is using it.",
     "Close the other program or wait a few seconds, then ask again."),
    (r"filenotfound|no such file", "A file Friday needed isn't there any more.", "Check the name and folder, then ask again."),
    (r"memoryerror|out of memory", "There wasn't enough free memory.", "Close a heavy app or two, then ask again."),
    (r"jsondecode|unexpected token|expecting value", "A service sent back something Friday couldn't read.",
     "Ask again in a minute."),
    (r"keyring|credential", "Windows Credential Manager didn't answer.", "Restart Friday from the tray, then ask again."),
    (r"playwright|target closed|browser has been closed|page closed",
     "The browser window closed while Friday was using it.", "Ask again; Friday opens it fresh."),
    (r"database is locked|sqlite", "Friday's database was busy.", "Ask again in a few seconds."),
]
BRAIN_RULES: list[tuple[str, str]] = [
    (r"not logged in|please log ?in|authenticat|\b401\b|invalid api key|oauth", "Claude Code isn't signed in. Open a "
     "terminal, run claude, sign in, then ask again."),
    (r"\b429\b|rate limit|usage limit|quota|resource.?exhausted", "The brain's limit is used up for now. Wait a while, "
     "or switch mode from the panel's Mode tab."),
    (r"api key|key not valid", "The Gemini key in the vault isn't accepted. Make a new one at aistudio.google.com and "
     "store it with python -m friday.vault set gemini_key."),
    (r"ollama|11434|model .* not found", "The local model isn't running or isn't downloaded. Switch to Claude, or open "
     "the Mode tab to start it."),
    (r"free ram|ram budget|not enough memory", "There isn't enough free RAM for the local model. Close heavy apps or "
     "pick Local: tiny in the Mode tab."),
    (r"timed? ?out|timeout", "The brain took too long to answer. Ask again, ideally in fewer steps."),
    (r"network|urlopen|getaddrinfo|unreachable|connection", "The brain couldn't be reached. Check the internet "
     "connection, then ask again (or switch to Local)."),
    (r"cannot find the file|not recognized|no such file|claude cli not found", "The claude command wasn't found. "
     "Reinstall Claude Code, then restart Friday."),
]
RAW = re.compile(r"Traceback \(most recent call last\)|\b[A-Z][A-Za-z]*(?:Error|Exception)\b:|"
                 r"File \"[^\"]+\", line \d+|\[WinError \d+\]")


def _first_line(text) -> str:
    return (str(text).strip().splitlines() or [""])[0][:200]


def explain(e: BaseException | str, doing: str = "") -> str:
    """One plain sentence (or two short ones) for an exception: what failed, then what to do."""
    from friday.policy import PolicyDenied
    from friday.tools.base import ToolError
    if isinstance(e, (ToolError, PolicyDenied)) or type(e).__name__ == "VoiceNoteError":
        msg = str(e).strip()                     # these are already written for the user
        if msg and not RAW.search(msg):
            return msg[0].upper() + msg[1:] + ("" if msg.endswith((".", "?", "!")) else ".")
    if isinstance(e, KeyError) and e.args and isinstance(e.args[0], str) and len(e.args[0]) < 40:
        return f"A required detail is missing: '{e.args[0]}'. Ask again with it."   # a brain left out an argument
    if isinstance(e, TypeError) and "argument" in str(e):
        return "The request had the wrong details for this action. Ask again in other words."
    raw = e if isinstance(e, str) else f"{type(e).__name__}: {e}"
    low = raw.lower()
    for pat, what, todo in RULES:
        if re.search(pat, low):
            return f"{what} {todo}"
    if isinstance(e, ValueError):                # validation messages are written as sentences
        line = _first_line(e)
        if line and not RAW.search(line) and "\\" not in line and "/" not in line:
            return line[0].upper() + line[1:] + ("" if line.endswith((".", "?", "!")) else ".")
    return f"Something went wrong{' while ' + doing if doing else ''}. {DOCTOR}"


def brain_error(text: str) -> str:
    low = str(text or "").lower()
    for pat, msg in BRAIN_RULES:
        if re.search(pat, low):
            return msg
    return "The brain didn't give an answer. Ask again. " + DOCTOR


def clean_reply(text: str) -> str:
    """Rewrite raw error text that slipped into a reply ("Error: KeyError: 'x'", tracebacks, WinError codes)."""
    if not text or not RAW.search(text):
        return text
    out: list[str] = []
    skip = False
    for line in text.splitlines():
        if line.startswith("Traceback (most recent call last)"):
            skip = True                          # drop the whole traceback block, keep its last line's meaning
            continue
        if skip and (line.startswith(" ") or not line.strip()):
            continue
        skip = False
        if RAW.search(line):
            line = explain(re.sub(r"^\s*(Error|Denied):\s*", "", line))
            if out and out[-1] == line:
                continue
        out.append(line)
    return "\n".join(out)
