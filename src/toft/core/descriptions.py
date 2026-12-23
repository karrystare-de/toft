"""What a person says a thing is for, refused before anything is kept when it can't be: a
description is an artifact's (`artifacts.describe`), and a module that makes the thing first, or
registers its artifact later, refuses a bad one before it makes any.

A secret is refused, never redacted: an artifact keeps what it is given. So the test is the
redaction patterns of `toft.core.redact` (on the text as given and URL-decoded), made
stricter for a value after a secret's name, which must look like a secret by its length and
mix of characters (`token=bucket rate limiter` and `password: see vault` are kept). Prose such
as "my password is X" names no secret in a form that can be told apart from plain text: it is
not caught."""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import unquote, unquote_plus

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.redact import Scrubber, is_secret_name

DESCRIPTION_MAX = 2000
# What `str.isprintable` lets by, as Unicode has them as letters, marks or symbols, and yet shows
# nothing: the grapheme joiner, Hangul's fillers, two Khmer vowels, Mongolian's own selectors and
# the empty braille cell.
_UNSEEN = re.compile(r"[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180d\u180f\u2800\u3164\uffa0]")
# How the character before one of them looks (an emoji in colour): nothing without that one.
_SELECTORS = re.compile(r"[\ufe00-\ufe0f\U000e0100-\U000e01ef]")
SECRET_MIN = 8  # a value after a secret's name shorter than this is no secret
SECRET_PLAIN = 20  # one this long is a secret whatever its characters

_PATTERNS = Scrubber()  # no values: only what looks like a secret by its shape
_NAMED = re.compile(r"""(?P<name>[\w.-]{1,64})["']?[ \t]*[:=][ \t]*(?P<value>.*)""", re.S)
_SCHEME = re.compile(r"(?:bearer|basic|token|digest)[ \t]+", re.IGNORECASE)


def description(value: str | None) -> str | None:
    """A description ('' or None clears it), at most `DESCRIPTION_MAX` characters."""
    text = unicodedata.normalize("NFC", value or "").strip()
    if not text:
        return None
    if len(text) > DESCRIPTION_MAX:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"the description is over {DESCRIPTION_MAX} characters",
            "Shorten it; a document holds longer text.",
        )
    refuse_secret(text, "description")
    return text


def shows(text: str) -> bool:
    """Whether `text` is on one line and each character of it shows: a name that shows nothing
    can't be told from none, and a word that hides a character is not the word it looks like."""
    seen = _SELECTORS.sub("", text).strip()
    return bool(seen) and text.isprintable() and not _UNSEEN.search(text)


def looks_secret(text: str) -> bool:
    """Whether `text`, as given or URL-decoded, holds what looks like a secret: a connection
    string, a credential, a token, or a secret-looking value after a secret's name."""
    for form in {text, unquote(text), unquote_plus(text)}:
        for start, end in _PATTERNS.spans(form):
            named = _NAMED.fullmatch(form[start:end])
            if named is None or not is_secret_name(named["name"]):
                return True  # a connection string, a bearer credential, a known token
            if secret_shaped(named["value"]):
                return True
    return False


def secret_shaped(value: str) -> bool:
    """Whether a value after a secret's name looks like a secret: `SECRET_MIN` characters
    of two classes (lower, upper, digit, symbol), or `SECRET_PLAIN` in one word."""
    text = _SCHEME.sub("", value.strip().strip("'\""), count=1).strip()
    if " " in text or len(text) < SECRET_MIN:
        return False
    classes = sum(
        (
            any(c.islower() for c in text),
            any(c.isupper() for c in text),
            any(c.isdigit() for c in text),
            any(not c.isalnum() and c not in "_-./" for c in text),
        )
    )
    return classes >= 2 or len(text) >= SECRET_PLAIN


def refuse_secret(text: str, field: str) -> None:
    """SECRET_IN_TEXT when `text` looks like it holds a secret; the refusal names `field`,
    never the text."""
    if looks_secret(text):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "SECRET_IN_TEXT",
            f"`{field}` looks like it holds a secret (a password, a token, a key or a "
            "connection string), and an artifact keeps what it is given",
            "Leave the credential out: keep it in the vault (toft vault) and name or "
            "describe the artifact without it.",
        )
