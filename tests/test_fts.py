"""Round 7 bug fix: FTS5 queries built from user or routine text can never be a syntax error."""
from __future__ import annotations

import sqlite3

import pytest

from friday import fts
from friday.memory import Memory, fts_query

NASTY = ['say "hi"', "it's Ansh's", "time: 10:30", "co-op e-mail", "prefix* wild*", "(brackets) [x] {y}",
         "emoji 🎉🙂 party", "मेरा नाम गुरजशन है", "", "   ", '"', '""', "'", "AND OR NOT NEAR", "a:b:c",
         "^start -minus +plus", 'unbalanced "quote', "NEAR(a b, 3)", "col:value", "\\back\\slash", "%_% like"]


def _db():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE VIRTUAL TABLE t USING fts5(x, tokenize='unicode61 remove_diacritics 2')")
    db.execute("INSERT INTO t VALUES ('hello world'), ('Ansh mail party'), ('मेरा नाम गुरजशन है')")
    return db


@pytest.mark.parametrize("text", NASTY)
def test_match_query_is_always_valid_fts5(text):
    q = fts.match_query(text)
    if q:
        _db().execute("SELECT * FROM t WHERE t MATCH ?", (q,)).fetchall()    # must not raise
        assert all(part.startswith('"') and part.endswith('"') for part in q.split(" OR "))
    for op in ("AND", "NOT", "NEAR"):
        assert f" {op} " not in q


def test_the_daily_check_prompt_that_used_to_fail():
    """A long routine prompt: the old code cut the string at 500 characters, mid-quote."""
    prompt = open("tests/fixtures/long_routine_prompt.txt", encoding="utf-8").read() * 3   # the old daily check
    q = fts_query(prompt)
    assert q.count('"') % 2 == 0 and len(q.split(" OR ")) <= fts.MAX_TERMS
    _db().execute("SELECT * FROM t WHERE t MATCH ?", (q,)).fetchall()


def test_hindi_words_stay_whole_and_operators_drop():
    assert fts.tokens("मेरा नाम गुरजशन") == ["मेरा", "नाम", "गुरजशन"]
    assert fts.tokens("cats AND dogs NEAR birds") == ["cats", "dogs", "birds"]
    assert fts.quote('he"llo') == '"he""llo"'


@pytest.mark.parametrize("text", NASTY)
def test_memory_search_never_raises_and_falls_back_to_like(tmp_path, text):
    m = Memory(tmp_path / "m.db")
    m.add("Ansh's birthday is on 3 March (party at 7:30)")
    m.add("मेरा नाम गुरजशन है")
    m.add("discount 50%_off code")
    m.search(text)                                       # never raises
    m.relevant(text)


def test_like_fallback_finds_short_words_and_treats_wildcards_literally(tmp_path):
    m = Memory(tmp_path / "m.db")
    m.add("go to gym")
    m.add("discount 50%_off code")
    m.add("discount 50 off")
    assert [r["text"] for r in m.search("go")] == ["go to gym"]      # too short for FTS -> LIKE
    assert [r["text"] for r in m.search("50%_")] == ["discount 50%_off code"]
    assert m.search("") == [] and m.search("   ") == []


def test_notes_search_treats_wildcards_literally(core):
    from friday.features.store import store
    st = store(core)
    st.add_note("100% sure")
    st.add_note("100 percent")
    assert [n["text"] for n in st.notes("100%")] == ["100% sure"]
