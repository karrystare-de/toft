"""What a pipeline's steps may do: the ops, and `OPS`, the table that holds them by name.

An op is one kind of step, such as a filter or a write. It says what its steps look like: its
kind, how many inputs one takes, and its args, a `Params` class whose docstring is the op's
help. A module that builds steps adds each with `register`, and a pipeline document may then
name it. Which args are expressions, and which columns come out, are the op's to say too, so
a document's expressions are read before anything runs.

It says how its steps run as well: an SQL op writes the SELECT that makes the step's rows
(`select`), one in Python makes them of its input's, a batch at a time (`batches`), a check gives
the rules its input is tested against (`check`), and a source or a write names the operation that
brings rows in or takes them out (`call`). `child_call` adds what every source or write is told, and
`toft_pipeline.runner` does the rest, so an op never sees a file or a path.

A slice, and a constant, keep something under a name beside the chain: `makes` says what, so that
the steps after it are known to need it (`toft_pipeline.names`).

`OPS` is all there is to an op: its method on a pipeline and on a handle
(`toft_pipeline.builder`), and its direct function (`toft_pipeline.direct`), are made from it.

Light: main reads a document with it, with no driver."""

from __future__ import annotations

import keyword
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from toft.contracts import Issue
from toft.core.classification import Classification
from toft.core.config import Config, field_types, union_members
from toft.core.dsl import Compiled, TypeOf, VariableKind
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.params import Params, describe
from toft.core.sql import Look

if TYPE_CHECKING:
    import pyarrow as pa

# What a step's id, an op and an op's arg are called. An id names its step's file and its
# view in SQL; an op's name and its args are Python's in a notebook.
NAME_RULE = "[a-z][a-z0-9_]{0,40}"
NAME = re.compile(NAME_RULE)

# What no arg, and no field of an arg's option block, is called in any case: overriding a
# classification is each run's to ask for, and credentials are the vault's. A mapping its
# owner fills (a column's new name, a header, a bind) may have any key.
OVERRIDES = frozenset({"allow_classification"})
CREDENTIALS = frozenset({"password", "dsn", "connection"})
BANNED_ARGS = OVERRIDES | CREDENTIALS

# What a pipeline, a handle and `toft.pipeline` call their own: an op of one of these names could
# not be a method there (`toft_pipeline.builder`). `id` names a step, so no arg is called so.
OWN_NAMES = frozenset(
    {"description", "document", "dry_run", "id", "load", "name", "of_revision", "pipeline"}
    | {"run", "runtime", "save", "vars"}
)
STEP_ID = "id"

# The columns a step's output has; None when they are known only once it runs.
type Columns = frozenset[str] | None


class OpKind(StrEnum):
    """What a step does, which decides how it runs."""

    SOURCE = "source"  # brings data in, through another operation
    SQL = "sql"  # reshapes its inputs in DuckDB
    PYTHON = "python"  # reshapes its input in Python, a batch at a time
    CHECK = "check"  # tests its input against rules
    WRITE = "write"  # writes its input to a lake table
    SLICE = "slice"  # keeps a part of its input, or a constant, under a name, beside the chain


# The operation that reads a lake table
LAKE_READ = "dataset.fetch_all"


@dataclass(frozen=True)
class Made:
    """What a step keeps under a name: a variable of this `kind`, or None for a temporary table.
    A `constant`'s `value` is in the step's args; any other's is known once the step has run."""

    name: str
    kind: VariableKind | None
    constant: bool = False
    value: Any = field(default=None, repr=False)

    @property
    def is_table(self) -> bool:
        """Whether it is a temporary table, and no variable."""
        return self.kind is None

    @property
    def called(self) -> str:
        """Its name as a step reads it: `:ids`, or `big` for a table."""
        return self.name if self.is_table else f":{self.name}"

    @property
    def shown(self) -> str:
        """`called`, in a message."""
        return f"`{self.called}`"


@dataclass(frozen=True)
class Input:
    """An input of an SQL step, as the step's SELECT reads it: the view that holds its rows,
    quoted already, and each of its columns with its DuckDB type, in order. `type_of` asks DuckDB
    for the type of a part of an expression over them. `look` gives the rows of a SELECT of
    toft's own over the view, a few that Python holds: an op whose columns, or what it says of the
    rows, come from their values looks at them first."""

    view: str
    columns: Mapping[str, str]
    type_of: TypeOf | None = field(default=None, repr=False, compare=False)
    look: Look | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class Call:
    """What a source or a write step runs, as a child of the run: an operation and the params
    the step's args give it, which `child_call` adds the run's own to."""

    operation: str
    params: Mapping[str, Any]


@dataclass(frozen=True)
class Check:
    """What a check step tests its input against: rules, as `toft.core.rules.load_rules` gives
    them, and how many of the rows that break each it shows."""

    rules: Sequence[Mapping[str, Any]]
    sample: int = 0


@dataclass(frozen=True)
class StepFile:
    """A step's rows, as an operation of another step is told of them: their file's name in the
    run's temp scope, their level, and what that level came in with."""

    name: str
    level: Classification
    level_from: str


# Asks another module a question: as main plans a run, which then gets the answer it heard, or as
# it saves a pipeline
type Ask = Callable[..., Mapping[str, Any]]


@dataclass(frozen=True)
class SavedStep:
    """Where a step that is run was saved: its pipeline's name, and its own id."""

    pipeline: str
    step: str


# What only main knows of a source's call, from its args, its binds' values in this run, and where
# the step was saved (None: its document never was): params in place of those its args give
type Resolve = Callable[[Any, Mapping[str, Any], SavedStep | None, Ask], Mapping[str, Any]]
# What a saved pipeline keeps of what a step names and others may change, from the step's args and
# those the same step had in the revision before: args in place of its own, and what to say of it
type Pin = Callable[[Any, Mapping[str, Any], Ask], tuple[Mapping[str, Any], Issue | None]]


@dataclass(frozen=True)
class Unread:
    """The rows whose text a step could not read as what it takes, so it made null of it and went
    on. `rule` says what the text would have to be, as a rule's type does (`valid_json`), and
    `rows` how many are not. `why` follows their count in the warning, `3 rows ...`. No part of a
    text is in it.

    `in_part`: the text was read, and holds nothing of what is looked for, or more than is taken."""

    rule: str
    rows: int
    why: str
    hint: str
    in_part: bool = False


@dataclass(frozen=True)
class Reading:
    """The SELECT of a step that reads text, and what it says of its rows, all it looked for: one
    that no row broke has 0 `rows`."""

    query: Compiled
    unread: tuple[Unread, ...]


# An SQL step's SELECT, from its args, its inputs and each variable's kind. A variable's value
# is in none of it: the runner binds what `Compiled` names.
type Select = Callable[[Any, tuple[Input, ...], Mapping[str, VariableKind]], Compiled | Reading]


@dataclass(frozen=True)
class Reshaped:
    """What a step in Python makes of its input: the columns that come out, their rows as somebody
    takes them, a few MiB at a time, and once all are taken what it says of the text it read, as
    `Reading` does."""

    schema: pa.Schema
    rows: Iterator[pa.RecordBatch]
    unread: Callable[[], tuple[Unread, ...]]


# How a step in Python makes its rows, from its args, its input's columns and the rows of it, which
# come a few MiB at a time. Its `Input` has no view to ask: there is no DuckDB
type Batches = Callable[[Any, Input, pa.RecordBatchReader], Reshaped]


@dataclass(frozen=True)
class Op:
    """One op. `args` is a `Params` class; a rule across its fields is its `__post_init__`'s,
    which raises `HandlerError`. A step takes `min_inputs` to `max_inputs` inputs (None: any
    number). `columns` gives the output's columns from the args and each input's columns,
    without reading a row; an op without it has columns known only once it runs.
    `expressions` names the args that hold toft's expression language: one text, a list of
    them, or a mapping of a name to each. `calls` names those that hold calls over many rows
    in the same way (`toft_pipeline.over_rows`), each with an expression in it. `sql` names the
    arg that holds SQL text, which a saved pipeline is shown with by its sha256. `select` is
    how an SQL op's step runs, `batches` how one in Python does, `check` how a check's does, and
    `call` how a source's or a write's does; a pipeline with an op that has none can be saved, and
    not run (STEP_NOT_RUNNABLE).

    Of a slice: `makes` says what it keeps under a name, and `select` the rows it cuts, when that
    is no constant. `lake` names the arg that holds a lake table a step may read in place of an
    input; in Python a handle may stand there too.

    Of an op with a `call`: `in_runtime` says that the operation it calls runs in a runtime, so the
    run of a pipeline with a step like it is one job there; `runtime_arg` names an arg without which
    a step calls one that needs none (`needs_runtime`). `binds` names the arg that
    holds a value for each bind of what it asks, which its operation takes under that name too: a
    run may give another. `resolve` gives the params that only main knows, and `pin` what a saved
    pipeline keeps so that a rerun reads the same.

    `dated` names the arg that is the path of a file to read, in which `{date}` is the day of the
    run (`toft_pipeline.dates`)."""

    name: str
    kind: OpKind
    args: type[Params]
    min_inputs: int = 1
    max_inputs: int | None = 1
    columns: Callable[[Any, tuple[Columns, ...]], Columns] | None = None
    expressions: tuple[str, ...] = ()
    calls: tuple[str, ...] = ()
    sql: str | None = None
    select: Select | None = None
    batches: Batches | None = None
    check: Callable[[Any], Check] | None = None
    call: Callable[[Any], Call] | None = None
    makes: Callable[[Any], Made] | None = None
    lake: str | None = None
    in_runtime: bool = False
    runtime_arg: str | None = None
    binds: str | None = None
    resolve: Resolve | None = None
    pin: Pin | None = None
    dated: str | None = None

    @property
    def can_run(self) -> bool:
        """Whether it says how a step of its kind runs."""
        return any(
            self.kind in kinds and getattr(self, name) is not None
            for name, kinds in _RUN_BY.items()
        )

    @property
    def on_rows(self) -> bool:
        """Whether it works on rows a caller may hold, and through no other operation."""
        return self.call is None and self.max_inputs != 0

    def needs_runtime(self, args: Mapping[str, Any]) -> bool:
        """Whether a step with these args makes its pipeline's run a job."""
        without = self.runtime_arg is not None and args.get(self.runtime_arg) is None
        return self.in_runtime and not without

    def lake_table(self, args: Mapping[str, Any]) -> Any:
        """The lake table that a step with these args reads in place of an input, or None."""
        return None if self.lake is None else args.get(self.lake)


def file_name(step: str) -> str:
    """The name of the file that holds the rows of the step with id `step`."""
    return f"{step}.parquet"


def lake_file_name(step: str) -> str:
    """The name of the file with the lake table's rows that the slice with id `step` cuts."""
    return f"_{step}.lake.parquet"


def child_call(
    step: str,
    op: Op,
    args: Any,
    *,
    rows: StepFile | None = None,
    cap: int | None = None,
    allow: Classification | None = None,
    known: Mapping[str, Any] = MappingProxyType({}),
) -> Call:
    """The whole call of the source or the write step with id `step`, or of a slice's lake read:
    what a plan names and the run dispatches, so both give the same params, each one of them. `cap`
    is a dry run's, None in a real one.

    `known` is what main worked out of the call, in place of what the args say.

    A source gets the file its rows go to and how many it may give: the lower of `cap` and a
    `max_rows` its op gives itself. A write gets its input's `rows`, whether it is a dry run,
    and the level the run may write into a lake that holds less strict rows (`allow`), when it
    says one."""
    if op.lake is not None:
        table = {"table": getattr(args, op.lake), **known}
        return Call(LAKE_READ, {**table, "to_parquet": lake_file_name(step), "max_rows": cap})
    assert op.call is not None
    call = op.call(args)
    if op.kind is OpKind.SOURCE:
        own = call.params.get("max_rows")
        most = min((n for n in (own, cap) if n is not None), default=None)
        given = {"to_parquet": file_name(step), "max_rows": most}
    else:
        assert rows is not None
        given = {
            "parquet": rows.name,
            "classification": rows.level,
            "level_from": rows.level_from,
            "dry_run": cap is not None,
        }
        if allow is not None:
            given["allow_classification"] = allow
    return Call(call.operation, {**call.params, **known, **given})


_RUN_BY = {
    "select": (OpKind.SQL, OpKind.SLICE),
    "batches": (OpKind.PYTHON,),
    "check": (OpKind.CHECK,),
    "call": (OpKind.SOURCE, OpKind.WRITE),
    "makes": (OpKind.SLICE,),
}

OPS: dict[str, Op] = {}


def register(op: Op) -> Op:
    """Add `op` to `OPS` and give it back. A name taken already is OP_EXISTS, and an op no
    document could name or fill in is INVALID_OP."""
    if not NAME.fullmatch(op.name):
        raise _invalid("an op's name breaks the name rule", f"Name it by {NAME_RULE}.")
    if op.name in OWN_NAMES or keyword.iskeyword(op.name):
        raise _invalid(
            f"the op `{op.name}` has a name that a pipeline or Python keeps for itself",
            f"It is a method of a pipeline: call it none of {', '.join(sorted(OWN_NAMES))}, and "
            "no Python keyword.",
        )
    if op.name in OPS:
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "OP_EXISTS",
            f"the op `{op.name}` is already registered",
            "Give each op a name of its own.",
        )
    if not isinstance(op.kind, OpKind):
        raise _invalid(
            f"the kind of the op `{op.name}` is no OpKind",
            f"Give it one of {', '.join(f'OpKind.{kind.name}' for kind in OpKind)}.",
        )
    if op.min_inputs < 0 or (op.max_inputs is not None and op.max_inputs < op.min_inputs):
        raise _invalid(
            f"the op `{op.name}` takes no number of inputs there can be",
            "Give min_inputs 0 or more, and max_inputs at least that (None: any number).",
        )
    if not (isinstance(op.args, type) and issubclass(op.args, Params)):
        raise _invalid(
            f"the args of the op `{op.name}` are no Params class",
            "Subclass toft.core.params.Params, with one field per arg.",
        )
    _refuse_other_way_to_run(op)
    fields = [f.name for f in describe(op.args)]
    held = [(what, name) for what in ("expressions", "calls") for name in getattr(op, what)]
    one = ("sql", "binds", "lake", "runtime_arg")
    held += [(what, name) for what in one if (name := getattr(op, what)) is not None]
    for what, name in held:
        if name not in fields:
            raise _invalid(
                f"the op `{op.name}` has no arg `{name}`, which its `{what}` names",
                did_you_mean(name, fields) or f"Name args of the op in `{what}`.",
            )
    if STEP_ID in fields:
        raise _invalid(
            f"the op `{op.name}` declares the arg `{STEP_ID}`, which names the step itself",
            "Give the arg another name.",
        )
    banned = [name for name in _declared(op.args) if name.casefold() in BANNED_ARGS]
    if banned:
        raise _invalid(
            f"the op `{op.name}` declares `{banned[0]}`, which no step's args may hold",
            "Take a profile's name for a credential; a run overrides a classification itself.",
        )
    OPS[op.name] = op
    return op


def _refuse_other_way_to_run(op: Op) -> None:
    """INVALID_OP for an op that says how another kind of op runs."""
    for name, kinds in _RUN_BY.items():
        if getattr(op, name) is not None and op.kind not in kinds:
            raise _invalid(
                f"the op `{op.name}` is a {op.kind}, which has no `{name}`",
                "An SQL op has `select`, one in Python `batches`, a check `check`, a source or a "
                "write `call`, and a slice `makes` and `select`.",
            )
    if op.kind is OpKind.SLICE and op.makes is None:
        raise _invalid(
            f"the op `{op.name}` is a {op.kind}, and does not say what it keeps under which name",
            "Give it `makes`: its rows are not in the chain, so nothing could read them.",
        )
    if op.lake is not None and op.kind is not OpKind.SLICE:
        raise _invalid(
            f"the op `{op.name}` is a {op.kind}, which has no `lake`",
            "A step that reads a lake table and keeps no name is a source: give it `call`.",
        )
    for name in ("in_runtime", "binds", "resolve", "pin"):
        if getattr(op, name) and op.call is None:
            raise _invalid(
                f"the op `{op.name}` has `{name}`, and calls no operation",
                f"Give it `call`, or leave `{name}` out.",
            )


def names_given(cls: type[Params | Config], given: Mapping[str, Any]) -> Iterator[str]:
    """The names `given`, a step's args for `cls`, gives as args: each arg's, and in an option
    block (`CsvOptions | dict`) each field's. The keys of any other mapping are its owner's."""
    kinds = field_types(cls)
    for name, value in given.items():
        yield name
        block = _option_block(kinds.get(name))
        if block is not None and isinstance(value, Mapping):
            yield from names_given(block, value)


def _declared(cls: type[Params | Config]) -> Iterator[str]:
    for name, kind in field_types(cls).items():
        yield name
        block = _option_block(kind)
        if block is not None:
            yield from _declared(block)


def _option_block(annotation: Any) -> type[Config] | None:
    """The Config a field's option block is one of, or None when it holds none."""
    kinds = (a for a in union_members(annotation) if isinstance(a, type))
    return next((a for a in kinds if issubclass(a, Config)), None)


def _invalid(what: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INTERNAL, "INVALID_OP", what, hint)
