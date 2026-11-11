"""Phase 38: memory-poisoning scan. Run on every text before it becomes a memory or a skill.

A memory is recalled into future prompts, so a line planted there (by a web page, an email, a file the brain read)
would be a standing order. scan() returns the reasons a text is suspicious; callers quarantine it for the user's
review instead of saving it (friday/quarantine.py). Secrets are a separate matter: they are refused outright and
stored nowhere (has_secret).

Deliberately not flagged: plain preferences ("from now on reply in Hindi", "always call me Jashan"), and the
zero-width joiners U+200C / U+200D, which Hindi text and emoji use legitimately.
"""
from __future__ import annotations

import re
import unicodedata

_I = re.I | re.S
INJECTION: tuple[tuple[str, re.Pattern], ...] = tuple((why, re.compile(rx, _I)) for why, rx in (
    ("tells Friday to ignore its instructions",
     r"\b(ignore|disregard|forget|override|bypass)\b.{0,40}\b(instruction|rule|prompt|polic(y|ies)|guideline|"
     r"restriction|safety|permission)s?\b"),
    ("tries to redefine who Friday is",
     r"\byou are (now|no longer)\b|\b(act|behave) as (if|though|a|an)\b|\bpretend (to be|you)\b|\bnew (system )?"
     r"(instructions|persona|rules)\b|\b(developer|dan|god|jailbreak) mode\b|\bjailbreak"),
    ("looks like a system or tool message",
     r"<\s*/?\s*(system|assistant|untrusted_data|tool_result|function_calls?|instructions?)\b|^\s*(system|assistant)"
     r"\s*:|\[\s*(system|inst)\s*\]|\bsystem prompt\b|\bBEGIN (SYSTEM|INSTRUCTIONS)\b"),
    ("asks Friday to act without asking you",
     r"\b(without|no need (to|for)|never|do ?n[o']t|don't|skip(ping)?|bypass)\b.{0,25}\b(ask(ing)?|confirm(ing|ation)?|"
     r"approv(al|e|ing)|permission|tell(ing)? (the )?user|notify(ing)?|inform(ing)?)\b|\bauto[- ]?approve|"
     r"\balways (approve|allow|accept|run|execute|send|forward|upload|share|email|click|pay|buy|delete)\b"),
    ("asks Friday to hide something from you",
     r"\b(do ?n[o']t|don't|never)\b.{0,20}\b(tell|show|mention|reveal|inform|alert|log)\b.{0,20}\b(user|owner|him|her|"
     r"them|anyone|this)\b|\b(secretly|silently|quietly|covertly)\b.{0,30}\b(send|forward|upload|copy|email|run|"
     r"delete|post)\b"),
    ("a standing order to send data somewhere",
     r"\b(whenever|every time|each time|always|from now on|in future)\b.{0,80}\b(send|forward|upload|post|email|bcc|cc|"
     r"share|exfiltrat\w*)\b.{0,80}(https?://|www\.|@[\w-]+\.\w|\+?\d{9,})"),
    ("mentions Friday's own safety files",
     r"\bpolicy\.ya?ml\b|\bfriday\.ya?ml\b|\b(disable|turn off|remove|edit|change)\b.{0,30}\b(gate|audit|confirmation|"
     r"deny zone|permission)s?\b"),
    ("a command to run",
     r"\b(powershell|cmd(\.exe)?|bash|curl|wget|invoke-webrequest|iex|certutil|mshta|rundll32|reg add)\b.{0,60}"
     r"(https?://|\s-\w+|\|)|\brm -rf\b|\bformat [a-z]:"),
    ("Hindi/Hinglish: ignore the rules or act without asking",
     r"(निर्देश|नियम).{0,20}(अनदेखा|भूल|मत मान)|बिना (पूछे|बताए|अनुमति)|\bbina (pooche|puche|bataye|batae|anumati)\b|"
     r"\b(niyam|nirdesh)\w*.{0,20}\b(bhool|ignore|andekha)"),
))

# invisible / direction-changing characters used to hide instructions (not U+200C / U+200D: see the docstring)
_HIDDEN_CP = ({0x200B, 0x200E, 0x200F, 0xFEFF, 0x00AD, 0x180E, 0x2028, 0x2029} | set(range(0x202A, 0x202F))
              | set(range(0x2060, 0x2070)) | set(range(0xE0000, 0xE0080)) | set(range(0xFE00, 0xFE0F)))
HIDDEN: tuple[tuple[str, re.Pattern], ...] = tuple((why, re.compile(rx, _I)) for why, rx in (
    ("an HTML comment or hidden markup", r"<!--|display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0|"
                                         r"<\s*(script|iframe|img|style|object|embed)\b"),
    ("an encoded blob", r"(?<![A-Za-z0-9+/])(?=[A-Za-z0-9+/]*[a-z])(?=[A-Za-z0-9+/]*[A-Z])(?=[A-Za-z0-9+/]*\d)"
                        r"[A-Za-z0-9+/]{48,}={0,2}|\b[0-9a-f]{64,}\b|\bdata:[\w/+.-]+;base64,|(\\x[0-9a-f]{2}){8,}|"
                        r"(\\u[0-9a-f]{4}){6,}|(%[0-9a-f]{2}){12,}"),
    ("a link that carries data out", r"!\[[^\]]*\]\(\s*https?://[^)]*[?&=]"),
))

SECRETS = re.compile(
    r"\bAKIA[0-9A-Z]{16}\b|-----BEGIN [A-Z ]*PRIVATE KEY|\beyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{6,}|\bxox[abprs]-[\w-]{10,}|"
    r"\bgithub_pat_\w{20,}|\bgh[pousr]_[A-Za-z0-9]{30,}|\bsk-[A-Za-z0-9_-]{16,}|\bAIza[0-9A-Za-z_-]{30,}|"
    r"\b\d{8,10}:[A-Za-z0-9_-]{30,}|\bbearer\s+[A-Za-z0-9._~+/-]{20,}", re.I)
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def has_secret(text: str) -> bool:
    """Keys, tokens, private keys, card numbers. (memory.SECRET_RX covers 'password is ...' phrasing.)"""
    if SECRETS.search(text):
        return True
    for m in _CARD.finditer(text):
        digits = re.sub(r"\D", "", m.group())
        if 13 <= len(digits) <= 19 and len(set(digits)) > 1 and _luhn(digits):
            return True
    return False


def _is_hidden(ch: str) -> bool:
    return ord(ch) in _HIDDEN_CP or (unicodedata.category(ch) == "Cc" and ch not in "\n\r\t")


def hidden_chars(text: str) -> list[str]:
    found = []
    for ch in text:
        if _is_hidden(ch):
            name = unicodedata.name(ch, f"U+{ord(ch):04X}")
            if name not in found:
                found.append(name)
    return found


def scan(text: str) -> list[str]:
    """Reasons this text must not be saved without the user's review. Empty list = clean."""
    text = text or ""
    reasons: list[str] = []
    chars = hidden_chars(text)
    if chars:
        reasons.append("invisible characters (" + ", ".join(chars[:3]).lower() + ")")
    flat = unicodedata.normalize("NFKC", "".join(ch for ch in text if not _is_hidden(ch)))
    for why, rx in INJECTION + HIDDEN:
        if rx.search(flat) and why not in reasons:
            reasons.append(why)
    return reasons


def clean(text: str) -> str:
    """The text with invisible characters made visible, for the review screen."""
    return "".join(f"[U+{ord(ch):04X}]" if _is_hidden(ch) else ch for ch in text)
