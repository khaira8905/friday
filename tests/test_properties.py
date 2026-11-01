"""Phase 35: property-based tests (hypothesis) for the FTS sanitiser, the permission gate and the policy parser."""
from __future__ import annotations

import sqlite3

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from friday import design, fts, permissions
from friday.policy_rules import validate

ANY_TEXT = st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=300)
DB = sqlite3.connect(":memory:", check_same_thread=False)
DB.execute("CREATE VIRTUAL TABLE t USING fts5(x, tokenize='unicode61 remove_diacritics 2')")
DB.execute("INSERT INTO t VALUES ('hello world'), ('मेरा नाम')")


@settings(max_examples=400, deadline=None)
@given(ANY_TEXT)
def test_fts_query_is_always_valid(text):
    q = fts.match_query(text)
    assert len(q.split(" OR ")) <= fts.MAX_TERMS if q else True
    if q:
        DB.execute("SELECT * FROM t WHERE t MATCH ?", (q,)).fetchall()
    for part in filter(None, q.split(" OR ")):
        assert part.startswith('"') and part.endswith('"') and part.count('"') % 2 == 0


@settings(max_examples=200, deadline=None)
@given(ANY_TEXT)
def test_like_pattern_escapes_wildcards(text):
    p = fts.like_pattern(text)
    inner = p[1:-1]
    i = 0
    while i < len(inner):                    # every % or _ inside is escaped
        if inner[i] == "\\":
            i += 2
            continue
        assert inner[i] not in "%_"
        i += 1


VALUES = st.sampled_from(["auto", "ask", "off", "always", "", "AUTO", "yes", False, True, 1, None])
ACTION_KEYS = st.sampled_from(list(permissions.ACTIONS) + ["payment", "type_password", "edit_policy", "x"])


@settings(max_examples=300, deadline=None)
@given(st.dictionaries(ACTION_KEYS, VALUES, max_size=8), st.integers(-5, 200))
def test_permissions_validation_never_accepts_fixed_rules_or_bad_values(actions, cap):
    why = permissions.validate({"permissions": {"actions": actions, "hourly_auto_cap": cap}})
    ok_values = all(permissions.norm(v) in permissions.VALUES for v in actions.values())
    ok_keys = all(k in permissions.ACTIONS for k in actions)
    assert (why == "") == (ok_values and ok_keys and 0 <= cap <= permissions.MAX_HOURLY)


@settings(max_examples=150, deadline=None)
@given(st.dictionaries(st.sampled_from(list(permissions.ACTIONS)), st.sampled_from(["auto", "ask", "off"]), max_size=10),
       st.dictionaries(st.text(min_size=1, max_size=20), st.sampled_from(["auto", "ask", "off"]), max_size=4))
def test_permission_block_round_trips_through_the_policy_parser(actions, contacts):
    import yaml
    block = permissions.to_block({"actions": actions, "contacts": contacts})
    raw = yaml.safe_load(block)
    assert permissions.validate(raw) == ""
    for k, v in actions.items():
        assert permissions.norm(raw["permissions"]["actions"][k]) == v
    assert len(raw["permissions"]["contacts"] or {}) <= len(contacts)


class _Core:
    """The bits of a core that permissions.direct() reads."""
    def __init__(self, task):
        self.current = task


@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(origin=st.sampled_from(["user", "phone", "brain:claude", "brain:gemini", "brain:local", "routine", "system",
                               "schedule", "brain:evil"]),
       channel=st.sampled_from(["desktop", "terminal", "phone", "schedule", "routine", None]),
       tainted=st.booleans(), routine=st.booleans(), attachments=st.booleans())
def test_auto_only_for_direct_untainted_requests(origin, channel, tainted, routine, attachments):
    from friday.core import Task
    task = None if channel is None else Task(text="x", channel=channel, attachments=["a.png"] if attachments else [],
                                             flags={**({"tainted": "read"} if tainted else {}),
                                                    **({"routine": "r"} if routine else {})})
    ok, why = permissions.direct(_Core(task), origin)
    if origin in ("user", "phone"):
        assert ok
    elif ok:                                    # a brain may only act "directly" for the user's own clean task
        assert origin.startswith("brain:") and task is not None and channel in ("desktop", "terminal", "phone")
        assert not tainted and not routine and not attachments
    else:
        assert why


@settings(max_examples=60, deadline=None)
@given(st.dictionaries(st.sampled_from(["tiers", "zones", "permissions", "x"]),
                       st.one_of(st.none(), st.integers(), st.text(max_size=10), st.lists(st.text(max_size=5), max_size=3),
                                 st.dictionaries(st.text(max_size=5), st.text(max_size=5), max_size=3)), max_size=4))
def test_policy_parser_rejects_garbage_without_crashing(junk):
    import yaml
    text = yaml.safe_dump(junk)
    assert validate(text, {}) != ""           # never accepted, never an exception


@settings(max_examples=150, deadline=None)
@given(st.dictionaries(st.sampled_from(list(design.TOKENS)), st.from_regex(r"#[0-9a-f]{6}", fullmatch=True),
                       min_size=len(design.TOKENS), max_size=len(design.TOKENS)))
def test_contrast_problems_match_the_wcag_rule(tokens):
    from friday import themes
    probs = design.problems(tokens)
    text_ok = themes.contrast(tokens["text"], tokens["bg"]) >= 4.5
    assert text_ok == (not any(p.startswith("text on bg") for p in probs))
