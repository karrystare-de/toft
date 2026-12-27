"""What an artifact keeps is refused before it is written when it can't be kept: a name, tag or
saved view off its rules, or one that looks like it holds a secret. The rules a module needs
before it registers an artifact, a secret's, a tag's and a description's, are core's
(`toft.core.descriptions`)."""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from typing import Self

from toft.core.descriptions import looks_secret, one_line
from toft.core.errors import ErrorCategory, HandlerError

NAME_MAX = 200
KIND_MAX = 50
SHOWN_MAX = 100  # a reference a message repeats is at most this long


class Naming(HandlerError):
    """A refusal that says the name of something the caller did not name so: what is called almost
    as they typed, what is called so already, what they gave the id of. Such a name may be a title
    of the owner's. They see it, and `ArtifactsHandler` keeps `names`, each as the message or the
    hint has it, out of run history and the log."""

    names: tuple[str, ...] = ()

    def of(self, *names: str) -> Self:
        self.names += tuple(filter(None, names))
        return self


def invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)


def shown(ref: str) -> str:
    """`ref` as a message may repeat it: quoted, unless it is long or looks like a secret."""
    if len(ref) > SHOWN_MAX or looks_secret(ref) or not ref.isprintable():
        return "(the one given)"
    return repr(ref)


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


def tag_matches(wanted: str, tag: str) -> bool:
    """Whether `tag` is `wanted` or nested under it, in any case."""
    w, t = wanted.casefold(), tag.casefold()
    return t == w or t.startswith(w + "/")


def has_tags(have: Sequence[str], wanted: Sequence[str]) -> bool:
    """Whether `have` holds each tag `wanted`, itself or one nested under it, in any case."""
    return all(any(tag_matches(w, t) for t in have) for w in wanted)
