"""Devanagari -> Hinglish (Latin) transliteration, so the fast path understands Hindi typed or spoken
in Devanagari ("वॉल्यूम बढ़ाओ" -> "volume badhao", "कितने बजे हैं" -> "kitne baje hain").

Rough on purpose: Hinglish spelling as people text it, with schwa deletion at word ends and in the
common V-C-C-V position. Only used for matching local commands; the brain always gets the original text.
"""
from __future__ import annotations

import re
import unicodedata

DEVANAGARI = re.compile(r"[ऀ-ॿ]")

CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r", "ल": "l", "व": "v",
    "श": "sh", "ष": "sh", "स": "s", "ह": "h", "ळ": "l",
}
NUKTA_FORMS = {"क": "k", "ख": "kh", "ग": "g", "ज": "z", "ड": "d", "ढ": "dh", "फ": "f", "य": "y"}
VOWELS = {"अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ऋ": "ri", "ए": "e", "ऐ": "ai",
          "ओ": "o", "औ": "au", "ऑ": "o", "ऍ": "e"}
MATRAS = {"ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u", "ृ": "ri", "े": "e", "ै": "ai", "ो": "o",
          "ौ": "au", "ॉ": "o", "ॅ": "e"}
SIGNS = {"ं": "n", "ँ": "n", "ः": "h"}
VIRAMA, NUKTA = "्", "़"
DIGITS = {chr(0x0966 + i): str(i) for i in range(10)}

# Loanwords that come out of transliteration spelled differently from how the fast path expects them.
WORDS = {
    "taim": "time", "volyum": "volume", "valyum": "volume", "volum": "volume", "lok": "lock",
    "skrin": "screen", "skreen": "screen", "laiptop": "laptop", "laptop": "laptop", "kampyutar": "computer",
    "kampyutr": "computer", "braitnes": "brightness", "braitanes": "brightness", "myut": "mute",
    "saund": "sound", "opan": "open", "open": "open", "noteped": "notepad", "notpaid": "notepad",
    "kroma": "chrome", "krom": "chrome", "daunlod": "downloads", "daunlods": "downloads",
    "daunloads": "downloads", "dokyument": "documents", "dokyuments": "documents", "desktop": "desktop",
    "pratishat": "percent", "parsent": "percent", "stetas": "status", "yuzej": "usage",
    "andu": "undo", "stop": "stop", "pauz": "pause", "jemini": "gemini", "jeminai": "gemini",
    "klod": "claude", "klaud": "claude", "svich": "switch", "switch": "switch", "dait": "date",
    "det": "date", "vapas": "wapas", "tarikh": "tarikh", "tareekh": "tarikh",
    "vois": "voice", "voyas": "voice", "vais": "voice", "voys": "voice", "not": "note", "mesej": "message",
    "maisej": "message", "vhatsaep": "whatsapp", "vhatsaaip": "whatsapp", "vhatsep": "whatsapp",
    "vatsaep": "whatsapp", "vhatsap": "whatsapp", "vatsep": "whatsapp", "teligram": "telegram",
    "telegram": "telegram", "imel": "email", "eemel": "email", "let": "late", "minat": "minute",
}


def has_devanagari(text: str) -> bool:
    return bool(DEVANAGARI.search(text))


def _word(w: str) -> str:
    # Units: [consonant, vowel or None (inherent a), explicit virama?] or [None, vowel] for independent vowels.
    units: list[list] = []
    i = 0
    while i < len(w):
        ch = w[i]
        nxt = w[i + 1] if i + 1 < len(w) else ""
        if ch in CONSONANTS:
            cons = CONSONANTS[ch]
            if nxt == NUKTA:
                cons = NUKTA_FORMS.get(ch, cons)
                i += 1
            units.append([cons, None, False])
        elif ch in VOWELS:
            units.append([None, VOWELS[ch], False])
        elif ch in MATRAS and units and units[-1][0] is not None:
            units[-1][1] = MATRAS[ch]
        elif ch == VIRAMA and units:
            units[-1][2] = True
        elif ch in SIGNS:
            if units and units[-1][0] is not None and units[-1][1] is None:
                units[-1][1] = "a"   # anusvara after an inherent vowel keeps it: बंद -> band
            units.append([None, SIGNS[ch], False])
        elif ch in DIGITS:
            units.append([None, DIGITS[ch], False])
        elif ch not in (NUKTA, "‍", "‌"):
            units.append([None, ch, False])
        i += 1

    spoken: list[bool] = []          # does unit k end in a pronounced vowel?

    def is_vowelish(k: int) -> bool:
        return 0 <= k < len(spoken) and spoken[k]

    out = []
    for k, (cons, vowel, virama) in enumerate(units):
        spoken.append(not virama and (cons is None or vowel is not None))
        if cons is None:
            out.append(vowel)
            continue
        if virama:
            out.append(cons)
            continue
        if vowel is not None:
            out.append(cons + vowel)
            continue
        if k == len(units) - 1:
            out.append(cons)                       # word-final schwa: कम -> kam, not kama
        elif is_vowelish(k - 1) and k + 1 < len(units) and units[k + 1][0] is not None                 and units[k + 1][1] is not None:
            out.append(cons)                       # V C(a) C+matra: कितने -> kitne, करना -> karna
        else:
            out.append(cons + "a")
            spoken[k] = True
    s = "".join(out)
    return WORDS.get(s, s)


def to_hinglish(text: str) -> str:
    if not has_devanagari(text):
        return text
    text = unicodedata.normalize("NFC", text).replace("।", ".")
    return re.sub(r"[ऀ-ॿ‌‍]+", lambda m: _word(m.group(0)), text)
