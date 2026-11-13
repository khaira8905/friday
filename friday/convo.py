"""Phase 43: long conversations are compressed so they cost fewer tokens.

Claude keeps a conversation as a resumed `claude -p` session, and every resumed turn re-sends the whole history. After
`brain.compress_after_turns` turns (default 16) on one channel, the older part of the chat is summarised in ~120 words
by one text-only call (the local model if it is loaded, else Claude Haiku), the session is dropped, and the next
request starts a fresh session that carries the summary instead. The local model's history is trimmed the same way
(summary + the last few messages). Gemini keeps its existing short window (last 6 requests) and is never sent a
summary made from another brain's conversation.

Summaries live in memory only (core.convo_summaries). They are wrapped as untrusted data in the prompt, because they
can contain text Friday read from pages or mail.
"""
from __future__ import annotations

import secrets
import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from friday.core import Friday

KEEP_LOCAL = 6
ASK = ("Summarise this earlier part of a conversation between the user and Friday (their desktop assistant) in at most "
       "120 words: what the user asked for, what was decided or done, names, dates and numbers that may matter "
       "later. Plain sentences, no preamble. Roman script only.\n\n")


def limit(core: "Friday") -> int:
    try:
        return max(6, int(core.settings.get("brain.compress_after_turns", 16)))
    except (TypeError, ValueError):
        return 16


def _store(core: "Friday") -> dict:
    if not hasattr(core, "convo_summaries"):
        core.convo_summaries = {}
        core.convo_turns = {}
    return core.convo_summaries


def summary(core: "Friday", channel: str) -> str:
    return _store(core).get(channel, "")


def transcript(core: "Friday", channel: str, keep_last: int = 4) -> str:
    msgs = [m for m in core.messages if m.get("channel") == channel and m.get("role") in ("user", "friday")]
    older = msgs[:-keep_last] if len(msgs) > keep_last else []
    lines = [f"{'User' if m['role'] == 'user' else 'Friday'}: {m['text'][:300]}" for m in older[-40:]]
    prev = summary(core, channel)
    return ("Earlier summary: " + prev + "\n" if prev else "") + "\n".join(lines)


def summarise(core: "Friday", text: str) -> str:
    """One text-only call; falls back to the user's recent requests if no brain may be used."""
    from friday.core import Task
    if not text.strip():
        return ""
    local = core.brains.get("local")
    brain = None
    try:
        if local is not None and local.loaded():
            brain = local
    except Exception:  # noqa: BLE001
        pass
    if brain is None and core.mode != "offline":
        brain = core.brains.get("claude")
    if brain is not None:
        task = Task(ASK + text, channel=f"summary-{secrets.token_hex(3)}", model=None if brain is local else "haiku",
                    flags={"no_tools": True})
        try:
            res = brain.run(task)
            if res.ok and res.text.strip():
                return res.text.strip()[:900]
        except Exception:  # noqa: BLE001 — summarising is best-effort
            pass
        finally:
            getattr(brain, "sessions", {}).pop(task.channel, None)
            getattr(brain, "histories", {}).pop(task.channel, None)
    asked = [ln[6:] for ln in text.splitlines() if ln.startswith("User: ")][-6:]
    return ("Earlier the user asked: " + " | ".join(asked))[:900] if asked else ""


def after_turn(core: "Friday", brain, channel: str, wait: bool = False) -> None:
    """Count the turn; when the channel reaches the limit, compress in the background and start fresh."""
    if channel.startswith(("heartbeat", "dictation", "summary")):
        return
    _store(core)
    n = core.convo_turns.get(channel, 0) + 1
    core.convo_turns[channel] = n
    if n < limit(core):
        return
    core.convo_turns[channel] = 0

    def work() -> None:
        text = transcript(core, channel)
        s = summarise(core, text)
        if s:
            core.convo_summaries[channel] = s
        getattr(brain, "sessions", {}).pop(channel, None)          # Claude: the next turn starts a new session
        hist = getattr(brain, "histories", {}).get(channel)
        if hist:                                                   # local: keep only the last few messages
            brain.histories[channel] = (hist[0][-KEEP_LOCAL:], hist[1])
        core.audit.log("convo_compress", {"channel": channel}, "-", "auto", f"{len(text)} chars -> {len(s)}",
                       origin="system")
    t = threading.Thread(target=work, daemon=True, name="friday-compress")
    t.start()
    if wait:
        t.join(120)


def prompt_lines(core: "Friday", channel: str) -> list[str]:
    s = summary(core, channel)
    if not s:
        return []
    from friday.tools.base import untrusted
    return ["Summary of the earlier part of this conversation (older turns were compressed to save tokens):",
            untrusted(s, "conversation summary")]
