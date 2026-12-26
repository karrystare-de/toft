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
from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from toft.core.config import field_types
from toft.core.dsl import VARIABLE_NAME, VariableKind, parse, to_sql
from toft.core.errors import HandlerError, did_you_mean
from toft.core.names import SEGMENT_HINT, is_segment
from toft.core.params import Params, is_option_block
from toft.core.redact import holds_unmistakable_credential
from toft.core.sql_text import bind_label, certain_binds
from toft_pipeline._common import (
    MAX_DOCUMENT_BYTES,
    VARIABLE_RULE,
    bad_args,
    inside,
    is_name,
    is_variable_name,
    refused,
    too_big,
    views,
)
from toft_pipeline.dates import path_letters, refuse_name_of_written, refuse_slip
from toft_pipeline.names import Names, expressions, own_sql
from toft_pipeline.ops import BANNED_ARGS, OPS, OVERRIDES, Columns, Op, OpKind, names_given
from toft_pipeline.sql_names import loose_lists, variables
from toft_pipeline.values import OF_ONE_TYPE, list_column

if TYPE_CHECKING:
    from toft_pipeline.document import PipelineDocument, Step

# How an arg that is no SQL would name a variable: `:since` as a whole part of it, as in
# `/orders/:since`, or `{{since}}`, which an API's request has its binds as
_AS_VARIABLE = re.compile(
    rf"(?:^|(?<=[/.@])):({VARIABLE_NAME.pattern})(?=$|[/.@])"
    rf"|\{{\{{\s*({VARIABLE_NAME.pattern})\s*\}}\}}"
)
_OWN_BIND = (
    "Give what the source is asked a bind of its own, binds={'day': None}, and its value as the "
    "pipeline runs: p.run(day=...)."
)
_AS_IT_IS = "Write the name itself, as toft takes it as it is."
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


def validate_step(step: Step, names: Names, inputs: Sequence[Columns]) -> Columns:
    """Refuse a step that may not be in a document with these `names`; the columns of its output.
    `inputs` are those of its inputs."""
    return _StepValidator(step, names).columns(list(inputs))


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


def has_both(op: Op) -> HandlerError:
    """The refusal of rows and a lake table, given to a step of `op` that reads one of them."""
    return bad_args(
        f"it has rows to take and a lake table in `{op.lake}`, and takes one of them",
        f"Leave `{op.lake}` out, or the rows.",
    )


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
    _ = document.kinds  # each of `vars` may be a variable
    if not document.steps:
        raise refused("the pipeline has no steps", "Give it at least one step.")
    validate_steps(document)


def validate_steps(document: PipelineDocument) -> dict[str, Columns]:
    """`validate_step` for each step, in the order they run: the columns of each one's output, by
    its id, and of a temporary table by its name."""
    document.places()  # each id is one, so what is wrong may name its step
    for step in document.steps:
        op = OPS.get(step.op)
        if step.made is None and op is not None and op.makes is not None:
            # its args are wrong: that is told first, and not that what it makes is not there
            validate_step(step, Names(), [None] * len(step.inputs))
    columns: dict[str, Columns] = {}
    for step in document.order():
        made = validate_step(step, document.names, [columns[i] for i in step.inputs])
        columns[step.output] = made
    return columns


def validate_added(document: PipelineDocument, columns: Mapping[str, Columns]) -> Columns:
    """`validate_step` for the last step of a document whose others were validated, and for each
    of those that says the name it makes: it was another table, or a text, until now. The
    columns of the last one's output, from those of the others (`columns`)."""
    *others, added = document.steps
    concerned = [step for step in others if added.made is not None and step.says(added.made.name)]
    for step in concerned:
        validate_step(step, document.names, [columns.get(i) for i in step.inputs])
    return validate_step(added, document.names, [columns.get(i) for i in added.inputs])


def kinds_made(step: Step) -> dict[str, VariableKind]:
    """The kind of the variable a step makes, by its name (`Step.kinds`)."""
    made = step.made
    if made is None or made.kind is None:
        return {}
    if made.constant:
        return variable_kinds({made.name: made.value}, f"step `{step.id}` ({step.op})")
    return {made.name: made.kind}


def names_of(document: PipelineDocument) -> Names:
    """The names of a document; INVALID_PIPELINE for one that two things have, and for a table's
    that is a step's id too."""
    kinds = dict(document.kinds)
    constants = dict(document.vars)
    tables: dict[str, str] = {}
    # a variable and a table share one set of names, in one case, as DuckDB takes `$a` and `$A` for
    # one parameter, and `a` and `A` for one view
    makers = {name.lower(): (name, "`vars`") for name in kinds}
    ids = {step.id for step in document.steps}
    for step in document.steps:
        made = step.made
        if made is None:
            continue
        who, itself = f"step `{step.id}` ({step.op})", f"step `{step.id}`"
        name, maker = makers.setdefault(made.name.lower(), (made.name, itself))
        if maker != itself:
            does = f"and so does {maker}" if name == made.name else f"and {maker} makes `{name}`"
            raise refused(
                f"it makes `{made.name}`, {does}",
                "Give one of them another name, one that differs by more than its case.",
                who,
            )
        if made.is_table:
            if made.name.lower() in ids:
                raise refused(
                    f"its table `{made.name}` is called as step `{made.name.lower()}` is",
                    "Give one of them another name: a step reads a table and another step's rows "
                    "by these names alike.",
                    who,
                )
            tables[made.name] = step.id
        elif made.constant:
            constants[made.name] = made.value
        kinds |= step.kinds
    return Names(kinds, constants, tables)


def _credential(what: str, why: str = _HOLDS, more: str = "", who: str = "") -> HandlerError:
    """The refusal of `what`, which holds a credential or, by its name, would (`why`)."""
    return refused(f"{what} {why}, and a saved pipeline never holds one", _VAULT + more, who)


def _holds_text(value: object) -> bool:
    """Whether a value is a text, or a list with one in it, that is not empty."""
    held = value if isinstance(value, tuple) else (value,)
    return any(isinstance(item, str) and item for item in held)


def variable_kinds(vars: Mapping[str, object], who: str = "") -> dict[str, VariableKind]:
    """Each variable's kind, from its value; a variable no expression could name, or whose
    value is neither one value nor a list of them, is refused, and so is a credential. `who` names
    the step that makes them."""
    kinds: dict[str, VariableKind] = {}
    lower: dict[str, str] = {}
    for n, (name, value) in enumerate(vars.items(), 1):
        if not is_variable_name(name):
            raise refused(f"`vars`: the name of variable {n} breaks the rule", VARIABLE_RULE, who)
        other = lower.setdefault(name.lower(), name)
        if other != name:
            raise refused(
                f"the variables `{other}` and `{name}` differ only in case",
                "Rename one: DuckDB reads $a and $A as one parameter.",
                who,
            )
        held = value if isinstance(value, tuple) else (value,)
        if any(isinstance(item, Mapping | tuple) for item in held):
            raise refused(
                f"the variable `{name}` is neither one value nor a list of values",
                "Give it text, a number, true, false or null, or a list of those.",
                who,
            )
        if any(isinstance(item, str) and holds_unmistakable_credential(item) for item in held):
            raise _credential(f"the variable `{name}`", who=who)
        if _SECRET_WORD.search(name) and _holds_text(value):
            raise _credential(
                f"the variable `{name}`",
                "is named after a credential and holds a text",
                " A variable given only when the pipeline runs is null here; one that is no "
                "secret needs another name.",
                who,
            )
        refuse_slip(value, f"the variable `{name}`", who)
        if isinstance(value, tuple) and list_column(value) is None:
            raise refused(
                f"the variable `{name}` holds values that are not of one type", OF_ONE_TYPE, who
            )
        kinds[name] = VariableKind.LIST if isinstance(value, tuple) else VariableKind.SCALAR
    return kinds


class _StepValidator:
    """One step, its op, and the variables its expressions may name."""

    def __init__(self, step: Step, names: Names) -> None:
        self.step, self.names, self.kinds = step, names, names.kinds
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
        if self.op.dated is not None:
            refuse_name_of_written(self.step.args.get(self.op.dated), self.who)
        self._refuse_credentials()
        self._refuse_two_of_one_name()
        self._refuse_variable_of_source()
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
        if self.op.lake_table(self.step.args) is not None:
            if count:
                both = has_both(self.op)
                raise self._refused(both.message, both.hint)
            return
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
            return self.step.read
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
        variable reaches what a source is asked. And one with a slip of a date word."""
        taken = {name.lower(): name for name in (*self.kinds, *self.names.tables)}
        for n, (name, values) in enumerate(source_binds([self.step]).items(), 1):
            refuse_slip(values, bind_label(name, n), self.who)
            other = taken.get(name.lower())
            if other is not None:
                what = "variable" if other in self.kinds else "temporary table"
                raise self._refused(
                    f"{bind_label(name, n)} has the name of the {what} `{other}`",
                    "Give one of them another name. A variable is for toft's own expressions and "
                    "reaches no source; a run gives a bind its value by the bind's own name.",
                )

    def _refuse_variable_of_source(self) -> None:
        """Refuse a variable's name in what a source is asked, wherever in its args it stands: no
        variable reaches one, and as text it would ask for something nobody meant. In SQL it is
        one where every platform reads a bind, as only the run knows which it is for."""
        if self.op.kind is OpKind.SOURCE:
            asked = self.step.args
        elif (table := self.op.lake_table(self.step.args)) is not None:
            asked = {self.op.lake: table}
        else:
            return
        variables = {name.lower(): name for name in self.kinds}
        for arg, value in asked.items():
            if arg == self.op.sql:
                named = certain_binds(value) if isinstance(value, str) else ()
            else:
                if arg == self.op.dated and isinstance(value, str):
                    value = path_letters(value)  # {{date}} is no variable
                texts = (text for pair in inside([value]) for text in pair if isinstance(text, str))
                named = (found[1] or found[2] for t in texts for found in _AS_VARIABLE.finditer(t))
            for name in (variables[n.lower()] for n in named if n.lower() in variables):
                raise self._refused(
                    f"`{arg}` names the variable `{name}`, and no variable reaches a source",
                    f"{_OWN_BIND if self.op.binds else _AS_IT_IS} Or read the rows, and `filter` "
                    "them with the variable.",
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
                self._refuse_loose_list(text)
            except HandlerError as exc:
                raise self._refused(f"{place}: {exc.message}", exc.hint) from None

    def _refuse_unknown(self, names: Iterable[str]) -> None:
        for name in names:
            for table in (one for one in self.names.tables if one.lower() == name.lower()):
                raise refused(
                    f"`{table}` is a temporary table, and no variable",
                    f"A `sql` step reads it by its name, from {table}, and a `join` or a `lookup` "
                    "as an input. A slice of one column makes a variable.",
                )
            if name not in self.kinds:
                near = did_you_mean(name, self.kinds)
                add = (
                    f"Add `{name}` to `vars`, null when it is given as the pipeline runs, or cut "
                    "it from rows with a `slice` step."
                )
                raise refused(f"`{name}` is no variable here", f"{near} {add}".lstrip())

    def _refuse_loose_list(self, sql: str) -> None:
        lists = {name for name, kind in self.kinds.items() if kind is VariableKind.LIST}
        for name in loose_lists(sql, lists):
            raise refused(
                f"`:{name}` is a list, and stands where it is not all that `in` matches against",
                f"Match against it alone: id in :{name}, or id not in :{name}. With a value more: "
                f"id in :{name} or id = 1. For one value make a slice with scalar=True.",
            )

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
