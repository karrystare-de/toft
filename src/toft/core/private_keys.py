"""How the text of a private key looks, told in this one place: the CLI reads one whole where a
password is one line, and what logs in with a secret must never send a key as a password. No
key is read here (that takes a driver): only where in a text it begins and ends.

What people save has more in it than the key: an editor's byte order mark, a comment, openssl's
`Bag Attributes`, quotes, an indent. That is left out. A key's passphrase, when it has one, is
the line after the key's last, with its spaces as they are.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

BEGIN, END = "-----BEGIN ", "-----END "
_PUTTY, _PUTTY_LAST = "PuTTY-User-Key-File-", "Private-MAC:"
# a whole key in PuTTY's own format, among other text; to the end of its lines when it is cut
PUTTY_KEY = re.compile(
    rf"{_PUTTY}\d+:(?:[^\n]{{0,200}}\n){{0,400}}?[^\n]{{0,20}}{_PUTTY_LAST}[^\n]{{0,200}}"
    rf"|{_PUTTY}\d+:(?:[^\n]{{0,200}}(?:\n|\Z)){{0,400}}"
)
_BAG = "Bag Attributes"  # openssl writes these lines before a key
_FIRST = re.compile(r"-----BEGIN ((?:[A-Z0-9]+ )*PRIVATE KEY)-----")
_LAST = re.compile(r"-----END (?:[A-Z0-9]+ )*PRIVATE KEY-----")
_OTHER = re.compile(r"-----BEGIN [A-Z0-9 ]+-----")
# a public key's line (each kind's data begins with a length below 256), and the first
# characters of an OpenSSH private key's data
_DATA = re.compile(r"(?:ssh|ecdsa|sk)-\S+\s+AAAA[A-Za-z0-9+/]{16}|b3BlbnNzaC1rZXktdjE")
_AROUND = " \t\ufeff\"'"


class NotAPrivateKey(ValueError):
    """A text that is part of a key, or another kind of one: `str(exc)` says what it is
    (`is a key in PuTTY's own format`), never any of it."""


@dataclass(frozen=True)
class KeyText:
    """A private key's own lines, each ended by a `\\n`, and its passphrase."""

    text: str = field(repr=False)
    passphrase: str | None = field(default=None, repr=False)


def begins(line: str) -> bool:
    """Whether a key's text begins with `line`, so that more lines belong to it."""
    return BEGIN in line or line.strip(_AROUND).startswith((_PUTTY, _BAG))


def ends(line: str) -> bool:
    """Whether `line` is the last of a key's text."""
    return END in line or line.startswith(_PUTTY_LAST)


def ends_private_key(line: str) -> bool:
    """Whether `line` is the last of a private key: its passphrase may follow."""
    return _LAST.fullmatch(line.strip(_AROUND)) is not None


def key_in(text: str) -> KeyText | None:
    """The private key in `text`, or None for a text that is none (a password, say).
    NotAPrivateKey for one that holds a key, or part of one, that can't be taken from it."""
    lines = re.split(r"\r\n|\r|\n", text)
    bare = [line.strip(_AROUND) for line in lines]
    if any(line.startswith(_PUTTY) for line in bare):
        raise NotAPrivateKey("is a key in PuTTY's own format")
    first = next((n for n, line in enumerate(bare) if _FIRST.fullmatch(line)), None)
    if first is None:
        _refuse_part_of_a_key(text, bare)
        return None
    last = next((n for n in range(first, len(bare)) if _LAST.fullmatch(bare[n])), None)
    if last is None:
        raise NotAPrivateKey("is a private key cut off before its last line")
    after = "\n".join(lines[last + 1 :]).strip("\n")
    if "\n" in after:
        raise NotAPrivateKey("has more than a passphrase after its private key")
    return KeyText("\n".join(bare[first : last + 1]) + "\n", after or None)


def _refuse_part_of_a_key(text: str, bare: list[str]) -> None:
    if any(_OTHER.fullmatch(line) for line in bare):
        raise NotAPrivateKey("is a certificate or a public key, not a private one")
    if BEGIN.strip() in text or END.strip() in text:
        raise NotAPrivateKey("holds a private key that is not whole, on lines of its own")
    if _DATA.search(text):
        raise NotAPrivateKey("is a public key, or a private one without its first line")
    if len([line for line in bare if line]) > 1:
        raise NotAPrivateKey("has more than one line, and no private key in them")
