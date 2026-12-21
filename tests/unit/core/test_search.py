"""Search over a catalog: the FTS5 query a person's words make, a snippet cut around its
matches, and the limit check."""

from __future__ import annotations

import pytest

from toft.core.errors import HandlerError
from toft.core.search import (
    AROUND_CHARS,
    MATCH_CHARS,
    bounded_snippet,
    check_limit,
    fts_query,
    phrase,
)


def test_each_word_is_a_quoted_phrase_and_every_word_must_match():
    assert fts_query('ORA-01031 NEAR a* "x', "toft x search y") == (
        '"ORA-01031" AND "NEAR" AND "a*" AND """x"'
    )
    assert fts_query("a\x00b", "e") == '"a" AND "b"'  # a control character splits words
    assert fts_query("Straße", "e", term=lambda w: f"({phrase(w)} OR x)") == '("Straße" OR x)'


def test_no_word_is_invalid_params_with_the_example():
    with pytest.raises(HandlerError) as raised:
        fts_query(" \t\x01 ", "toft lookups search VND")
    assert raised.value.code == "INVALID_PARAMS"
    assert raised.value.hint == "Pass the words: toft lookups search VND"


def test_a_snippet_keeps_a_few_words_around_each_match():
    assert bounded_snippet("a  **VND**\n b") == "a **VND** b"  # short: on one line, whole
    big = bounded_snippet("x" * 5000 + " **VND** " + "y" * 5000 + " **USD** " + "z" * 5000)
    assert big.count("**VND**") == 1 and big.count("**USD**") == 1
    assert len(big) <= 3 * AROUND_CHARS + 2 * len("**VND**")
    assert big.startswith("…") and big.endswith("…")
    word = bounded_snippet("**" + "z" * 5000 + "**")
    assert word == "**" + "z" * (MATCH_CHARS - 1) + "…**"
    assert len(bounded_snippet("**open " + "w" * 5000)) <= MATCH_CHARS + AROUND_CHARS + 4


@pytest.mark.parametrize("limit", [0, -1])
def test_a_limit_below_1_is_refused(limit):
    with pytest.raises(HandlerError) as raised:
        check_limit(limit)
    assert (raised.value.code, raised.value.message) == ("INVALID_PARAMS", "`limit` is below 1")
    check_limit(1)
