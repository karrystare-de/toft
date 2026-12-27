"""What a description may be (`toft.core.descriptions`)."""

from __future__ import annotations

import pytest

from toft.core.descriptions import DESCRIPTION_MAX, description, shows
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
        "| password | hunter2-Marker |",
        "| **Password:** | hunter2-Marker |",
        "/back?code=4f0AbC7Qz9XkW2vB1nM5tR",
        r"the body is {\"password\": \"hunter2Xy9\"}",
        "password='hunter2Xy9",
    ],
    ids=[
        "a connection string",
        "encoded in a URL",
        "a value after a secret's name",
        "a table's row",
        "a table's row with a colon",
        "an address's code",
        "JSON in a string",
        "a quote that is never closed",
    ],
)
def test_one_that_looks_like_it_holds_a_secret_is_refused_without_it(text):
    with pytest.raises(HandlerError) as caught:
        description(text)
    assert caught.value.code == "SECRET_IN_TEXT"
    assert "hunter2" not in caught.value.message + (caught.value.hint or "")


@pytest.mark.parametrize(
    "text",
    [
        "token=bucket rate limiter",
        "password: see vault",
        "key: id",
        "| pass | test_v2 |",  # tables, as in the same words with a colon
        "| token | ab1def |",
        "| auth | service-v2 |",
        "| password | step_2 |",
        "| Password: | see vault |",
        r"the body is {\"password\": \"required\"}",  # as JSON is written in a string
    ],
)
def test_words_about_a_secret_are_kept(text):
    assert description(text) == text


@pytest.mark.parametrize(
    "text", ["Acme", "Café", "ab c", "서울", "\u2764\ufe0f sales", "辻\U000e0100", "-"]
)
def test_a_text_whose_every_character_shows(text):
    assert shows(text)


@pytest.mark.parametrize(
    "text",
    [
        "",
        " ",
        "a\nb",
        "a\u200bb",  # no width, by Unicode's own word for it
        "\ufeffa",
        *("\u3164", "\u2800", "\u034f", "\uffa0", "\u115f", "\u17b4", "\u180b"),  # letters, it says
        "a\u3164",
        "\ufe0f",  # how the character before it looks, and there is none
    ],
)
def test_a_text_that_hides_a_character_or_shows_nothing(text):
    assert not shows(text)
