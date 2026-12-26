"""toft.core.titles: what the owner calls a document or a task."""

from __future__ import annotations

import unicodedata

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.titles import checked_title, closest, of_title

EXAMPLE = 'toft docs new "Kafka naming"'


def test_a_title_is_kept_in_nfc_without_the_blanks_around_it():
    typed = unicodedata.normalize("NFD", "  café notes ")
    assert checked_title(typed, "title", EXAMPLE) == "caf\u00e9 notes"
    assert checked_title("x" * 200, "title", EXAMPLE) == "x" * 200
    assert checked_title("كتابة تقرير", "title", EXAMPLE) == "كتابة تقرير"


@pytest.mark.parametrize(
    "typed",
    ["", "   ", "two\nlines", "a\ttab", "x" * 201, "x" * 10_000, "marked\u200f", "\u202eabc"],
)
def test_a_title_is_one_line_of_what_shows(typed):
    with pytest.raises(HandlerError) as e:
        checked_title(typed, "to", EXAMPLE)
    assert (e.value.category, e.value.code) == (ErrorCategory.INVALID_INPUT, "INVALID_PARAMS")
    assert "`to`" in e.value.message and EXAMPLE in e.value.hint


@pytest.mark.parametrize("typed", ["personal:x", "@last", "@x"])
def test_a_title_never_starts_as_what_names_a_thing_otherwise(typed):
    with pytest.raises(HandlerError) as e:
        checked_title(typed, "title", EXAMPLE)
    assert e.value.code == "INVALID_PARAMS" and "`title`" in e.value.message


def test_the_closest_title_holds_what_was_typed_or_is_a_letter_away():
    titles = ["Kafka naming", "Kafka naming for billing", "Oracle SCN"]
    assert closest("naming", titles) == "Did you mean `Kafka naming`?"
    assert closest("Orcale SCN", titles) == "Did you mean `Oracle SCN`?"
    assert closest("zebra", titles) == "" == closest("", titles)
    assert closest("kafka", ["personal:Kafka naming"]) == "Did you mean `personal:Kafka naming`?"
    assert closest("Orcale SCN", ["personal:Oracle SCN"]) == "Did you mean `personal:Oracle SCN`?"


@pytest.mark.parametrize("typed", ["doi soat", "Đối soat", "ĐỐI SOÁT"])
def test_the_closest_title_is_found_without_its_marks(typed):
    assert closest(typed, ["Kho", "Đối soát đơn hàng"]) == "Did you mean `Đối soát đơn hàng`?"


def test_what_artifacts_refused_speaks_of_a_title():
    secret = HandlerError(ErrorCategory.INVALID_INPUT, "SECRET_IN_TEXT", "`name` holds one", "Hint")
    assert of_title(secret).message == "the title holds one" and of_title(secret).hint == "Hint"
    other = HandlerError(ErrorCategory.CONFLICT, "ARTIFACT_EXISTS", "`name` is taken", "Hint")
    assert of_title(other) is other
