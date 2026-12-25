"""The rule for a text that is sent as it is typed: which one is late, and which may take the place
of the one there is."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from toft.core.errors import HandlerError
from toft.dispatch.writing import NUMBER_MAX, Writing, follows, goes_over, is_late


@dataclass(frozen=True)
class Place:
    edit: int = 7
    writer: str | None = "a"
    number: int | None = 3


@pytest.mark.parametrize(
    ("sent", "place", "late", "over"),
    [
        ({"writer": "a", "number": 4}, Place(), False, True),  # whatever it was made from
        ({"writer": "a", "number": 4, "base": 1}, Place(), False, True),
        ({"writer": "a", "number": 3}, Place(), True, True),
        ({"writer": "a", "number": 2, "base": 7}, Place(), True, True),
        ({"writer": "b", "number": 9, "base": 7}, Place(), False, True),
        ({"writer": "b", "number": 1, "base": 6}, Place(), False, False),
        ({"writer": "b", "number": 1}, Place(), False, False),
        ({"base": 7}, Place(), False, True),
        ({"base": 6}, Place(), False, False),
        ({}, Place(), False, False),
        # nobody's text is followed by nobody's: none of them can say that it is a later one
        ({}, Place(writer=None, number=None), False, False),
        ({"writer": "a", "number": 1}, Place(writer=None, number=None), False, False),
        ({"base": 0}, Place(edit=0, writer=None, number=None), False, True),
    ],
)
def test_which_text_is_late_and_which_goes_over_the_one_there_is(sent, place, late, over):
    new = Writing(**sent)
    assert (is_late(new, place), goes_over(new, place)) == (late, over)
    assert follows(new, place) == (new.writer is not None and new.writer == place.writer)


@pytest.mark.parametrize(
    "sent",
    [
        {"writer": "a"},
        {"number": 1},
        {"writer": "", "number": 1},
        {"writer": "a" * 101, "number": 1},
        {"writer": "password=halibut-8y", "number": 1},
        {"writer": "a", "number": -1},
        {"writer": "a", "number": NUMBER_MAX + 1},
    ],
)
def test_a_writer_counts_its_texts_and_says_no_secret(sent):
    with pytest.raises(HandlerError) as refused:
        Writing(**sent)
    assert refused.value.code == "INVALID_PARAMS" and "halibut" not in str(refused.value)
