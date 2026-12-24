"""Whether a pipeline document may be saved or run, told before a row is read.

`validate(document)` reads the document's texts and variables, then each step in the order it
would run: its op, its number of inputs, its args and its expressions, against its input's
columns where they are known before the run. The first thing wrong is INVALID_PIPELINE, naming
the step and the arg but never a value; a name that breaks the name rule may be a value typed
in the wrong place, so its place is said instead.

No credential may be saved in one. What is refused is what is a credential beyond doubt: a
text of its shape (`toft.core.redact.holds_unmistakable_credential`), a text in a variable
whose name says password, secret, token or the like, and one under a secret header or such a
name in a source step's mapping. A password typed alone, as any plain value, can't be told
from data. No arg may loosen a guard or name a login either (`toft_pipeline.ops.BANNED_ARGS`);
a column, a header, a bind or a variable may have any name."""

from __future__ import annotations

import ast
import dataclasses
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from toft.contracts import json_value
from toft.core.config import field_types
from toft.core.dsl import VARIABLE_NAME, VariableKind, parse, to_sql
from toft.core.errors import HandlerError, did_you_mean
from toft.core.names import SEGMENT_HINT, is_segment
from toft.core.params import Params, is_option_block
from toft.core.params import parse as parse_params
from toft.core.redact import holds_unmistakable_credential
from toft.core.sql_text import bind_label
from toft_pipeline._common import (
    MAX_DOCUMENT_BYTES,
    entries,
    expression_at,
    inside,
    is_name,
    place_of,
    refused,
    too_big,
    views,
)
from toft_pipeline.ops import BANNED_ARGS, OPS, OVERRIDES, Columns, Op, OpKind, names_given
from toft_pipeline.sql_names import variables
from toft_pipeline.values import OF_ONE_TYPE, list_column

if TYPE_CHECKING:
    from toft_pipeline.document import PipelineDocument, Step

MAX_VARIABLE_CHARS = 64
# A name that says its text is a credential. `account_key`, `secretary` and `token_type` say
# something else, as a column or a variable may.
_SECRET_WORD = re.compile(
    r"(?:passw(?:or)?d|pwd|secret(?:[_-]?(?:access[_-]?)?key)?|token|api[_-]?key)\d*\Z",
    re.IGNORECASE,
)
_SECRET_HEADERS = frozenset({"authorization", "proxy-authorization", "cookie", "x-api-key"})
_HOLDS = "holds a credential (a login, a token, a private key or a connection string)"
_VAULT = (
    "Keep the credential in the vault (toft vault add NAME --platform PLATFORM --secret -, "
    "typed hidden) and name its profile here."
)


def read_args(op: Op, args: Mapping[str, Any]) -> Params:
    """A step's args, or a direct function's, as the op declares them."""
    return parse_params(op.args, json_value(args))


def validate_step(
    step: Step, kinds: Mapping[str, VariableKind], inputs: Sequence[Columns]
) -> Columns:
    """Refuse a step that may not be in a document whose variables are of these `kinds`; the
    columns of its output. `inputs` are those of its inputs."""
    return _StepValidator(step, kinds).columns(list(inputs))


def takes(op: Op) -> str:
    """How many inputs a step of `op` takes, in words: `1 input`, `2 or more inputs`."""
    least, most = op.min_inputs, op.max_inputs
    if most is None:
        return f"{least} or more inputs"
    if most == 0:
        return "no input"
    if least == most:
        return "1 input" if most == 1 else f"{most} inputs"
    return f"{least} to {most} inputs"


def expressions(op: Op, args: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    """Each expression in an op's `args`, after where it is: `` `columns`, `total` ``."""
    for name in op.expressions:
        value = args.get(name)
        if isinstance(value, str):
            yield f"`{name}`", value
        elif value is not None:
            for n, (key, text) in enumerate(entries(value), 1):
                yield place_of(name, n, key), text


def own_sql(op: Op, args: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    """The SQL a person wrote for a step to run in DuckDB, after where it is. A source's is
    another system's, and names nothing of the pipeline."""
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


def source_binds(steps: Iterable[Step]) -> dict[str, list[Any]]:
    """The binds of what the steps ask of other systems, by name, each with the values the steps
    give it. A run may give one a value by its name, for every step that has it."""
    found: dict[str, list[Any]] = {}
    for step in steps:
        op = OPS.get(step.op)
        binds = step.args.get(op.binds) if op is not None and op.binds is not None else None
        for name, value in (binds if isinstance(binds, Mapping) else {}).items():
            found.setdefault(name, []).append(value)
    return found


def validate(document: PipelineDocument) -> None:
    """Refuse a document that may not be saved or run (see the module). Reads no row and asks
    no other module. Each step is looked at once, in time that grows with the document."""
    if len(document.to_json().encode("utf-8")) > MAX_DOCUMENT_BYTES:
        raise too_big()
    for name in ("name", "description", "runtime"):
        if holds_unmistakable_credential(getattr(document, name) or ""):
            raise _credential(f"`{name}`")
    if document.runtime is not None and not is_segment(document.runtime):
        raise refused("`runtime` is no runtime's name", SEGMENT_HINT)
    kinds = variable_kinds(document.vars)
    if not document.steps:
        raise refused("the pipeline has no steps", "Give it at least one step.")
    validate_steps(document, kinds)


def validate_steps(
    document: PipelineDocument, kinds: Mapping[str, VariableKind]
) -> dict[str, Columns]:
    """`validate_step` for each step, in the order they run: the columns of each one's output,
    by its id."""
    columns: dict[str, Columns] = {}
    for step in document.order():
        columns[step.id] = validate_step(step, kinds, [columns[i] for i in step.inputs])
    return columns


def _credential(what: str, why: str = _HOLDS, more: str = "", who: str = "") -> HandlerError:
    """The refusal of `what`, which holds a credential or, by its name, would (`why`)."""
    return refused(f"{what} {why}, and a saved pipeline never holds one", _VAULT + more, who)


def _holds_text(value: object) -> bool:
    """Whether a value is a text, or a list with one in it, that is not empty."""
    held = value if isinstance(value, tuple) else (value,)
    return any(isinstance(item, str) and item for item in held)


def variable_kinds(vars: Mapping[str, object]) -> dict[str, VariableKind]:
    """Each variable's kind, from its value; a variable no expression could name, or whose
    value is neither one value nor a list of them, is refused, and so is a credential."""
    kinds: dict[str, VariableKind] = {}
    lower: dict[str, str] = {}
    for n, (name, value) in enumerate(vars.items(), 1):
        if (
            not VARIABLE_NAME.fullmatch(name)
            or len(name) > MAX_VARIABLE_CHARS
            or holds_unmistakable_credential(name)
        ):
            raise refused(
                f"`vars`: the name of variable {n} breaks the rule",
                "A variable's name is letters a-z in either case, digits and _, starts with a "
                f"letter and has at most {MAX_VARIABLE_CHARS} characters.",
            )
        other = lower.setdefault(name.lower(), name)
        if other != name:
            raise refused(
                f"the variables `{other}` and `{name}` differ only in case",
                "Rename one: DuckDB reads $a and $A as one parameter.",
            )
        held = value if isinstance(value, tuple) else (value,)
        if any(isinstance(item, Mapping | tuple) for item in held):
            raise refused(
                f"the variable `{name}` is neither one value nor a list of values",
                "Give it text, a number, true, false or null, or a list of those.",
            )
        if any(isinstance(item, str) and holds_unmistakable_credential(item) for item in held):
            raise _credential(f"the variable `{name}`")
        if _SECRET_WORD.search(name) and _holds_text(value):
            raise _credential(
                f"the variable `{name}`",
                "is named after a credential and holds a text",
                " A variable given only when the pipeline runs is null here; one that is no "
                "secret needs another name.",
            )
        if isinstance(value, tuple) and list_column(value) is None:
            raise refused(
                f"the variable `{name}` holds values that are not of one type", OF_ONE_TYPE
            )
        kinds[name] = VariableKind.LIST if isinstance(value, tuple) else VariableKind.SCALAR
    return kinds


class _StepValidator:
    """One step, its op, and the variables its expressions may name."""

    def __init__(self, step: Step, kinds: Mapping[str, VariableKind]) -> None:
        self.step, self.kinds = step, kinds
        self.who = f"step `{step.id}`"
        self.op = self._find_op()
        self.who += f" ({self.op.name})"

    def columns(self, inputs: list[Columns]) -> Columns:
        """The columns of the step's output, from its inputs' columns, once nothing in the
        step is refused."""
        self._refuse_input_count(len(inputs))
        self._refuse_hidden_input()
        self._refuse_banned()
        args = self._read_args()
        self._refuse_credentials()
        self._refuse_two_of_one_name()
        # with one input, its columns are the ones an expression names; with more, the op's
        # to say
        self._refuse_expressions(inputs[0] if len(inputs) == 1 else None)
        if self.op.columns is None:
            return None
        try:
            return self.op.columns(args, tuple(inputs))
        except HandlerError as exc:
            raise self._refused(exc.message, exc.hint) from None

    def _refused(self, what: str, hint: str | None) -> HandlerError:
        return refused(what, hint or "Give it what its op takes.", self.who)

    def _find_op(self) -> Op:
        name = self.step.op
        if name in OPS:
            return OPS[name]
        ops = f"The ops are {', '.join(sorted(OPS))}."
        if not is_name(name):
            raise self._refused("its op is none toft has", ops)
        near = did_you_mean(name, OPS)
        raise self._refused(f"`{name}` is no op", f"{near} {ops}" if near else ops)

    def _refuse_input_count(self, count: int) -> None:
        least, most = self.op.min_inputs, self.op.max_inputs
        if count >= least and (most is None or count <= most):
            return
        raise self._refused(
            f"it takes {takes(self.op)}, and has {count:,}",
            "`inputs` lists the ids of the steps whose rows it takes.",
        )

    def _refuse_hidden_input(self) -> None:
        """Refuse an input whose id is what a person's SQL calls another one by its place: the
        same SQL would read other rows here than in a direct function."""
        by_place = [] if self.op.sql is None else views(len(self.step.inputs))
        for n, step in enumerate(self.step.inputs):
            if step in by_place and by_place.index(step) != n:
                raise self._refused(
                    f"its input {n + 1} is the step `{step}`, and that is what its SQL calls "
                    f"input {by_place.index(step) + 1}",
                    f"Give the step `{step}` another id.",
                )

    def _read_args(self) -> Params:
        """The step's args as its op declares them; what is wrong with them all at once."""
        args = self.op.args
        for n, name in enumerate(self.step.args, 1):
            if not is_name(name):
                known = ", ".join(f"`{f.name}`" for f in dataclasses.fields(args)) or "no args"
                raise self._refused(f"arg {n} is none `{self.op.name}` takes", f"It takes {known}.")
        try:
            return read_args(self.op, self.step.args)
        except HandlerError as exc:
            raise self._refused(exc.message.removeprefix(f"{args.__name__}: "), exc.hint) from None

    def _refuse_banned(self) -> None:
        for name in names_given(self.op.args, self.step.args):
            banned = name.casefold()
            if banned in BANNED_ARGS:
                fix = _VAULT
                if banned in OVERRIDES:
                    fix = (
                        f"Give {banned} each time the pipeline runs: a saved one never loosens "
                        "a guard."
                    )
                raise self._refused(f"its args may not hold `{banned}`", fix)

    def _refuse_credentials(self) -> None:
        """Refuse a credential typed as a value or a key, an expression's text included."""
        kinds = field_types(self.op.args)
        for name, value in self.step.args.items():
            # a source's mapping goes to another system (headers, binds). In an option block,
            # and in any other step, its keys are columns: one may be called `token`
            sent = self.op.kind is OpKind.SOURCE and not is_option_block(kinds[name])
            for key, item in inside([value]):
                texts = (text for text in (key, item) if isinstance(text, str))
                if any(map(holds_unmistakable_credential, texts)):
                    raise _credential(f"`{name}`", who=self.who)
                if sent and key is not None and _sends_credential(key, item):
                    why = "has a value under a credential's name"
                    raise _credential(f"`{name}`", why, who=self.who)

    def _refuse_two_of_one_name(self) -> None:
        """Refuse a bind called as a variable is: a run gives both a value by its name, and no
        variable reaches what a source is asked."""
        variables = {name.lower(): name for name in self.kinds}
        for n, name in enumerate(source_binds([self.step]), 1):
            other = variables.get(name.lower())
            if other is not None:
                raise self._refused(
                    f"{bind_label(name, n)} has the name of the variable `{other}`",
                    "Give one of them another name. A variable is for toft's own expressions and "
                    "reaches no source; a run gives a bind its value by the bind's own name.",
                )

    def _refuse_expressions(self, columns: Columns) -> None:
        for place, text in expressions(self.op, self.step.args):
            try:
                self._refuse_expression(text, columns)
            except HandlerError as exc:
                raise self._refused(f"{place}: {exc.message}", exc.hint) from None
        for place, text in own_sql(self.op, self.step.args):
            try:
                self._refuse_unknown(variables(text))
            except HandlerError as exc:
                raise self._refused(f"{place}: {exc.message}", exc.hint) from None

    def _refuse_unknown(self, names: Iterable[str]) -> None:
        for name in names:
            if name not in self.kinds:
                near = did_you_mean(name, self.kinds)
                add = f"Add `{name}` to `vars`: null when it is given as the pipeline runs."
                raise refused(f"`{name}` is no variable here", f"{near} {add}".lstrip())

    def _refuse_expression(self, text: str, columns: Columns) -> None:
        """Refuse `text` unless DuckDB SQL can be made from it. With `columns` not known yet,
        any name is taken for a column, and the rest is read all the same. A lookup it names
        need not be there yet: each run reads it."""
        expression = parse(text, lookups=True)
        self._refuse_unknown(expression.variables)
        if columns is None:
            names = (n.id for n in ast.walk(expression.tree) if isinstance(n, ast.Name))
            columns = frozenset(names)
        # only the kinds it uses, as each call reads all it is given
        to_sql(expression, columns, variables={n: self.kinds[n] for n in expression.variables})


def _sends_credential(key: str, value: object) -> bool:
    """Whether a source's mapping gives a credential under `key`: a secret header with a
    value, or a text under a name that says it is one."""
    if key.lower() in _SECRET_HEADERS:
        return value is not None and value != ""
    return _SECRET_WORD.search(key) is not None and _holds_text(value)
