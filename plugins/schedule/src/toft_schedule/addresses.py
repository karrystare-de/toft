"""The web addresses in an entry's text, by which a meeting is joined, and what a text may hold.

toft opens no address by itself, and asks none for anything: a page shows the first one whole, and
its owner opens it. The first is the one an invitation puts first (Zoom, Teams, Meet and Webex
do).

An invitation's address often has its meeting's password in it (`?pwd=`), and is of no use without
it; and a classic one of Teams looks like a login (`19:meeting_...@thread.v2`), and is none. Those
two are let through, by their form. All else of a text and its addresses is held to
`toft.core.descriptions.refuse_secret`, as everywhere in toft: a login, a token in a path, and an
address after `password=`."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from urllib.parse import urlsplit, urlunsplit

from toft.core.descriptions import refuse_secret

ADDRESS_MAX = 2000  # characters: no browser is sure to take a longer one
_ADDRESS = re.compile(r"https?://[^\s<>\"'`\\^{}|]+", re.IGNORECASE)
_AFTER = ".,;:!?*_"  # what ends a sentence, and no address
# the name of a meeting's password, also in an address that another one goes on to (Google's)
_MEETING = re.compile(r"(?<=[?&])(?:pwd|passcode|p)=|(?<=%3f|%26)(?:pwd|passcode|p)%3d", re.I)
_TEAMS = re.compile(r"(?<=/l/meetup-join/)(19(?::|%3a)[\w-]+)(?:@|%40)(?=thread\.\w+/)", re.I)


def _found(text: str) -> Iterator[re.Match[str]]:
    return _ADDRESS.finditer(text)


def _ended(address: str) -> str:
    """Without what belongs to the sentence around it: a full stop, a bracket opened before it."""
    more = {closes: address.count(closes) - address.count(opens) for opens, closes in ("()", "[]")}
    ends = len(address)
    while ends:
        last = address[ends - 1]
        if more.get(last, 0) > 0:
            more[last] -= 1
        elif last not in _AFTER:
            break
        ends -= 1
    return address[:ends]


def addresses(text: str) -> list[str]:
    """The web addresses of `text` that can be opened, in its order, each once and as it will be
    opened: its host in the letters a browser asks for, so none looks like another."""
    return list(dict.fromkeys(_openable(text)))


def join_in(text: str) -> str | None:
    """The first of them, by which a meeting is joined: a list asks it of each entry it shows."""
    return next(_openable(text), None)


def _openable(text: str) -> Iterator[str]:
    kept = (_whole(_ended(found[0])) for found in _found(text))
    return (address for address in kept if address is not None)


def _whole(address: str) -> str | None:
    if len(address) > ADDRESS_MAX or not address.isprintable():
        return None
    try:
        parts = urlsplit(address)
        host, port = parts.hostname, parts.port
        if not host or "@" in parts.netloc or "%" in host:
            return None
        named = host if host.isascii() else host.encode("idna").decode("ascii")
        if named.encode().decode("idna") != unicodedata.normalize("NFKC", host.lower()):
            return None  # Python reads a letter as another one than browsers do: \u00df as ss
    except ValueError:  # UnicodeError too: a host that is none
        return None
    if host.isascii():
        return address
    netloc = named if port is None else f"{named}:{port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def refuse_secrets(text: str, field: str) -> None:
    """SECRET_IN_TEXT when `text` holds a secret, but for what an address to join by needs."""
    refuse_secret(_ADDRESS.sub(lambda found: _without_meetings(found[0]), text), field)


def _without_meetings(address: str) -> str:
    """An address without what makes a meeting's password, or Teams' name of one, look like a
    secret. The password itself stays: it may be a token that somebody took for one."""
    return _TEAMS.sub(r"\1 ", _MEETING.sub(" ", address))
