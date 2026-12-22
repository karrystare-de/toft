"""Ops made up for the document's tests: one of each shape a real op will have. Registered by
the `fakes` fixture, under names no real op takes. `kept_ops` puts OPS back as it was."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Literal

from toft.core.config import Config
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft_pipeline.ops import OPS, Columns, Op, OpKind


@contextmanager
def kept_ops() -> Iterator[None]:
    """Take back what is registered meanwhile."""
    before = dict(OPS)
    try:
        yield
    finally:
        OPS.clear()
        OPS.update(before)


@dataclass(frozen=True, kw_only=True)
class CsvOptions(Config):
    """An option block: its fields are args, and `types` is a mapping its owner fills."""

    delimiter: str = ","
    types: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class ReadArgs(Params):
    """Read a source."""

    table: str
    headers: Mapping[str, Any] = field(default_factory=dict)
    binds: Mapping[str, Any] = field(default_factory=dict)
    csv: CsvOptions | dict[str, Any] = field(default_factory=CsvOptions)
    rows: int | None = None


@dataclass(frozen=True, kw_only=True)
class PickArgs(Params):
    """Keep these columns."""

    columns: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class KeepArgs(Params):
    """Keep the rows `expr` is true for."""

    expr: str


@dataclass(frozen=True, kw_only=True)
class AddArgs(Params):
    """Add a column from each expression."""

    columns: Mapping[str, str]
    where: Sequence[str] = ()


@dataclass(frozen=True, kw_only=True)
class PairArgs(Params):
    """Join two inputs."""

    on: str
    how: Literal["inner", "left"] = "inner"
    expr: str | None = None


@dataclass(frozen=True, kw_only=True)
class StackArgs(Params):
    """Put any number of inputs under one another."""


@dataclass(frozen=True, kw_only=True)
class StoreArgs(Params):
    """Write a table."""

    table: str
    mode: Literal["append", "merge"] = "append"
    keys: tuple[str, ...] = ()
    options: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.mode == "merge" and not self.keys:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "a merge needs `keys`",
                "Name the columns that tell a row apart: keys=['id'].",
            )


def _picked(args: PickArgs, inputs: tuple[Columns, ...]) -> Columns:
    known = inputs[0]
    for column in args.columns:
        if known is not None and column not in known:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"`{column}` is no column here",
                f"The columns are {', '.join(sorted(known))}.",
            )
    return frozenset(args.columns)


def _same(args: Params, inputs: tuple[Columns, ...]) -> Columns:
    return inputs[0]


def _added(args: AddArgs, inputs: tuple[Columns, ...]) -> Columns:
    return None if inputs[0] is None else inputs[0] | args.columns.keys()


@dataclass(frozen=True, kw_only=True)
class QueryArgs(Params):
    """Read a source through a vault profile, with SQL of the owner's."""

    profile: str
    query: str
    binds: Mapping[str, Any] = field(default_factory=dict)


FAKES = (
    Op("fake_query", OpKind.SOURCE, QueryArgs, min_inputs=0, max_inputs=0, sql="query"),
    Op("fake_read", OpKind.SOURCE, ReadArgs, min_inputs=0, max_inputs=0),
    Op("fake_pick", OpKind.SQL, PickArgs, columns=_picked),
    Op("fake_keep", OpKind.SQL, KeepArgs, expressions=("expr",), columns=_same),
    Op("fake_add", OpKind.SQL, AddArgs, expressions=("columns", "where"), columns=_added),
    Op("fake_pair", OpKind.SQL, PairArgs, min_inputs=2, max_inputs=2, expressions=("expr",)),
    Op("fake_stack", OpKind.SQL, StackArgs, max_inputs=None),
    Op("fake_store", OpKind.WRITE, StoreArgs, columns=_same),
)
