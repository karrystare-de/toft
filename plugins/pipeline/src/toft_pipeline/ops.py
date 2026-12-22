"""What a pipeline's steps may do: the ops, and `OPS`, the table that holds them by name.

An op is one kind of step, such as a filter or a write. It says what its steps look like: its
kind, how many inputs one takes, and its args, a `Params` class whose docstring is the op's
help. A module that builds steps adds each with `register`, and a pipeline document may then
name it. Which args are expressions, and which columns come out, are the op's to say too, so
a document's expressions are read before anything runs.

Light: main reads a document with it, with no driver."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params, describe

# What a step's id, an op and an op's arg are called. An id names its step's file and its
# view in SQL; an op's name and its args are Python's in a notebook.
NAME_RULE = "[a-z][a-z0-9_]{0,40}"
NAME = re.compile(NAME_RULE)

# What no args hold, at any depth and in any case: overriding a classification is each run's
# to ask for, and credentials are the vault's.
OVERRIDES = frozenset({"allow_classification"})
CREDENTIALS = frozenset({"password", "dsn", "connection"})
BANNED_ARGS = OVERRIDES | CREDENTIALS

# The columns a step's output has; None when they are known only once it runs.
type Columns = frozenset[str] | None


class OpKind(StrEnum):
    """What a step does, which decides how it runs."""

    SOURCE = "source"  # brings data in, through another operation
    SQL = "sql"  # reshapes its inputs in DuckDB
    PYTHON = "python"  # reshapes its input in Python, a batch at a time
    CHECK = "check"  # tests its input against rules
    WRITE = "write"  # writes its input to a lake table
    SLICE = "slice"  # keeps a part of its input under a name, beside the chain


@dataclass(frozen=True)
class Op:
    """One op. `args` is a `Params` class: a field whose metadata has `expression: True` holds
    toft's expression language (one text, a list of them, or a mapping of a name to each),
    and a rule across fields is its `__post_init__`'s, which raises `HandlerError`. A step
    takes `min_inputs` to `max_inputs` inputs (None: any number). `columns` gives the output's
    columns from the args and each input's columns, without reading a row; an op without it
    has columns known only once it runs."""

    name: str
    kind: OpKind
    args: type[Params]
    min_inputs: int = 1
    max_inputs: int | None = 1
    columns: Callable[[Any, tuple[Columns, ...]], Columns] | None = None


OPS: dict[str, Op] = {}


def register(op: Op) -> Op:
    """Add `op` to `OPS` and give it back. A name taken already is OP_EXISTS, and an op no
    document could name or fill in is INVALID_OP."""
    if not NAME.fullmatch(op.name):
        raise _invalid("an op's name breaks the name rule", f"Name it by {NAME_RULE}.")
    if op.name in OPS:
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "OP_EXISTS",
            f"the op `{op.name}` is already registered",
            "Give each op a name of its own.",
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
    banned = sorted(f.name for f in describe(op.args) if f.name.casefold() in BANNED_ARGS)
    if banned:
        raise _invalid(
            f"the op `{op.name}` declares `{banned[0]}`, which no step's args may hold",
            "Take a profile's name for a credential; a run overrides a classification itself.",
        )
    OPS[op.name] = op
    return op


def _invalid(what: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INTERNAL, "INVALID_OP", what, hint)
