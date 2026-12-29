"""What a person says a thing is for, its description and its tags, refused before anything is
kept when it can't be: both are an artifact's (`artifacts.describe`, `artifacts.tag`), and a module
that makes the thing first, or registers its artifact later, refuses a bad one before it makes any.

A secret is refused, never redacted: an artifact keeps what it is given. So the test is the
redaction patterns of `toft.core.redact` (on the text as given and URL-decoded), made
stricter for a value after a secret's name, which must look like a secret by its length and
mix of characters (`token=bucket rate limiter` and `password: see vault` are kept). Prose such
as "my password is X" names no secret in a form that can be told apart from plain text: it is
not caught."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from urllib.parse import unquote, unquote_plus

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.redact import (
    BAR,
    SEPARATOR,
    Scrubber,
    is_secret_name,
    unmistakable_credentials,
)

DESCRIPTION_MAX = 2000
TAG_MAX = 100
# What `str.isprintable` lets by, as Unicode has them as letters, marks or symbols, and yet shows
# nothing: the grapheme joiner, Hangul's fillers, two Khmer vowels, Mongolian's own selectors and
# the empty braille cell.
_UNSEEN = re.compile(r"[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180d\u180f\u2800\u3164\uffa0]")
# How the character before one of them looks (an emoji in colour): nothing without that one.
_SELECTORS = re.compile(r"[\ufe00-\ufe0f\U000e0100-\U000e01ef]")
SECRET_MIN = 8  # a value after a secret's name shorter than this is no secret
SECRET_PLAIN = 20  # one this long is a secret whatever its characters

_PATTERNS = Scrubber()  # no values: only what looks like a secret by its shape
_NAMED = re.compile(rf"(?P<name>[\w.-]{{1,64}})(?:{BAR}|{SEPARATOR})(?P<value>.*)", re.S)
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


def one_line(value: str, field: str, limit: int) -> str:
    """`value` in NFC and stripped, when it is 1 to `limit` characters on one line, each one
    that shows, with no secret."""
    text = unicodedata.normalize("NFC", value).strip()
    if not text or len(text) > limit or not text.isprintable():
        raise _invalid(
            f"`{field}` must be 1-{limit} characters on one line, each one that shows",
            f"Pass a shorter {field} without line breaks or invisible characters.",
        )
    refuse_secret(text, field)
    return text


def checked_tags(given: Sequence[str]) -> list[str]:
    """Tags; each one given may hold several, split by commas. Each on one line, a nested one
    (`oracle/performance`) with no empty part, each kept once in any case."""
    out: list[str] = []
    for tag in (t for item in given for t in item.split(",")):
        if not tag.strip():
            raise _invalid("a tag is empty", "Pass one or more tags, e.g. finance q3")
        parts = one_line(tag, "tag", TAG_MAX).split("/")
        if any(not p.strip() for p in parts):
            raise _invalid(
                "a nested tag has an empty part",
                "Separate a nested tag's parts with one `/`: oracle/performance.",
            )
        tag = "/".join(p.strip() for p in parts)
        if tag.casefold() not in {t.casefold() for t in out}:
            out.append(tag)
    if not out:
        raise _invalid("no tags given", "Pass one or more tags, e.g. finance q3")
    return out


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)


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


def without_credentials(text: str) -> tuple[str | None, tuple[int, ...]]:
    """What a draft keeps of `text`, and which of its lines, from 1, it leaves out as a credential
    stands on them: a private key has several. It keeps None of a text that holds one without them
    too, or that has nothing else."""
    each = text.split("\n")
    out = {n for n, line in enumerate(each, 1) if looks_secret(line)}
    for start, end in unmistakable_credentials(text):
        out.update(range(text.count("\n", 0, start) + 1, text.count("\n", 0, end) + 2))
    rest = "\n".join(line for n, line in enumerate(each, 1) if n not in out)
    if looks_secret(rest) or (out and not rest.strip()):
        return None, ()
    return rest, tuple(sorted(out))


def secret_shaped(value: str) -> bool:
    """Whether a value after a secret's name looks like a secret: `SECRET_MIN` characters
    of two classes (lower, upper, digit, symbol), or `SECRET_PLAIN` in one word."""
    text = _SCHEME.sub("", value.strip().strip("'\"`\\"), count=1).strip()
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


def refuse_secret(text: str, field: str, hint: str | None = None) -> None:
    """SECRET_IN_TEXT when `text` looks like it holds a secret; the refusal names `field`,
    never the text. `hint`: what helps where nobody typed it."""
    if looks_secret(text):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "SECRET_IN_TEXT",
            f"`{field}` looks like it holds a secret (a password, a token, a key or a "
            "connection string), and an artifact keeps what it is given",
            hint
            or "Leave the credential out: keep it in the vault (toft vault) and name or "
            "describe the artifact without it.",
        )
