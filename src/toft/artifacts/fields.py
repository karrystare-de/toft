"""What an artifact keeps is refused before it is written when it can't be kept: a name,
description, tag or saved view off its rules, or one that looks like it holds a secret.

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
from toft.core.redact import Scrubber, is_secret_name

NAME_MAX = 200
TAG_MAX = 100
KIND_MAX = 50
DESCRIPTION_MAX = 2000
SHOWN_MAX = 100  # a reference a message repeats is at most this long
SECRET_MIN = 8  # a value after a secret's name shorter than this is no secret
SECRET_PLAIN = 20  # one this long is a secret whatever its characters

_PATTERNS = Scrubber()  # no values: only what looks like a secret by its shape
_NAMED = re.compile(r"""(?P<name>[\w.-]{1,64})["']?[ \t]*[:=][ \t]*(?P<value>.*)""", re.S)
_SCHEME = re.compile(r"(?:bearer|basic|token|digest)[ \t]+", re.IGNORECASE)


def invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)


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


def shown(ref: str) -> str:
    """`ref` as a message may repeat it: quoted, unless it is long or looks like a secret."""
    if len(ref) > SHOWN_MAX or looks_secret(ref) or not ref.isprintable():
        return "(the one given)"
    return repr(ref)


def one_line(value: str, field: str, limit: int) -> str:
    """`value` in NFC and stripped, when it is 1 to `limit` characters on one line, each one
    that shows, with no secret."""
    text = unicodedata.normalize("NFC", value).strip()
    if not text or len(text) > limit or not text.isprintable():
        raise invalid(
            f"`{field}` must be 1-{limit} characters on one line, each one that shows",
            f"Pass a shorter {field} without line breaks or invisible characters.",
        )
    refuse_secret(text, field)
    return text


def name(value: str) -> str:
    return one_line(value, "name", NAME_MAX)


def name_key(value: str) -> str:
    """What a name is compared by: in NFC and casefolded (`Straße` is `STRASSE`)."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", value).strip().casefold())


def kind(value: str | None) -> str | None:
    """A kind, as its module names it within a type (a document's `design`), or None."""
    return None if value is None else one_line(value, "kind", KIND_MAX)


def description(value: str | None) -> str | None:
    """A description ('' or None clears it), at most `DESCRIPTION_MAX` characters."""
    text = unicodedata.normalize("NFC", value or "").strip()
    if not text:
        return None
    if len(text) > DESCRIPTION_MAX:
        raise invalid(
            f"the description is over {DESCRIPTION_MAX} characters",
            "Shorten it; a document holds longer text.",
        )
    refuse_secret(text, "description")
    return text


def tags(given: Sequence[str]) -> list[str]:
    """Tags; each one given may hold several, split by commas. Each on one line, a nested one
    (`oracle/performance`) with no empty part, each kept once in any case."""
    out: list[str] = []
    for tag in (t for item in given for t in item.split(",")):
        if not tag.strip():
            raise invalid("a tag is empty", "Pass one or more tags, e.g. finance q3")
        parts = one_line(tag, "tag", TAG_MAX).split("/")
        if any(not p.strip() for p in parts):
            raise invalid(
                "a nested tag has an empty part",
                "Separate a nested tag's parts with one `/`: oracle/performance.",
            )
        tag = "/".join(p.strip() for p in parts)
        if tag.casefold() not in {t.casefold() for t in out}:
            out.append(tag)
    if not out:
        raise invalid("no tags given", "Pass one or more tags, e.g. finance q3")
    return out


def tag_matches(wanted: str, tag: str) -> bool:
    """Whether `tag` is `wanted` or nested under it, in any case."""
    w, t = wanted.casefold(), tag.casefold()
    return t == w or t.startswith(w + "/")


def has_tags(have: Sequence[str], wanted: Sequence[str]) -> bool:
    """Whether `have` holds each tag `wanted`, itself or one nested under it, in any case."""
    return all(any(tag_matches(w, t) for t in have) for w in wanted)


def check_limit(limit: int) -> None:
    """INVALID_PARAMS for a `limit` below 1: a list of at most no rows is a mistake."""
    if limit < 1:
        raise invalid("`limit` is below 1", "Pass --limit 1 or more.")
