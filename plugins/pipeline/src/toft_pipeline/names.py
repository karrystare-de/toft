"""What the args of a document's steps name: the expressions and the SQL in them, the variables and
temporary tables those read, and what a step itself keeps under a name.

A step says what it makes through its op (`Op.makes`), and what it reads is in its args: `:ids` in
an expression or in SQL, and a table's name in SQL. So a document knows which step needs which
(`PipelineDocument.order`), without a word of it in the step's `inputs`.

What is wrong with an arg is `toft_pipeline.validation`'s to say: such a step reads and makes
nothing here.

Light: no driver."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from typing import TYPE_CHECKING, Any

from toft.contracts import json_value
from toft.core.dsl import VariableKind, parse
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.params import parse as parse_params
from toft_pipeline._common import entries, expression_at, place_of
from toft_pipeline.ops import OPS, Made, Op, OpKind
from toft_pipeline.over_rows import rows_call
from toft_pipeline.sql_names import variables, words

if TYPE_CHECKING:
    from toft_pipeline.document import Step


@dataclass(frozen=True)
class Names:
    """What the steps of a document may name: each variable's kind (`kinds`), the value of each that
    has one before the run (`constants`: those of `vars`, and of the `var` steps), and the
    temporary `tables`, each with the id of the step that makes it."""

    kinds: Mapping[str, VariableKind] = field(default_factory=dict)
    constants: Mapping[str, Any] = field(default_factory=dict, repr=False)
    tables: Mapping[str, str] = field(default_factory=dict)

    @cached_property
    def by_word(self) -> dict[str, str]:
        """Each temporary table by its name in upper case, as SQL names one (`Step.tables`)."""
        return {name.upper(): name for name in self.tables}


# -- in an op's args --------------------------------------------------------------------------


def read_args(op: Op, args: Mapping[str, Any]) -> Params:
    """A step's args, or a direct function's, as the op declares them."""
    return parse_params(op.args, json_value(args))


def expressions(op: Op, args: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    """Each expression over a row in an op's `args`, after where it is: `` `columns`, `total` ``.
    Of a call over many rows it is what the call takes."""
    for name in op.expressions:
        yield from _texts(name, args.get(name))
    for name in op.calls:
        for place, text in _texts(name, args.get(name)):
            of = rows_call(text, place).of
            if of is not None:
                yield place, of


def _texts(name: str, value: Any) -> Iterator[tuple[str, str]]:
    """Each text of the arg `name`: one, a list of them, or a mapping of a name to each."""
    if isinstance(value, str):
        yield f"`{name}`", value
    elif value is not None:
        for n, (key, text) in enumerate(entries(value), 1):
            yield place_of(name, n, key), text


def own_sql(op: Op, args: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    """The SQL a person wrote for a step to run in DuckDB, after where it is. A source's is another
    system's, and names nothing of the pipeline."""
    if op.kind is OpKind.SQL and op.sql is not None and isinstance(args.get(op.sql), str):
        yield f"`{op.sql}`", args[op.sql]


def variables_named(
    op: Op, args: Mapping[str, Any], *, lookups: bool = True
) -> Iterator[tuple[str, str]]:
    """Each variable that an op's `args` name (`:since`), in an expression or in SQL of a person's
    own, after where it is. An expression that can't be read is refused, and without `lookups` so
    is one that names a lookup."""
    for place, text in expressions(op, args):
        with expression_at(place):
            named = parse(text, lookups=lookups).variables
        yield from ((place, name) for name in named)
    for place, text in own_sql(op, args):
        yield from ((place, name) for name in variables(text))


# -- of a step --------------------------------------------------------------------------------


def made_by(step: Step) -> Made | None:
    """What a step keeps under a name; None when it keeps nothing, or its args are wrong."""
    op = OPS.get(step.op)
    if op is None or op.makes is None:
        return None
    try:
        return op.makes(step.read)
    except HandlerError:
        return None


def variables_read(step: Step) -> tuple[str, ...]:
    """The variables a step's args name, each once; none when they are wrong."""
    op = OPS.get(step.op)
    if op is None or not (op.expressions or op.calls or op.sql):
        return ()
    try:
        _ = step.read  # so each text of theirs is one
        return tuple(dict.fromkeys(name for _, name in variables_named(op, step.args)))
    except HandlerError:
        return ()


def words_of(step: Step) -> tuple[str, ...]:
    """Each word of a step's own SQL once, in upper case and in the order they stand there: a
    temporary table may be called so."""
    op = OPS.get(step.op)
    held = () if op is None else (words(text) for _, text in own_sql(op, step.args))
    return tuple(dict.fromkeys(word for found in held for word in found))
