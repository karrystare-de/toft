"""Params of the lookups operations (light: no driver)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from toft.core.params import Params

LOOKUP = "lookup"  # the `complete` type of a lookup's name: `lookups.list` lists them
NAME_HELP = "The lookup's name: lower-case letters, digits, `_`, `.` and `-` (`mappings.currency`)."
# What a lookup's value may be: any JSON. The params check takes the JSON types at the top
# (a params field is never `Any`), any mapping too, and anything inside: the plugin's own
# check refuses inside what JSON cannot hold, and a mapping key that is no text, at the top
# as inside (INVALID_VALUE). On the command line a word is text, several words a list.
Json = str | int | float | bool | None | Sequence[Any] | Mapping[Any, Any]


def _name(more: str = "") -> Any:
    return field(metadata={"help": NAME_HELP + more, "positional": True, "complete": LOOKUP})


@dataclass(frozen=True, kw_only=True)
class NameParams(Params):
    name: str = _name(" From a tenant, personal:NAME is one of personal's.")


@dataclass(frozen=True, kw_only=True)
class RemoveParams(Params):
    name: str = _name()
    dry_run: bool = field(
        default=False, metadata={"help": "Only say which lookup would be deleted."}
    )


@dataclass(frozen=True, kw_only=True)
class CopyParams(Params):
    name: str = field(
        metadata={
            "help": "Personal's lookup to copy into this tenant: personal:NAME.",
            "positional": True,
            "complete": LOOKUP,
        }
    )
    to: str | None = field(
        default=None, metadata={"help": "The copy's name here (default: personal's name)."}
    )


@dataclass(frozen=True, kw_only=True)
class SetParams(Params):
    name: str = _name()
    data: Json = field(
        metadata={
            "help": "The value: any JSON, at most 1 MiB of it, never a secret. On the command "
            "line a word is text (007 stays 007), several words are a list of texts, and "
            "--json-value reads the word as JSON.",
            "positional": True,
            "unrecorded": True,  # run history keeps its size: it may hold anything
        }
    )
    json_value: bool = field(
        default=False,
        metadata={
            "help": "Read `data` (one text) as JSON: how the command line gives a number, a "
            'list or a mapping, e.g. \'{"704": "VND"}\'.'
        },
    )
    tags: tuple[str, ...] | None = field(
        default=None, metadata={"help": "Its tags, replacing those it has (default: kept)."}
    )
    description: str | None = field(
        default=None, metadata={"help": "What it is for, replacing what it says (default: kept)."}
    )


@dataclass(frozen=True, kw_only=True)
class ListParams(Params):
    tag: str | None = field(default=None, metadata={"help": "Only the lookups with this tag."})


@dataclass(frozen=True, kw_only=True)
class SearchParams(Params):
    text: str = field(
        metadata={
            "help": "The words to look for in the names, descriptions, tags and values; each "
            "must match, in any case and with or without its marks. A word that starts "
            "with - goes after --: search -- -x.",
            "positional": True,
            "unrecorded": True,
        }
    )
    limit: int = field(default=20, metadata={"help": "At most this many (default 20)."})


@dataclass(frozen=True, kw_only=True)
class DoctorParams(Params):
    repair: bool = field(
        default=False,
        metadata={"help": "Fix what is found; without it, only list it and how to fix it."},
    )
