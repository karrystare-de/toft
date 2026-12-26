"""The web addresses in an entry's text, by which a meeting is joined, and what a text may hold.

toft opens no address by itself, and asks none for anything: a page shows the first one whole, and
its owner opens it. The first is the one an invitation puts first (Zoom, Teams, Meet and Webex
do).

An invitation's address often has its meeting's password in it (`?pwd=`), and is of no use without
it. So an address is kept as it is, also where it looks like a secret by that part; one with a
login in it, or another secret, is refused as it is everywhere in toft."""

from __future__ import annotations

import re
from collections.abc import Iterator
from urllib.parse import urlsplit, urlunsplit

from toft.core.descriptions import looks_secret, refuse_secret

ADDRESS_MAX = 2000  # characters: no browser is sure to take a longer one
_ADDRESS = re.compile(r"https?://[^\s<>\"'`\\^{}|]+", re.IGNORECASE)
_AFTER = ".,;:!?*_"  # what ends a sentence, and no address
_MEETING = re.compile(r"([?&](?:pwd|passcode|p)=)[^&#]*", re.IGNORECASE)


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
    except ValueError:  # UnicodeError too: a host that is none
        return None
    if host.isascii():
        return address
    netloc = named if port is None else f"{named}:{port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def refuse_secrets(text: str, field: str) -> None:
    """SECRET_IN_TEXT when `text` holds a secret: beside its addresses, or in one but as a
    meeting's password."""
    if secret_address(text) is None:
        refuse_secret(_ADDRESS.sub(" ", text), field)
        return
    refuse_secret(text, field)  # says it as it is said everywhere


def secret_address(text: str) -> str | None:
    """The first address of `text` that holds a secret, not only its meeting's password."""
    return next((found[0] for found in _found(text) if _holds_secret(found[0])), None)


def _holds_secret(address: str) -> bool:
    try:
        parts = urlsplit(address)
    except ValueError:
        return True
    if "@" in parts.netloc:
        return True
    asked = _MEETING.sub(r"\1", f"?{parts.query}") if parts.query else ""
    return looks_secret(asked) or looks_secret(parts.fragment)
