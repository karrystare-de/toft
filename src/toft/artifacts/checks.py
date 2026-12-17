"""What an artifact keeps is checked before it is written: names, descriptions, tags and saved
views are persisted, so text that looks like a secret (a password, a token, a key, a
connection string: what run history would redact) is refused, naming the field and never
the text."""

from __future__ import annotations

import json
from collections.abc import Sequence

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.redact import Scrubber

NAME_MAX = 200
TAG_MAX = 100
DESCRIPTION_MAX = 2000
SHOWN_MAX = 100  # a reference a message repeats is at most this long

_PATTERNS = Scrubber()  # no values: only what looks like a secret by its shape


def invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)


def looks_secret(text: str) -> bool:
    return bool(_PATTERNS.spans(text))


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
    """`value` stripped, when it is 1 to `limit` characters on one line with no secret."""
    text = value.strip()
    if not text or len(text) > limit or not text.isprintable():
        raise invalid(
            f"`{field}` must be 1-{limit} characters on one line",
            f"Pass a shorter {field} without line breaks.",
        )
    refuse_secret(text, field)
    return text


def name(value: str) -> str:
    return one_line(value, "name", NAME_MAX)


def description(value: str | None) -> str | None:
    """A description ('' or None clears it), at most `DESCRIPTION_MAX` characters."""
    text = (value or "").strip()
    if not text:
        return None
    if len(text) > DESCRIPTION_MAX:
        raise invalid(
            f"the description is over {DESCRIPTION_MAX} characters",
            "Shorten it; a document holds longer text.",
        )
    refuse_secret(text, "description")
    return text


def tags(value: Sequence[str] | str) -> list[str]:
    """Tags from a list, a JSON list or comma-separated text: each on one line, nested ones
    (`oracle/performance`) with no empty part, each kept once in any case."""
    if isinstance(value, str):
        try:
            value = json.loads(value) if value.lstrip().startswith("[") else value.split(",")
        except ValueError:
            raise invalid("the tags are not a JSON list", 'Pass a, b or ["a", "b"].') from None
    if not isinstance(value, list | tuple) or not all(isinstance(t, str) for t in value):
        raise invalid("tags must be text", 'Pass a, b or ["a", "b"].')
    out: list[str] = []
    for given in value:
        tag = one_line(given.replace(",", " "), "tag", TAG_MAX) if given.strip() else ""
        if not tag:
            raise invalid("a tag is empty", "Pass one or more tags, e.g. --tags finance,q3")
        parts = tag.split("/")
        if any(not p.strip() for p in parts):
            raise invalid(
                "a nested tag has an empty part",
                "Separate a nested tag's parts with one `/`: oracle/performance.",
            )
        tag = "/".join(p.strip() for p in parts)
        if tag.casefold() not in {t.casefold() for t in out}:
            out.append(tag)
    if not out:
        raise invalid("no tags given", "Pass one or more tags, e.g. --tags finance,q3")
    return out


def tag_matches(wanted: str, tag: str) -> bool:
    """Whether `tag` is `wanted` or nested under it, in any case."""
    w, t = wanted.casefold(), tag.casefold()
    return t == w or t.startswith(w + "/")
