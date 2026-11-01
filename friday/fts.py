"""Safe FTS5 queries (bug fix, round 7).

Root cause of the "fts5: syntax error near <double quote>" error: memory.fts_query() quoted each word and then cut the whole string at 500
characters, so a long routine prompt could be cut in the middle of a quoted token, leaving an unclosed quote.

Rules here: tokenise (letters, digits and combining marks, so Hindi/Devanagari words stay whole), drop FTS5
operators and very short or stop words, wrap every token in double quotes with inner quotes doubled, join with OR,
and cap the NUMBER of tokens (never cut characters). An empty result means "use the LIKE fallback".
"""
from __future__ import annotations

import re

TOKEN_RX = re.compile(r"[^\W_]+(?:[ऀ-ॿ̀-ͯ]+[^\W_]*)*|[ऀ-ॿ]+", re.UNICODE)
OPERATORS = {"and", "or", "not", "near"}
MAX_TERMS = 32


def tokens(text: str, stop: set[str] | frozenset = frozenset(), min_len: int = 2) -> list[str]:
    out = []
    for w in TOKEN_RX.findall((text or "").lower()):
        if w in OPERATORS or w in stop or len(w) < min_len:
            continue
        if w not in out:
            out.append(w)
        if len(out) >= MAX_TERMS:
            break
    return out


def quote(token: str) -> str:
    return '"' + token.replace('"', '""') + '"'


def match_query(text: str, stop: set[str] | frozenset = frozenset(), min_len: int = 2) -> str:
    """An FTS5 MATCH string that can't be a syntax error, or '' (then use like_pattern instead)."""
    return " OR ".join(quote(t) for t in tokens(text, stop, min_len))


def like_pattern(text: str) -> str:
    """A LIKE pattern for the fallback (use with ESCAPE '\\')."""
    t = (text or "").strip()[:200]
    t = t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{t}%"
