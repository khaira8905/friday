"""The reply-language rule (Round 9b): Friday writes English, or Hinglish in Roman letters. Never Devanagari.

  * The user wrote or spoke Hindi or Hinglish  -> reply in Hinglish, Roman script.
  * Anything else                               -> reply in English.

The rule is in every brain's system prompt (Claude, Gemini, local) and in SOUL.md. Models still slip, so every
reply also passes `roman()` before it is shown, stored or sent: any Devanagari left is transliterated.
Speech is separate: the voice engine may convert text internally for pronunciation; the shown text stays Roman.
"""
from __future__ import annotations

import re

from friday import hindi

RULE = ("Language: write replies only in English or in Hinglish (Hindi written in Roman/Latin letters). Never use "
        "Devanagari or any other Indic script. If the user wrote or spoke in Hindi or Hinglish, reply in Hinglish in "
        "Roman letters; otherwise reply in English.")
_HINGLISH = re.compile(
    r"\b(kya|kyu|kyun|kaise|kaisa|kab|kahan|kaun|hai|hain|hoon|hun|tha|thi|nahi|nahin|haan|karo|kar do|kardo|"
    r"karna|kholo|khol do|chalao|badhao|ghatao|batao|bata do|bhejo|bhej do|dikhao|sunao|likho|padho|ruko|"
    r"mera|meri|mere|mujhe|mujhko|tum|tumhara|aap|aapka|humko|hume|aaj|kal|abhi|baje|kitna|kitne|kitni|"
    r"wapas|ho gaya|theek|thik|accha|acha|bhai|yaar|ko|ki|ka|ke|pe|par|se|aur|bhi|toh|matlab)\b", re.I)
_STRONG = re.compile(r"\b(karo|kar do|kardo|kholo|khol do|chalao|badhao|ghatao|batao|bata do|bhejo|bhej do|dikhao|"
                     r"sunao|likho|padho|ruko|mujhe|kitne baje|ho gaya|nahi|nahin)\b", re.I)


def wants_hinglish(text: str) -> bool:
    """True when the user's own words are Hindi (Devanagari) or Hinglish; two Hinglish words are enough."""
    if hindi.has_devanagari(text or ""):
        return True
    return len(_HINGLISH.findall(text or "")) >= 2 or bool(_STRONG.search(text or ""))


def hint(text: str) -> str:
    """One line for the prompt of this request, so small local models don't have to work the rule out."""
    return ("Reply language for this request: Hinglish in Roman letters (no Devanagari)." if wants_hinglish(text)
            else "Reply language for this request: English.")


def roman(text: str) -> str:
    """The post-check: the same text with every Devanagari run written in Roman letters. Other text is untouched."""
    if not text or not hindi.has_devanagari(text):
        return text
    out = hindi.to_hinglish(text)
    return re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), out)   # sentence capitals
