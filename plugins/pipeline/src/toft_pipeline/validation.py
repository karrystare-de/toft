"""Whether a pipeline document may be saved or run, told before a row is read.

`validate(document)` reads the document's texts and variables, then each step in the order it
would run: its op, its number of inputs, its args and its expressions, against its input's
columns where they are known before the run. The first thing wrong is INVALID_PIPELINE, naming
the step and the arg but never a value; a name that breaks the name rule may be a value typed
in the wrong place, so its place is said instead."""

from __future__ import annotations

import ast
import dataclasses
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING

from toft.contracts import json_value
from toft.core.dsl import VARIABLE_NAME, Expression, VariableKind, parse, to_sql
from toft.core.errors import HandlerError, did_you_mean
from toft.core.names import SEGMENT_HINT, is_segment
from toft.core.params import Params
from toft.core.params import parse as parse_params
from toft.core.redact import holds_credential, is_secret_name
from toft_pipeline._common import MAX_DOCUMENT_BYTES, entries, inside, is_name, refused, too_big
from toft_pipeline.ops import BANNED_ARGS, OPS, OVERRIDES, Columns, Op, OpKind

if TYPE_CHECKING:
    from toft_pipeline.document import PipelineDocument, Step

MAX_VARIABLE_CHARS = 64
_HOLDS = "holds a credential (a login, a password, a token or a connection string)"
_VAULT = (
    "Keep the credential in the vault (toft vault add NAME --platform PLATFORM --secret -, "
    "typed hidden) and name its profile here."
)


def validate(document: PipelineDocument) -> None:
    """Refuse a document that may not be saved or run (see the module). Reads no row and asks
    no other module. Each step is looked at once, in time that grows with the document."""
    if len(document.to_json().encode("utf-8")) > MAX_DOCUMENT_BYTES:
        raise too_big()
    for name in ("name", "description", "runtime"):
        if holds_credential(getattr(document, name) or ""):
            raise _credential(f"`{name}`")
    if document.runtime is not None and not is_segment(document.runtime):
        raise refused("`runtime` is no runtime's name", SEGMENT_HINT)
    kinds = _variable_kinds(document.vars)
    if not document.steps:
        raise refused("the pipeline has no steps", "Give it at least one step.")
    columns: dict[str, Columns] = {}
    for step in document.order():
        columns[step.id] = _StepValidator(step, kinds).columns([columns[i] for i in step.inputs])


def _credential(what: str, why: str = _HOLDS, more: str = "", who: str = "") -> HandlerError:
    """The refusal of `what`, which holds a credential or, by its name, would (`why`)."""
    return refused(f"{what} {why}, and a saved pipeline never holds one", _VAULT + more, who)


def _refuse_banned(key: str, what: str, who: str = "") -> None:
    banned = key.casefold()
    if banned not in BANNED_ARGS:
        return
    if banned in OVERRIDES:
        fix = f"Give {banned} each time the pipeline runs: a saved one never loosens a guard."
    else:
        fix = f"{_VAULT} A column of that name can be no key here: rename it before this step."
    raise refused(f"{what} may not hold `{banned}`", fix, who)


def _variable_kinds(vars: Mapping[str, object]) -> dict[str, VariableKind]:
    """Each variable's kind, from its value; a variable no expression could name, or whose
    value is neither one value nor a list of them, is refused, and so is a credential."""
    kinds: dict[str, VariableKind] = {}
    lower: dict[str, str] = {}
    for n, (name, value) in enumerate(vars.items(), 1):
        if (
            not VARIABLE_NAME.fullmatch(name)
            or len(name) > MAX_VARIABLE_CHARS
            or holds_credential(name)
        ):
            raise refused(
                f"`vars`: the name of variable {n} breaks the rule",
                "A variable's name is letters a-z in either case, digits and _, starts with a "
                f"letter and has at most {MAX_VARIABLE_CHARS} characters.",
            )
        _refuse_banned(name, "it", "`vars`")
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
        if any(isinstance(item, str) and holds_credential(item) for item in held):
            raise _credential(f"the variable `{name}`")
        if value is not None and is_secret_name(name):
            raise _credential(
                f"the variable `{name}`",
                "is named after a credential and has a value",
                " A value given only when the pipeline runs is null here; anything else needs "
                "a name that is no secret's.",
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
        for key, _ in inside(self.step.args):
            if key is not None:
                _refuse_banned(key, "its args", self.who)
        args = self._read_args()
        self._refuse_credentials()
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
        if most is None:
            takes = f"{least} or more inputs"
        elif most == 0:
            takes = "no input"
        elif least == most:
            takes = "1 input" if most == 1 else f"{most} inputs"
        else:
            takes = f"{least} to {most} inputs"
        raise self._refused(
            f"it takes {takes}, and has {count:,}",
            "`inputs` lists the ids of the steps whose rows it takes.",
        )

    def _read_args(self) -> Params:
        """The step's args as its op declares them; what is wrong with them all at once."""
        args = self.op.args
        for n, name in enumerate(self.step.args, 1):
            if not is_name(name):
                takes = ", ".join(f"`{f.name}`" for f in dataclasses.fields(args)) or "no args"
                raise self._refused(f"arg {n} is none `{self.op.name}` takes", f"It takes {takes}.")
        try:
            return parse_params(args, json_value(self.step.args))
        except HandlerError as exc:
            raise self._refused(exc.message.removeprefix(f"{args.__name__}: "), exc.hint) from None

    def _refuse_credentials(self) -> None:
        """Refuse a credential typed as a value or a key. An expression's text is left to
        `_literal_credential`: `token == :t` reads like a password being set, and is none."""
        for name, value in self.step.args.items():
            for key, item in inside([value]):
                texts = (key,) if name in self.op.expressions else (key, item)
                if any(isinstance(text, str) and holds_credential(text) for text in texts):
                    raise _credential(f"`{name}`", who=self.who)
                # a source's mapping goes to another system (headers, binds); in any other
                # step its keys are columns, and a column may be called `token`
                named = key is not None and item is not None and is_secret_name(key)
                if named and self.op.kind is OpKind.SOURCE:
                    raise _credential(
                        f"`{name}`", "has a key named after a credential", who=self.who
                    )

    def _refuse_expressions(self, columns: Columns) -> None:
        for place, text in self._expressions():
            try:
                expression = self._compile(text, columns)
            except HandlerError as exc:
                raise self._refused(f"{place}: {exc.message}", exc.hint) from None
            if _literal_credential(expression.tree):
                more = " Or compare with a variable (:name), given when the pipeline runs."
                raise _credential(place, more=more, who=self.who)

    def _expressions(self) -> Iterator[tuple[str, str]]:
        """Each expression in the step's args, after where it is: `` `columns`, `total` ``."""
        for name in self.op.expressions:
            value = self.step.args.get(name)
            if isinstance(value, str):
                yield f"`{name}`", value
            elif value is not None:
                for n, (key, text) in enumerate(entries(value), 1):
                    named = key is not None and is_name(key)
                    yield f"`{name}`, {f'`{key}`' if named else f'entry {n}'}", text

    def _compile(self, text: str, columns: Columns) -> Expression:
        """Read `text` as DuckDB SQL would be made from it. With `columns` not known yet, any
        name is taken for a column, and the rest is read all the same."""
        expression = parse(text)
        if columns is None:
            names = (n.id for n in ast.walk(expression.tree) if isinstance(n, ast.Name))
            columns = frozenset(names)
        used = {name: self.kinds[name] for name in expression.variables if name in self.kinds}
        # only those it uses, as each call reads them all; every one when one is unknown, so
        # the refusal names the close ones
        known = used if len(used) == len(expression.variables) else self.kinds
        to_sql(text, columns, variables=known)
        return expression


def _literal_credential(tree: ast.expr) -> bool:
    """Whether an expression holds a credential: in a text it writes, or as the text it
    compares a column named after a secret with (`password == 'x'`)."""
    for node in ast.walk(tree):
        if _is_text(node) and holds_credential(node.value):
            return True
        if isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            sides += [e for s in sides if isinstance(s, ast.Tuple | ast.List) for e in s.elts]
            secret = any(isinstance(s, ast.Name) and is_secret_name(s.id) for s in sides)
            if secret and any(_is_text(s) for s in sides):
                return True
    return False


def _is_text(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)
