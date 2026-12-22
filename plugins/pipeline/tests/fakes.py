"""Ops made up for the document's tests: one of each shape a real op will have. Registered by
the `fakes` fixture, under names no real op takes."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft_pipeline.ops import Columns, Op, OpKind


@dataclass(frozen=True, kw_only=True)
class ReadArgs(Params):
    """Read a source."""

    table: str
    headers: Mapping[str, Any] = field(default_factory=dict)
    rows: int | None = None


@dataclass(frozen=True, kw_only=True)
class PickArgs(Params):
    """Keep these columns."""

    columns: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class KeepArgs(Params):
    """Keep the rows `expr` is true for."""

    expr: str = field(metadata={"expression": True})


@dataclass(frozen=True, kw_only=True)
class AddArgs(Params):
    """Add a column from each expression."""

    columns: Mapping[str, str] = field(metadata={"expression": True})
    where: Sequence[str] = field(default=(), metadata={"expression": True})


@dataclass(frozen=True, kw_only=True)
class PairArgs(Params):
    """Join two inputs."""

    on: str
    how: Literal["inner", "left"] = "inner"
    expr: str | None = field(default=None, metadata={"expression": True})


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


FAKES = (
    Op("fake_read", OpKind.SOURCE, ReadArgs, min_inputs=0, max_inputs=0),
    Op("fake_pick", OpKind.SQL, PickArgs, columns=_picked),
    Op("fake_keep", OpKind.SQL, KeepArgs, columns=_same),
    Op("fake_add", OpKind.SQL, AddArgs, columns=_added),
    Op("fake_pair", OpKind.SQL, PairArgs, min_inputs=2, max_inputs=2),
    Op("fake_stack", OpKind.SQL, StackArgs, max_inputs=None),
    Op("fake_store", OpKind.WRITE, StoreArgs, columns=_same),
)
