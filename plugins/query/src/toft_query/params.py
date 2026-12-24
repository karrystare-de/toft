"""Params of the query operations (light: no driver)."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.scoped_paths import Outside, OutsidePath
from toft.dispatch.fetch import FetchAll, FetchMany, FetchOne

QUERY = "query"  # the `complete` type of a query's name: `query.list` lists them
SHOWN_REVISIONS = 20
Engine = Literal["oracle", "postgres", "sqlite"]  # the platforms db runs SQL on
NAME_HELP = (
    "The query's name: lower-case letters, digits, `_`, `.` and `-` (`orders.by-region`). "
    "From a tenant, personal:NAME is one of personal's, to read."
)
REV_HELP = "Revision N of it (default: the one saved last)."


def _name(help: str = NAME_HELP) -> Any:
    return field(metadata={"help": help, "positional": True, "complete": QUERY})


@dataclass(frozen=True, kw_only=True)
class SaveParams(Params):
    name: str = _name()
    sql: str | None = field(
        default=None,
        metadata={
            "help": "The SQL: one SELECT (or WITH ... SELECT), kept exactly as given. Its "
            "values are binds, given when it runs: :name (Oracle, SQLite) or %(name)s "
            "(PostgreSQL). A shell can change what is in quotes: give longer SQL with file.",
            "positional": True,
            "unrecorded": True,  # the query keeps it; run history keeps its size
        },
    )
    file: OutsidePath | None = field(
        default=None,
        metadata={
            "help": "A UTF-8 file with the SQL, instead of the SQL itself: read as it is, so no "
            "shell changes it.",
            "outside": Outside(),
        },
    )
    engine: Engine = field(
        metadata={"help": "The platform it is written for: a query runs only with a profile on it."}
    )
    description: str | None = field(
        default=None,
        metadata={
            "help": "What it is for, replacing what it says (default: kept; '' clears it).",
            "unrecorded": True,
        },
    )
    after: int | None = field(
        default=None,
        metadata={
            "help": "The revision this text was made from: the save is refused when another one "
            "is the latest by now. 0: only as a new query (default: save it in any case)."
        },
    )
    dry_run: bool = field(
        default=False, metadata={"help": "Only say whether it would be saved, and as what."}
    )

    def __post_init__(self) -> None:
        if (self.sql is None) == (self.file is None):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "give the SQL (`sql`) or the file it is in (`file`)"
                + (", not both" if self.sql is not None else ""),
                "A file is read as it is, in UTF-8: toft query save NAME --file FILE --engine "
                "ENGINE",
            )
        if self.after is not None and self.after < 0:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "`after` is below 0",
                "Give the number of the revision the text was made from, or 0 for a new query.",
            )


@dataclass(frozen=True, kw_only=True)
class ShowParams(Params):
    name: str = _name()
    rev: int | None = field(default=None, metadata={"help": REV_HELP})
    limit: int = field(
        default=SHOWN_REVISIONS,
        metadata={"help": f"List at most this many revisions (default {SHOWN_REVISIONS})."},
    )


@dataclass(frozen=True, kw_only=True)
class TextParams(Params):
    name: str = _name()
    rev: int | None = field(default=None, metadata={"help": REV_HELP})


@dataclass(frozen=True, kw_only=True)
class DiffParams(Params):
    name: str = _name()
    a: int = field(metadata={"help": "The revision to compare from.", "positional": True})
    b: int = field(metadata={"help": "The revision to compare it with.", "positional": True})


def _edited() -> Any:
    return field(
        metadata={
            "help": "An edited text, as it is typed: nothing keeps it.",
            "unrecorded": True,  # run history keeps its size
        }
    )


@dataclass(frozen=True, kw_only=True)
class CompareParams(Params):
    name: str = _name()
    sql: str = _edited()
    rev: int | None = field(default=None, metadata={"help": REV_HELP})


@dataclass(frozen=True, kw_only=True)
class BindsParams(Params):
    sql: str = _edited()
    engine: Engine = field(metadata={"help": "The platform it is written for."})


@dataclass(frozen=True, kw_only=True)
class RenameParams(Params):
    name: str = _name()
    to: str = field(metadata={"help": "Its new name.", "positional": True})


def _wide() -> Any:
    return field(
        default=False,
        metadata={
            "help": "More columns: how many lines the last change added and removed, and the "
            "first of them."
        },
    )


@dataclass(frozen=True, kw_only=True)
class ListParams(Params):
    wide: bool = _wide()


@dataclass(frozen=True, kw_only=True)
class SearchParams(Params):
    text: str = field(
        metadata={
            "help": "The words to look for in the names, descriptions, tags and SQL; each must "
            "match, in any case. A word that starts with - goes after --: search -- -x.",
            "positional": True,
            "unrecorded": True,
        }
    )
    limit: int = field(default=20, metadata={"help": "At most this many (default 20)."})
    wide: bool = _wide()


@dataclass(frozen=True, kw_only=True)
class DoctorParams(Params):
    repair: bool = field(
        default=False,
        metadata={"help": "Fix what is found; without it, only list it and how to fix it."},
    )


@dataclass(frozen=True, kw_only=True)
class FetchParams(Params):
    """What every fetch of a saved query takes; each verb adds db's own params of it."""

    name: str = _name("The query to run: one of this level's own.")
    profile: str = field(
        metadata={
            "help": "The profile to run it with, on the query's own platform.",
            "positional": True,
            "complete": "profile",
        }
    )
    binds: Mapping[str, Any] = field(
        default_factory=dict,
        metadata={
            "help": "A value for each bind the SQL declares, by name, e.g. region=EU: text, "
            "numbers, true/false or null. They reach only the database: run history, logs and "
            "errors never keep them."
        },
    )
    rev: int | None = field(default=None, metadata={"help": REV_HELP})


def _fetch_params(verb: type[FetchOne] | type[FetchMany] | type[FetchAll]) -> type[FetchParams]:
    """`FetchParams` with the params db's `verb` adds (`max_rows`, `to`, `size` ...): the same
    fields, so a saved query is read with everything its SQL is."""
    return dataclasses.make_dataclass(
        f"{verb.__name__}Params",
        verb.own_fields(),
        bases=(FetchParams,),
        frozen=True,
        kw_only=True,
        module=__name__,
    )


FetchOneParams = _fetch_params(FetchOne)
FetchManyParams = _fetch_params(FetchMany)
FetchAllParams = _fetch_params(FetchAll)
