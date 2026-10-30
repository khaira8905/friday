"""Hindi (Devanagari) and Hinglish commands reach the fast path; replies follow the user's language."""
from __future__ import annotations

import pytest

from friday import fastpath, hindi


@pytest.mark.parametrize("dev,latin", [
    ("वॉल्यूम बढ़ाओ", "volume badhao"),
    ("कितने बजे हैं", "kitne baje hain"),
    ("आज की तारीख क्या है", "aaj ki tarikh kya hai"),
    ("बंद करो", "band karo"),
    ("करना", "karna"),
    ("स्क्रीन लॉक करो", "screen lock karo"),
    ("वापस करो", "wapas karo"),
])
def test_transliteration(dev, latin):
    assert hindi.to_hinglish(dev) == latin


def test_latin_text_untouched():
    assert hindi.to_hinglish("Open Downloads please") == "Open Downloads please"


@pytest.mark.parametrize("text,tool,args", [
    ("वॉल्यूम बढ़ाओ", "set_volume", {"action": "up"}),
    ("volume badhao na", "set_volume", {"action": "up"}),
    ("कितने बजे हैं", "time_now", {}),
    ("abhi kitne baje hain", "time_now", {}),
    ("आज की तारीख क्या है", "time_now", {}),
    ("स्क्रीन लॉक करो", "lock_screen", {}),
    ("ब्राइटनेस 50 कर दो", "set_brightness", {"level": 50}),
    ("वॉल्यूम 30 कर दो", "set_volume", {"action": "set", "level": 30}),
    ("म्यूट करो", "set_volume", {"action": "mute"}),
])
def test_fast_path_in_hindi_and_hinglish(text, tool, args):
    i = fastpath.match(text)
    assert i and i.tool == tool and i.args == args


@pytest.mark.parametrize("text,cmd", [
    ("रुको", ("kill", "")),
    ("हो गया", ("continue", "")),
    ("जेमिनी पर स्विच करो", ("brain", "gemini")),
    ("claude pe switch karo", ("brain", "claude")),
    ("वापस करो", ("undo", "")),
    ("pichle 3 wapas karo", ("undo", "3")),
    ("पिछले 2 वापस करो", ("undo", "2")),
    ("स्टेटस", ("status", "")),
])
def test_control_in_hindi(text, cmd):
    assert fastpath.control(text) == cmd


def test_reply_language_follows_user(core):
    from friday.core import Task
    assert core.handle(Task(text="कितने बजे हैं")).startswith("Abhi ")
    assert core.handle(Task(text="what time is it")).startswith("It's ")
    assert core.handle(Task(text="aaj ki date kya hai")).startswith("Aaj ")


def test_hindi_lookalike_languages_are_redecoded():
    from friday.voice import HINDI_LOOKALIKES
    assert "ur" in HINDI_LOOKALIKES and "en" not in HINDI_LOOKALIKES
