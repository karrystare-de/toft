"""The addresses of an invitation, and what of a text is a secret."""

from __future__ import annotations

from time import perf_counter

import pytest

from toft.core.errors import HandlerError
from toft_schedule.addresses import addresses, join_in, refuse_secrets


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
        # Python would ask another host than a browser does: strasse.example, xn--n3h of a \u200d
        ("https://stra\u00dfe.example/x https://b.example", ["https://b.example"]),
        ("https://\u03b1\u03c2.example/ https://a\u200db.example/", []),
        ("https://m\u00fcnchen.example/x", ["https://xn--mnchen-3ya.example/x"]),
        ("https://M\u00dcNCHEN.example/x", ["https://xn--mnchen-3ya.example/x"]),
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
        # Teams, as it was, by the mail and by its page, in a channel, and as it is now
        "https://teams.example/l/meetup-join/19%3ameeting_MjY5NzVhYjQtZmE4MS00YjQ2LTk2ZDItNzE2NzA0"
        "OTRlMWY4%40thread.v2/0?context=%7b%22Tid%22%3a%2211111111-2222-3333-4444-555555555555%22"
        "%2c%22Oid%22%3a%2266666666-7777-8888-9999-000000000000%22%7d",
        "https://teams.example/l/meetup-join/19:meeting_MjY5NzVhYjQ@thread.v2/0?context={%22Tid%22}",
        "https://teams.example/l/meetup-join/19%3a0123456789abcdef%40thread.tacv2/1700000000000",
        "https://teams.example/meet/2345678901234?p=AbCdEf123GhIjKl",
        # Zoom, and what Google makes of it
        "https://us02web.example/j/81234567890?pwd=Q2FybGFhbmRCb2IrVGhy.1",
        "https://us02web.example/w/812?tk=AbCdEf-12345_abcdefGHIJ.DQYAAAA&pwd=Q2FybGFhbmRC&uuid=WN_a",
        "https://www.example/url?q=https%3A%2F%2Fus02web.example%2Fj%2F81%3Fpwd%3DQ2FybGFhbmRCb2Ir"
        "VGhy&sa=D&source=calendar",
        "https://meet.example/abc-defg-hij?authuser=0&hs=122",
        "https://acme.example/acme/j.php?MTID=m1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d",
        "https://acme.example/meet/pr1234567890",
        "https://docs.example/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdefg/edit",
        "Meeting ID: 812 3456 7890\nPasscode: 482913",
        "Password: see the vault. https://a.example/vault",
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
        # in the path, as in any other text of toft's
        "https://a.example/ghp_abcdefghijklmnopqrstuvwxyz0123456789",
        "https://a.example/AKIAIOSFODNN7EXAMPLE/x",
        "https://a.example/eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_Xg",
        "https://hooks.slack.com" + "/services/T0A1B2C3D/B0A1B2C3D4/" + "a1B2" * 6,
        "Password=https://a.example/Hunter22secret",
        "https://a.example/#access_token=Hunter22secret",
        # and where a meeting has its own
        "https://us02web.example/j/81?pwd=ghp_abcdefghijklmnopqrstuvwxyz0123456789",
        "https://teams.example/l/meetup-join/19%3aghp_abcdefghijklmnopqrstuvwxyz0123456789%40thread.v2/0",
        "https://a.example/x/19:user@thread.v2:Hunter22secret@b.example/",
        "https://a.example/l/meetup-join/19%3ameeting_Nz%40thread.v2/0?token=Hunter22secret",
    ],
)
def test_any_other_secret_is_refused(text):
    with pytest.raises(HandlerError) as e:
        refuse_secrets(text, "description")
    assert e.value.code == "SECRET_IN_TEXT" and "Hunter22" not in e.value.message + e.value.hint
