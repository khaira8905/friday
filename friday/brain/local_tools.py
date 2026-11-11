"""Which tools the local brain gets for one request (Phase 37).

Measured on this laptop: all 78 tool definitions are 5,563 prompt tokens. That's more than the 4096 context Phase 37
caps local models at, and on the CPU it took minutes before the first word. So a local request gets a short list:
a few core tools plus the ones whose names and descriptions best match the request (English, Hinglish or Hindi
keywords). Tools the model already called in this task stay in the list. The gate still checks every call; this
only decides what the model is shown.
"""
from __future__ import annotations

import re

CORE = ("time_now", "open_app", "remember", "recall", "reminder_add")
MAX_TOOLS = 10
WORD_RX = re.compile(r"[a-z0-9]+|[ऀ-ॿ]+")
STOP = {"the", "and", "for", "with", "this", "that", "from", "into", "what", "when", "your", "you", "are", "can",
        "please", "friday", "mujhe", "kya", "hai", "karo", "kar", "user", "only", "one", "any"}
# Hindi / Hinglish words -> English words the tool descriptions use.
HINDI = {"याद": "remind reminder remember", "दिलाना": "reminder", "दिलाओ": "reminder", "खोलो": "open app",
         "खोल": "open app", "समय": "time", "टाइम": "time", "बजे": "time reminder", "फ़ाइल": "file files",
         "फाइल": "file files", "ईमेल": "email gmail", "मेल": "email gmail", "संदेश": "message send", "मैसेज": "message send",
         "भेजो": "send message", "नोट": "note", "आवाज़": "volume", "आवाज": "volume", "स्क्रीन": "screen screenshot",
         "हाज़िरी": "attendance amizone", "हाजिरी": "attendance amizone", "खोजो": "search", "ढूंढो": "search find",
         "yaad": "remind reminder remember", "kholo": "open app", "bhejo": "send message",
         "dhundo": "search find", "attendance": "amizone attendance"}


def _words(text: str) -> set[str]:
    out = set()
    for w in WORD_RX.findall(str(text).lower()):
        if w in HINDI:
            out |= {x[:6] for x in HINDI[w].split()}
        if len(w) >= 3 and w not in STOP:
            out.add(w[:6])                                      # crude stemming: "reminders" ~ "remind"
    return out


def select(tools: list[dict], request: str, keep: set[str] | frozenset = frozenset(),
           limit: int = MAX_TOOLS) -> list[dict]:
    """A short list of Ollama tool definitions for this request."""
    want = _words(request)
    scored = []
    for i, t in enumerate(tools):
        fn = t.get("function") or {}
        name = fn.get("name", "")
        score = 3 * len(want & _words(name.replace("_", " "))) + len(want & _words(fn.get("description", "")))
        if name in keep:
            score += 100
        scored.append((score, -i, t))
    scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
    picked = [t for s, _, t in scored if s > 0][:limit]
    names = {(t.get("function") or {}).get("name") for t in picked}
    for t in tools:                                              # the core set always fits in
        n = (t.get("function") or {}).get("name")
        if n in CORE and n not in names:
            picked.append(t)
            names.add(n)
    return picked
