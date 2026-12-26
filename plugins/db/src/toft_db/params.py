"""Params of the db module's operations (light: no driver)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from toft.core.ids import new_id
from toft.core.params import Params
from toft.core.scoped_paths import Outside, OutsidePath
from toft.dispatch.downloads import DownloadInto
from toft.dispatch.files import CsvOptions, ParquetOptions, own_name, refuse_other_format
from toft_db.platforms import PLATFORMS

PROFILE = {
    "help": "The profile: one on the oracle, postgres or sqlite platform.",
    "positional": True,
    "complete": "profile",
}
_CALL_HELP = (
    "{platform} connector values for this call only, over the profile's own, e.g. "
    "{example}; ignored for a profile on another platform."
)

Verb = Literal["probe", "list", "show", "fetch"]
DownloadFormat = Literal["parquet", "csv", "sql"]
ROW_FORMATS = ("parquet", "csv")  # a query's rows; `sql` is the DDL of objects
SQL_HELP = (
    "The query: one SELECT (or WITH ... SELECT); its values go in binds, as :name (Oracle, "
    "SQLite) or %(name)s (PostgreSQL). A wrong one is told by its line and its word."
)
BINDS_HELP = (
    "The query's bind values by name, e.g. region=EU: text, numbers, true/false or null. "
    "They reach only the database: run history, logs and errors never keep them."
)


@dataclass(frozen=True, kw_only=True)
class ProbeParams(Params):
    profile: str = field(metadata=PROFILE)


def _call_values(platform: str, *, query: bool = False) -> Any:
    """A call's own connector values for `platform` (`oracle={"arraysize": 500}`); the help's
    example acts on a query's cursor when `query`."""
    known = PLATFORMS[platform]
    example = known.query_example if query else known.example
    return field(
        default_factory=dict,
        # a person typed them: run history keeps their names, never a value in the wrong place
        metadata={
            "help": _CALL_HELP.format(platform=platform, example=example),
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
class SourceParams(Params):
    """What the fetch verbs read: a query on a profile's database, and its binds."""

    profile: str = field(metadata=PROFILE)
    sql: str = field(metadata={"help": SQL_HELP, "positional": True})
    binds: Mapping[str, Any] = field(default_factory=dict, metadata={"help": BINDS_HELP})
    oracle: Mapping[str, Any] = _call_values("oracle", query=True)
    postgres: Mapping[str, Any] = _call_values("postgres", query=True)


@dataclass(frozen=True, kw_only=True)
class ScreenParams(Params):
    """`db.screen`'s: a text, and the platform it is read as."""

    sql: str = field(metadata={"help": SQL_HELP, "positional": True})
    platform: Literal["oracle", "postgres", "sqlite"] = field(
        metadata={"help": "The platform whose SQL it is."}
    )


@dataclass(frozen=True, kw_only=True)
class DownloadParams(SourceParams, DownloadInto):
    """`db.download`'s: the rows of a query, or the DDL of objects, as files in a scope (a
    query's params with `sql` optional, and a `DownloadInto`)."""

    sql: str | None = field(  # type: ignore[assignment]  # optional: objects need none
        default=None,
        metadata={"help": "The query whose rows to write (parquet or csv). " + SQL_HELP},
    )
    objects: tuple[str, ...] = field(
        default=(),
        metadata={
            "help": "The objects whose DDL to write (format sql), each NAME or SCHEMA.NAME: one "
            "file each, {object}.sql (the object as named here) unless to_name says otherwise."
        },
    )
    format: DownloadFormat = field(
        default="parquet",
        metadata={
            "help": "parquet or csv for the rows of sql (to_name's ending must agree); sql for "
            "the DDL of objects."
        },
    )
    csv: CsvOptions | dict[str, Any] = field(
        default_factory=dict,
        metadata={"help": 'CSV options, as JSON, e.g. {"delimiter": ";", "encoding": "cp1252"}.'},
    )
    parquet: ParquetOptions | dict[str, Any] = field(
        default_factory=dict,
        metadata={"help": 'Parquet options, as JSON, e.g. {"compression": "snappy"}.'},
    )
    to_name: str | None = field(
        default=None,
        metadata={
            "help": "The file name: needed for the rows of sql (e.g. orders_{date}.parquet); "
            "for objects, default {object}.sql. May use {date}, {time} and {run_id}, and for "
            "objects {name}, {stem} and {ext}.",
            "ask": True,
        },
    )

    def __post_init__(self) -> None:
        # refused as the params parse: a plan has read the profile's secret before its hook runs
        if self.sql is None or self.to_name is None or self.format not in ROW_FORMATS:
            return
        # the plan fills the name with its own run id and time; any of each finds its faults
        example = f"orders_{{date}}.{self.format}"
        own_name(self.to_name, run_id=new_id(), now=datetime.now(), example=example)
        refuse_other_format(self.to_name, self.format, writes=ROW_FORMATS, others=("sql",))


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
    verb: Verb = field(metadata={"help": "What to do: probe, list, show or fetch."})
    schema: str | None = field(default=None, metadata={"help": "As db.list's."})
    pattern: str | None = field(default=None, metadata={"help": "As db.list's."})
    object: str | None = field(default=None, metadata={"help": "As db.show's."})
    sql: str | None = field(default=None, metadata={"help": "As db.fetch_all's."})
    binds: Mapping[str, Any] = field(default_factory=dict, metadata={"help": BINDS_HELP})
