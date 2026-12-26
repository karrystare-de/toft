"""The addresses of an invitation, and what of a text is a secret."""

from __future__ import annotations

from time import perf_counter

import pytest

from toft.core.errors import HandlerError
from toft_schedule.addresses import addresses, join_in, refuse_secrets, secret_address


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("Join at https://meet.example/abc.", ["https://meet.example/abc"]),
        ("(https://meet.example/a_(b)), or <http://x.example>", ["https://meet.example/a_(b)",
                                                                "http://x.example"]),
        ("**https://meet.example/abc**", ["https://meet.example/abc"]),
        ("[Join](https://meet.example/abc)", ["https://meet.example/abc"]),
        ("HTTPS://Meet.example/A?b=c#d", ["HTTPS://Meet.example/A?b=c#d"]),
        ("https://a.example https://a.example", ["https://a.example"]),
        ("ftp://a.example javascript:alert(1) file:///etc/passwd www.a.example", []),
        ("https:// https://?x https://a.example:99999/", []),
        ("https://user:pw@a.example/ https://user@a.example/", []),
        # another alphabet's letters look like ours, so the host is shown as a browser asks for it
        ("https://\u0440aypal.example/x", ["https://xn--aypal-uye.example/x"]),
        ("https://a.example/\u202egpj.exe", []),
        ("https://a.example/" + "a" * 2000, []),
    ],
)  # fmt: skip
def test_the_addresses_of_a_text(text, found):
    assert addresses(text) == found


@pytest.mark.parametrize("end", [")", "].", ")(", "https://"])
def test_a_long_end_of_an_address_takes_no_longer_than_its_letters(end):
    """100,000 brackets took 13 seconds, at each list that had the entry: now some milliseconds."""
    began = perf_counter()
    text = "https://a.example/x" + end * (200_000 // len(end))
    assert join_in(text) == next(iter(addresses(text)), None)
    refuse_secrets(text, "description")
    assert perf_counter() - began < 5  # a hundred times what it takes, on any computer


def test_the_first_address_is_found_without_reading_the_others():
    assert join_in("Room 4") is None
    assert join_in("https://u:p@a.example https://b.example/x, https://c.example") == (
        "https://b.example/x"
    )


@pytest.mark.parametrize(
    "text",
    [
        "https://us02web.example/j/81?pwd=Q2FybGFhbmRCb2IrVGhy.1",
        "https://teams.example/l/meetup-join/19%3ameeting_Nz@thread.v2/0?context=%7b%22Tid%22%7d",
        "https://meet.example/j.php?MTID=m1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d",
        "Meeting ID: 812 3456 7890\nPasscode: 482913",
    ],
)
def test_an_invitation_holds_no_secret(text):
    refuse_secrets(text, "description")


@pytest.mark.parametrize(
    "text",
    [
        "password=Hunter22secret",
        "https://user:Hunter22secret@a.example/",
        "https://a.example/?token=ghp_abcdefghijklmnopqrstuvwxyz0123456789",
        "https://us02web.example/j/81?pwd=abc and password=Hunter22secret",
    ],
)
def test_any_other_secret_is_refused(text):
    with pytest.raises(HandlerError) as e:
        refuse_secrets(text, "description")
    assert e.value.code == "SECRET_IN_TEXT" and "Hunter22" not in e.value.message + e.value.hint


def test_the_address_that_holds_one_is_named_for_an_import():
    assert (
        secret_address("https://a.example https://u:pw@b.example/ x") == "https://u:pw@b.example/"
    )
