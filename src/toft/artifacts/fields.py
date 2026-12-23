"""What an artifact keeps is refused before it is written when it can't be kept: a name, tag or
saved view off its rules, or one that looks like it holds a secret. The rules a module needs
before it registers an artifact, a secret's and a description's, are core's
(`toft.core.descriptions`)."""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence

from toft.core.descriptions import looks_secret, refuse_secret
from toft.core.errors import ErrorCategory, HandlerError

NAME_MAX = 200
TAG_MAX = 100
KIND_MAX = 50
SHOWN_MAX = 100  # a reference a message repeats is at most this long


def invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)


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


def name_keys(values: Sequence[str]) -> set[str]:
    return {name_key(value) for value in values}


def kind(value: str | None) -> str | None:
    """A kind, as its module names it within a type (a document's `design`), or None."""
    return None if value is None else one_line(value, "kind", KIND_MAX)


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
