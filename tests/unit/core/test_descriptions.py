"""What a description may be (`toft.core.descriptions`)."""

from __future__ import annotations

import pytest

from toft.core.descriptions import DESCRIPTION_MAX, description
from toft.core.errors import HandlerError


def test_a_description_is_kept_stripped_and_in_one_unicode_form():
    assert description("  Orders of a region\nby day ") == "Orders of a region\nby day"
    assert description("Cafe\u0301") == "Caf\u00e9"
    assert [description(text) for text in (None, "", " \n ")] == [None] * 3  # it says nothing


def test_one_that_is_too_long_is_refused_by_its_length_without_the_spaces_around_it():
    longest = "x" * DESCRIPTION_MAX
    assert description(f" {longest} ") == longest
    with pytest.raises(HandlerError) as caught:
        description(longest + "x")
    assert caught.value.code == "INVALID_PARAMS"
    assert str(DESCRIPTION_MAX) in caught.value.message and caught.value.hint


@pytest.mark.parametrize(
    "text",
    [
        "from postgres://app:hunter2-Marker@db/shop",
        "from postgres%3A%2F%2Fapp%3Ahunter2-Marker%40db%2Fshop",
        "api_key: hunter2-Marker",
    ],
    ids=["a connection string", "encoded in a URL", "a value after a secret's name"],
)
def test_one_that_looks_like_it_holds_a_secret_is_refused_without_it(text):
    with pytest.raises(HandlerError) as caught:
        description(text)
    assert caught.value.code == "SECRET_IN_TEXT"
    assert "hunter2" not in caught.value.message + (caught.value.hint or "")


@pytest.mark.parametrize("text", ["token=bucket rate limiter", "password: see vault", "key: id"])
def test_words_about_a_secret_are_kept(text):
    assert description(text) == text
