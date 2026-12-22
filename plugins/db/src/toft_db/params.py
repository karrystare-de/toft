"""Params of the db module's operations (light: no driver)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from toft.core.params import Params
from toft.core.scoped_paths import Outside, OutsidePath

PROFILE = {
    "help": "The profile: one on the oracle, postgres or sqlite platform.",
    "positional": True,
    "complete": "profile",
}
_CALL_HELP = (
    "{platform} connector values for this call only, over the profile's own, e.g. "
    "{example}; ignored for a profile on another platform."
)
# a value that acts on every call here: list and show open no server-side cursor (itersize)
_EXAMPLE = {"oracle": "arraysize=500", "postgres": "statement_timeout_ms=30000"}

Verb = Literal["probe", "list", "show"]


@dataclass(frozen=True, kw_only=True)
class ProbeParams(Params):
    profile: str = field(metadata=PROFILE)


def _call_values(platform: str) -> Any:
    """A call's own connector values for `platform` (`oracle={"arraysize": 500}`)."""
    return field(
        default_factory=dict,
        # a person typed them: run history keeps their names, never a value in the wrong place
        metadata={
            "help": _CALL_HELP.format(platform=platform, example=_EXAMPLE[platform]),
            "names_only": True,
        },
    )


@dataclass(frozen=True, kw_only=True)
class ListParams(Params):
    profile: str = field(metadata=PROFILE)
    schema: str | None = field(
        default=None,
        metadata={
            "help": "Only this schema's objects (None: every schema the login sees that is "
            "not the database's own)."
        },
    )
    pattern: str | None = field(
        default=None,
        metadata={
            "help": "Only the objects whose names match it, any case: * is any text and ? "
            "one character (ORD*)."
        },
    )
    oracle: Mapping[str, Any] = _call_values("oracle")
    postgres: Mapping[str, Any] = _call_values("postgres")


@dataclass(frozen=True, kw_only=True)
class ShowParams(Params):
    profile: str = field(metadata=PROFILE)
    object: str = field(
        metadata={
            "help": "The object: NAME, in the login's own schema, or SCHEMA.NAME; quote a "
            'name to keep its case ("Orders").',
            "positional": True,
        }
    )
    oracle: Mapping[str, Any] = _call_values("oracle")
    postgres: Mapping[str, Any] = _call_values("postgres")


@dataclass(frozen=True, kw_only=True)
class FileParams(Params):
    """`db.sqlite`'s: a database file and what to do with it (one of the public verbs)."""

    # its name only, for messages: the parent call planned the profile
    profile: str = field(metadata={"help": "The sqlite profile whose file it is."})
    database: OutsidePath = field(
        # one file, read: it is opened read-only and immutable, so SQLite makes nothing
        # beside it (types/sqlite)
        metadata={"help": "The SQLite database file.", "outside": Outside()}
    )
    verb: Verb = field(metadata={"help": "What to do: probe, list or show."})
    schema: str | None = field(default=None, metadata={"help": "As db.list's."})
    pattern: str | None = field(default=None, metadata={"help": "As db.list's."})
    object: str | None = field(default=None, metadata={"help": "As db.show's."})
