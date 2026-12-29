"""A pipeline as it is built in a notebook, `toft.pipeline.Pipeline(name)`: in a list of steps,
in a chain, or with the steps held in variables. All three make one document.

    pl = toft.pipeline
    pl.Pipeline("daily", [pl.lake("raw.orders"), pl.filter("amount > 0"), pl.write("sales.big")])

    pl.Pipeline("daily").lake("raw.orders").filter("amount > 0").write("sales.big")

    p = pl.Pipeline("daily")
    rows = p.lake("raw.orders")
    p.write(p.filter(rows, "amount > 0"), "sales.big")

A step is looked at as it is added (`toft_pipeline.validation`), so what is wrong with it shows at
the line that wrote it. `Pipeline` holds the document and never a row: `save` and `run` go through
the operations of those names, as any caller's do.

Light: no driver."""

from __future__ import annotations

import dataclasses
import html
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from functools import partial
from itertools import islice, takewhile
from typing import Any, Protocol, Self

from toft.core.errors import HandlerError, did_you_mean, with_names
from toft_pipeline._common import bad_args, is_name, refused
from toft_pipeline.calls import (
    Holds,
    WorksOn,
    hinted,
    holds_inputs,
    in_words,
    is_table,
    method,
    read_call,
    refuse_count,
    rows_first,
    usage,
)
from toft_pipeline.document import PipelineDocument, Step
from toft_pipeline.ops import OPS, Columns, Op
from toft_pipeline.validation import (
    source_binds,
    validate_added,
    validate_steps,
    variable_kinds,
)

_SET = ("description", "name", "runtime", "vars")  # what is changed by setting it
# what `pipeline.run` takes beside a value for each variable, and `p.run` does not: how to say it
_NO_VARIABLES = {
    "dry_run": "To run on the first rows and write nothing: p.dry_run(rows=...).",
    "rows": "To run on the first rows and write nothing: p.dry_run(rows=...).",
    "vars": "Give each variable by its name: p.run(since='2026-03-01').",
}
_ALLOW = "allow_classification"


class Shown(Protocol):
    """What a notebook shows as a table: `Rows` of toft.api, which a plugin may not import."""

    def _repr_html_(self) -> str: ...


class Report(Shown, Protocol):
    """What an operation tells of its call: an `Item` of toft.api, whose keys are attributes
    too."""

    def __getitem__(self, key: str, /) -> Any: ...

    def __getattr__(self, name: str, /) -> Any: ...


class Operations(Protocol):
    """What a pipeline is saved, run and shown through: the facade of the pipeline operations
    (`toft.api.Facade`)."""

    def save(self, *, document: Mapping[str, Any]) -> Report: ...

    def run(self, **params: Any) -> Report: ...

    def load(self, *, name: str, rev: int | None) -> Report: ...

    def as_rows(
        self, records: Sequence[Mapping[str, Any]], columns: Mapping[str, type] | None = None
    ) -> Shown: ...


@dataclass(frozen=True)
class _Saved:
    """The revision a pipeline was saved as, with the pipeline's id, and the sha256 its document
    had then. The id tells the run when the name is another pipeline's by now, and `is_latest` that
    nobody asked for just this revision."""

    id: str
    rev: int
    sha256: str
    is_latest: bool = True


class Pipeline:
    """A pipeline being built. Every op of toft's is a method, `p.filter("amount > 0")`, that adds
    a step and returns its handle.

    - `p.document` is the document so far (`toft_pipeline.document.PipelineDocument`).
    - `p.save()` keeps it as a new revision of the pipeline called `name`.
    - `p.dry_run(rows=None, vars=None)` runs every step on the first rows of each source, writes
      nothing and returns the report. It works before the pipeline is saved.
    - `p.run(**vars)` runs the saved pipeline, with these values for its variables, and for the
      binds of its sources: `p.run(since="2026-03-01")`.
    - `p.name`, `p.description`, `p.vars` and `p.runtime` are the document's, and setting one
      changes it: `p.name = "mine"` makes another pipeline of it.
    - `p["s2"]` is the handle of the step with that id, such as one of a loaded pipeline.
    - `p.slice("ids", columns=["id"])` and `p.var("least", 5)` keep something under a name, beside
      the chain, and return what the step after them takes: `p.lake(...).slice(...).filter(...)`
      filters the rows of the lake table.

    `steps` is the list form: each takes the rows of the one before it. `vars` holds the
    variables expressions may name (`:since`), each with its value, or None for one that is given
    when it runs. `operations` is what the last three go through: the pipeline's command group."""

    def __init__(
        self,
        name: str,
        steps: Iterable[Step] = (),
        *,
        vars: Mapping[str, Any] | None = None,
        description: str | None = None,
        runtime: str | None = None,
        operations: Operations,
    ) -> None:
        with hinted():
            self._start(
                PipelineDocument(
                    name=name, vars=_variables(vars), description=description, runtime=runtime
                ),
                operations,
            )
            variable_kinds(self._document.vars)
            for place, step in enumerate(_listed(steps), 1):
                if not isinstance(step, Step):
                    raise bad_args(
                        f"`steps`: number {place} is {in_words(step)}, and no step",
                        "Make a step as toft.pipeline.filter('amount > 0') does: without a table.",
                    )
                if not step.inputs:
                    usual = self._usual(OPS.get(step.op), step.args)
                    step = dataclasses.replace(step, inputs=usual)
                self._add(step)

    def _start(self, document: PipelineDocument, operations: Operations) -> None:
        self._operations = operations
        self._document = document
        self._columns: dict[str, Columns] = {}  # of each step's output (`validate_steps`)
        self._saved: _Saved | None = None

    @classmethod
    def of_revision(cls, loaded: Report, operations: Operations) -> Self:
        """The saved revision that `pipeline.load` gave, to run it as it is or to go on from. One
        that does not validate any more, which loading it warned of, is there to read."""
        document = PipelineDocument.from_dict(loaded["document"])
        made = cls.__new__(cls)
        made._start(document, operations)
        with suppress(HandlerError):
            made._columns = validate_steps(document)
        is_latest = loaded["rev"] == loaded["latest"]
        made._saved = _Saved(loaded["id"], loaded["rev"], document.sha256(), is_latest)
        return made

    # -- its steps -----------------------------------------------------------------------------

    @property
    def document(self) -> PipelineDocument:
        """The document so far. It never changes: a step more is another document."""
        return self._document

    @property
    def name(self) -> str:
        """The name it is saved under. Another one makes another pipeline of it, as for one of
        personal's that is kept in a tenant."""
        return self._document.name

    @property
    def description(self) -> str | None:
        """What it is for, as its listing shows it."""
        return self._document.description

    @property
    def vars(self) -> Mapping[str, Any]:
        """The variables its expressions may name, each with its value. It is read, not filled
        in: `p.vars = {...}` gives it others."""
        return self._document.vars

    @property
    def runtime(self) -> str | None:
        """The runtime made by hand that it runs in; None, as it begins, for the one toft makes for
        it when a step needs one."""
        return self._document.runtime

    def __setattr__(self, name: str, value: Any) -> None:
        if name.startswith("_"):
            object.__setattr__(self, name, value)
        else:
            self._change(name, value)

    def _change(self, name: str, value: Any) -> None:
        """Set `name` in the document. Its steps are looked at again: one may name a variable
        that is gone."""
        if name not in _SET:
            raise AttributeError(with_names(f"{name!r} can't be set.", name, _SET, "To set"))
        with hinted():
            value = _variables(value) if name == "vars" else value
            document = dataclasses.replace(self._document, **{name: value})
            variable_kinds(document.vars)
            columns = validate_steps(document)
        self._document, self._columns = document, columns

    def __getattr__(self, name: str) -> Any:
        op = _op(self, name, "_document")
        if op is None:
            raise _unknown(self, f"a pipeline has no {name!r}.", name)
        return _step_method(op, partial(self._take, op, _ON_PIPELINE), _ON_PIPELINE)

    def __getitem__(self, id: str) -> Handle:
        """The handle of the step with this id."""
        ids = [step.id for step in self._document.steps]
        if id in ids:
            return Handle(self, id)
        what = f"no step `{id}`" if isinstance(id, str) and is_name(id) else "no such step"
        with hinted():
            raise bad_args(
                f"the pipeline has {what}",
                with_names("", str(id), ids, "Its steps") or "It has no steps yet.",
            )

    def __dir__(self) -> list[str]:
        return sorted({*super().__dir__(), *OPS})

    def _take(self, op: Op, on: WorksOn, /, *given: Any, **named: Any) -> Handle | Pipeline:
        """Add a step of `op`, as a call of its method asks for it."""
        with hinted(), self._table_meant(op, given):
            given = self._with_tables(op, given)
            asked = read_call(op, *rows_first(op, given, named, on), is_input, on)
            args = {k: v for k, v in asked.args.items() if v is not None or k != op.lake}
            inputs = tuple(
                self._id_of(n, handle, usage(op, on)) for n, handle in enumerate(asked.inputs, 1)
            )
            if inputs or op.min_inputs > 1:  # the step added last is no two of them
                refuse_count(op, len(inputs), on)
            inputs = inputs or self._usual(op, args)
            return self._add(Step(op=op.name, inputs=inputs, args=args, id=asked.id))

    def _usual(self, op: Op | None, args: Mapping[str, Any]) -> tuple[str, ...]:
        """What a step of `op` takes when its call names nothing: the step added last whose rows
        are in the chain."""
        if op is not None and (op.max_inputs == 0 or op.lake_table(args) is not None):
            return ()
        chain = (step.id for step in reversed(self._document.steps) if step.made is None)
        last = tuple(islice(chain, 1))
        if not last and op is not None and op.min_inputs:
            raise refused(
                "there is no step yet whose rows it takes",
                "Start the pipeline with a source, such as lake('sales.orders').",
                f"`{op.name}`",
            )
        return last

    def _with_tables(self, op: Op, given: Sequence[Any]) -> Sequence[Any]:
        """What is `given` by place, with a handle for each name of a temporary table among the
        first ones, when `op` takes several inputs: `rows.join("big", on=["id"])`. The text that
        stands first in a call of any other op is its arg."""
        if op.max_inputs in (0, 1):
            return given
        found = [Handle(self, one) if self._is_table(one) else one for one in given]
        first = [*takewhile(is_input, found)]
        return (*first, *given[len(first) :])

    @contextmanager
    def _table_meant(self, op: Op, given: Sequence[Any]) -> Iterator[None]:
        """Say which temporary table is close to a text `given` by place, when the step of an op
        that could have taken one is refused."""
        try:
            yield
        except HandlerError as exc:
            texts = [one for one in given if isinstance(one, str) and not self._is_table(one)]
            for text in texts if op.max_inputs not in (0, 1) else ():
                exc.hint = f"{did_you_mean(text, self._document.names.tables)} {exc.hint}".lstrip()
            raise

    def _is_table(self, given: Any) -> bool:
        return isinstance(given, str) and given in self._document.names.tables

    def _id_of(self, place: int, given: Any, usage: str) -> str:
        if self._is_table(given):
            return given
        if not isinstance(given, Handle):
            raise bad_args(
                f"input {place} is {in_words(given)}, and a step takes handles",
                _way_to_a_handle(given, usage),
            )
        if given.pipeline is not self:
            raise bad_args(
                f"input {place} is a handle of another pipeline (`{given.pipeline.name}`)",
                "Add the step it stands for to this pipeline, and give that one's handle.",
            )
        return given.id

    def _add(self, step: Step) -> Handle | Pipeline:
        """Add a step; what the step after it takes, which is not the rows of one that keeps
        them under a name but those it was given itself."""
        document = self._document.adding(step)
        document.order()  # its id is one, and taken by no other step; its inputs are steps
        added = document.steps[-1]
        made = validate_added(document, self._columns)
        self._document = document
        self._columns = {**self._columns, added.output: made}  # a copy of the pipeline has its own
        if added.made is None:
            return Handle(self, added.id)
        ids = {one.id for one in document.steps}
        return next((Handle(self, given) for given in added.inputs if given in ids), self)

    # -- saved and run -------------------------------------------------------------------------

    @property
    def _draft(self) -> bool:
        """Whether it holds what no revision it knows of does."""
        return self._saved is None or self._saved.sha256 != self._document.sha256()

    def save(self) -> Report:
        """Keep the pipeline as a new revision, through `pipeline.save`: the report, with its
        `name`, `rev` and `sha256`. A document that is the latest revision's already makes no
        new one."""
        document = self._document
        kept = self._operations.save(document=document.to_dict())
        self._saved = _Saved(kept["id"], kept["rev"], document.sha256())
        return kept

    def dry_run(
        self,
        rows: int | None = None,
        vars: Mapping[str, Any] | None = None,
        *,
        allow_classification: str | None = None,
    ) -> Report:
        """Run every step on the first `rows` rows of each source (`PipelineConfig.dry_run_rows`
        without it) through `pipeline.run`, and write nothing. The report says of each step how
        many rows it made, its columns, what it took and what is wrong; a notebook shows it as a
        table. A pipeline with unsaved changes runs as it is now. `vars` gives variables a value,
        as `run` takes them: `p.dry_run(vars={"since": "2026-03-01"})`."""
        with hinted():
            given = _variables(vars)
            self._refuse_other_than_variables(given)
        return self._operations.run(
            **self._what_runs(),
            dry_run=True,
            rows=rows,
            vars=given,
            allow_classification=allow_classification,
        )

    def run(self, /, *, allow_classification: str | None = None, **vars: Any) -> Report:
        """Run the saved pipeline through `pipeline.run`, with `vars` for its variables: the
        report. One with unsaved changes is refused: what runs is always a revision.
        `allow_classification="restricted"` lets this one run write rows of up to that level into
        a lake that holds less strict ones."""
        with hinted():
            if allow_classification is not None and _ALLOW in self._given_by_name:
                kind = "variable" if _ALLOW in self._document.names.kinds else "bind"
                raise bad_args(
                    f"`{_ALLOW}` is a {kind} of this pipeline, and a permission of a run too",
                    f"Say which: toft.pipeline.run(name={self.name!r}, "
                    f"vars={{'{_ALLOW}': ...}}) gives the {kind} a value.",
                )
            self._refuse_other_than_variables(vars)
            if self._draft:
                what = "was never saved" if self._saved is None else "has unsaved changes"
                raise bad_args(
                    f"the pipeline {what}, and only a saved one runs",
                    "Save it first: p.save(). To try it as it is: p.dry_run().",
                )
        return self._operations.run(
            **self._what_runs(), vars=vars, allow_classification=allow_classification
        )

    def _refuse_other_than_variables(self, given: Mapping[str, Any]) -> None:
        """Refuse a name the document has no variable and no bind of: the run would ignore it, and
        write."""
        known = self._given_by_name
        tables = self._document.names.tables  # the run says why one takes no value
        others = given.keys() - {*known, *tables}
        for name in sorted(others, key=lambda n: n not in _NO_VARIABLES):
            hint = "The pipeline has no variables: `vars` declares them."
            if known:
                own = sorted(self._document.names.kinds)
                binds = known[len(own) :]
                ones = [f"The pipeline's variables are {', '.join(own)}."] if own else []
                ones += [f"The binds of its sources are {', '.join(binds)}."] if binds else []
                hint = f"{did_you_mean(name, known)} {' '.join(ones)}".lstrip()
            hint = _NO_VARIABLES.get(name, hint)
            shown = f"`{name}`" if is_name(name.lower()) else "a name given"
            raise bad_args(f"{shown} is no variable of the pipeline", hint)

    @property
    def _given_by_name(self) -> list[str]:
        """What a run may give a value: the variables, then the binds of the sources."""
        kinds = self._document.names.kinds
        return [*sorted(kinds), *sorted(source_binds(self._document.steps))]

    def _what_runs(self) -> dict[str, Any]:
        if self._saved is None or self._draft:
            return {"document": self._document.to_dict()}
        which = "seen" if self._saved.is_latest else "rev"
        return {"name": self.name, which: self._saved.rev, "id": self._saved.id}

    # -- shown ---------------------------------------------------------------------------------

    def _title(self) -> str:
        state = "unsaved" if self._saved is None else f"revision {self._saved.rev}"
        if self._saved is not None and self._draft:
            state += ", with unsaved changes"
        return f"pipeline {self.name!r} ({state})"

    def __repr__(self) -> str:
        """Its steps by id, each with its args and what it takes. The value of a bind, a constant or
        a rule is not shown, nor what looks like a secret: a notebook keeps what a cell shows."""
        return "\n".join([self._title(), *(f"  {line}" for line in self._document.told())])

    def _repr_html_(self) -> str:
        """In a notebook: what its text says, as a table."""
        return self._page(self._title())

    def _page(self, title: str) -> str:
        document = self._document
        kept = {step.id: step.made.name for step in document.steps if step.made is not None}
        steps = [
            {
                "id": step.id,
                "op": step.op,
                **({"keeps": kept.get(step.id)} if kept else {}),
                "args": step.told() or None,
                "takes": ", ".join(step.inputs) or None,
            }
            for step in document.steps
        ]
        table = f"\n{self._operations.as_rows(steps)._repr_html_()}" if steps else ""
        return f"<p>{html.escape(title)}</p>{table}"


class Handle:
    """A step of a pipeline, as what comes after it takes it. Every op is a method that adds a
    step on this one's rows, so steps chain; `pipeline` is the pipeline, and what a pipeline has
    (`save`, `dry_run`, `run`, `document`, `name`) is here too, for the end of a chain."""

    pipeline: Pipeline
    id: str

    def __init__(self, pipeline: Pipeline, id: str) -> None:
        self.__dict__.update(pipeline=pipeline, id=id)

    def __setattr__(self, name: str, value: Any) -> None:
        self.pipeline._change(name, value)

    def __getattr__(self, name: str) -> Any:
        op = _op(self, name, "pipeline")
        if op is None:
            if not hasattr(type(self.pipeline), name):
                raise _unknown(self, f"a step of a pipeline has no {name!r}.", name)
            return getattr(self.pipeline, name)
        take = partial(self.pipeline._take, op, _ON_HANDLE)
        # a source takes no rows, this step's neither
        call = take if op.max_inputs == 0 else partial(take, self)
        if op.makes is not None:
            return _step_method(op, partial(self._after, call), _ON_HANDLE)
        return _step_method(op, call, _ON_HANDLE)

    def _after(self, call: Callable[..., Any], /, *given: Any, **named: Any) -> Handle:
        """This step again, once a step beside the chain is added: the chain goes on from here."""
        call(*given, **named)
        return self

    def __getitem__(self, id: str) -> Handle:
        """The handle of the pipeline's step with this id."""
        return self.pipeline[id]

    def __dir__(self) -> list[str]:
        return sorted({*super().__dir__(), *dir(self.pipeline)})

    def __repr__(self) -> str:
        return f"step {self.id!r} of {self.pipeline!r}"

    def _repr_html_(self) -> str:
        return self.pipeline._page(f"step {self.id!r} of {self.pipeline._title()}")


_ON_PIPELINE = WorksOn(Holds.HANDLE, Handle)
_ON_HANDLE = WorksOn(Holds.HANDLE, Handle, own=True)


def _op(owner: Any, name: str, made: str) -> Op | None:
    """The op `name`, for an attribute `owner` does not have. Asked for by copy or pickle, before
    it has `made`, it has none."""
    if name.startswith("_") or made not in owner.__dict__:
        raise AttributeError(name)
    return OPS.get(name)


def _unknown(owner: Any, what: str, name: str) -> AttributeError:
    return AttributeError(with_names(what, name, (n for n in dir(owner) if n[0] != "_")))


def _step_method(op: Op, call: Callable[..., Any], on: WorksOn) -> Callable[..., Any]:
    if op.makes is None:
        note = f"Adds a step and returns its handle. {_whose_rows(op, on)}"
        return method(op, call, on=on, returns=Handle, note=note, named=True)
    goes_on = "this step's handle" if on.own else "the handle of the rows it takes, or the pipeline"
    note = f"Adds a step beside the chain and returns {goes_on}."
    if op.max_inputs != 0:
        note += f" {_whose_rows(op, on)}"
    returns = Handle if on.own else Handle | Pipeline
    return method(op, call, on=on, returns=returns, note=note, named=True)


def _whose_rows(op: Op, on: WorksOn) -> str:
    """What a step of `op` takes, for its method's help."""
    if op.max_inputs == 0:
        return "It brings rows in, so it takes no handle."
    if on.own:
        more = "" if op.max_inputs == 1 else ", then those of the handles given"
        return f"It takes this step's rows{more}."
    if op.max_inputs == 1:
        return (
            "It takes the rows of the step added last, or of a handle given first: "
            f"{usage(op, on)}."
        )
    usual = "" if op.min_inputs > 1 else ", or of the step added last without one"
    return f"It takes the rows of the handles given{usual}."


def _variables(given: Any) -> dict[str, Any]:
    """The `vars` a caller gives, as the document takes them; None is none."""
    if given is not None and not isinstance(given, Mapping):
        raise bad_args(
            f"`vars` is {in_words(given)}, and no dict",
            "Give each variable its value, or None for one that is given when the pipeline runs: "
            "vars={'since': None}.",
        )
    return dict(given or {})


def _listed(steps: Any) -> Iterable[Any]:
    if isinstance(steps, str | Mapping) or not isinstance(steps, Iterable):
        raise bad_args(
            f"`steps` is {in_words(steps)}, and no list",
            "Put the steps in one: Pipeline(name, [step]).",
        )
    return steps


def _way_to_a_handle(given: Any, usage: str) -> str:
    """The hint for what was given where a handle is taken."""
    if isinstance(given, str):
        return (
            f"A step is taken by its handle, as p['orders'] for the one called so: {usage}. The "
            "temporary table of a slice is taken by its name."
        )
    if given is None:
        return f"Keep the handle a step returns: rows = p.lake('sales.orders'). Then: {usage}."
    if holds_inputs(given, is_input):
        return f"Give them one by one: {usage}."
    return (
        "A pipeline reads its rows itself, each time it runs: start it with a source, such as "
        "lake('sales.orders'). For a table you hold, call toft.pipeline.<op>(table, ...)."
    )


def is_input(value: Any) -> bool:
    """Whether `value` is what an op works on, and no arg: a handle, or a table."""
    return isinstance(value, Handle) or is_table(value)
