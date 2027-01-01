"""What a run of a pipeline reaches, worked out in main from its document before a step runs.

Main plans the run and then runs it (`Handler.planned_in_main`). Both go through `asked` and
`ready`, which put the same questions: the plan asks them, and the run gets the answers its plan
heard. So a run goes by the document, the variables, the lookups and the version of each lake
table that several steps read, as they were looked at, whatever is saved, renamed, set or written
meanwhile. `plan_steps` then names the operation of each source and each
write with every param it will have, and the run may make those calls and no other
(NOT_GRANTED).

A document with a step whose operation runs in a runtime makes the whole run one job there
(`Ready.is_job`), in the runtime `toft_pipeline.own_runtime` says. Main then plans it once more as
the job's, with the same code and the answers it has, and the job goes by the answers in its
ticket.

What is wrong with a call (an unknown variable, a name another pipeline has now) is refused by
`asked`; what is wrong with the pipeline or what it reaches (a step this toft can't run, a table
that is gone, rows too strict for their lake), by `ready` and `plan_steps`. The first is no run of
the pipeline's; the second is one that failed before its first step.

No message holds a variable's value, nor the name given for one that the document doesn't have:
it may be a value typed in the wrong place.

Light: no driver."""

from __future__ import annotations

import contextlib
import dataclasses
import math
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from toft.contracts import Issue
from toft.core.classification import Classification, strictest
from toft.core.days import Dated, run_day
from toft.core.dsl import VariableKind, lookup_parameter, parse
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.errors import about as about_param
from toft.dispatch import Planner
from toft.dispatch.fetch import LAKE_TABLE
from toft_pipeline import report
from toft_pipeline.configs import PipelineConfig
from toft_pipeline.dates import file_days, given_days, on_day, own_days, own_text
from toft_pipeline.document import PipelineDocument, Step
from toft_pipeline.names import Names, expressions
from toft_pipeline.ops import (
    LAKE_READ,
    OPS,
    Ask,
    Call,
    Op,
    OpKind,
    SavedStep,
    StepFile,
    child_call,
    file_name,
)
from toft_pipeline.own_runtime import needs_runtime
from toft_pipeline.params import RunParams
from toft_pipeline.saved import about, ignored
from toft_pipeline.validation import source_binds
from toft_pipeline.values import OF_ONE_TYPE, ONE_VALUE, list_column, said

LAKE_WRITE = "dataset.write"
_NO_TABLE = ("TABLE_NOT_FOUND", "TABLE_VERSION_NOT_FOUND")
_BOUND = (str, bool, int, float, type(None))  # what a bind takes: what a source's operation does
_STANDS_IN = "0"  # for a value only a run is given: a source's plan takes any text for a bind


@dataclass(frozen=True, kw_only=True)
class Asked:
    """What a call of `pipeline.run` asks for: the document, each variable's kind and value, and
    which revision it is (`id`, `rev` and `sha256`: None for a document that was never saved).
    A slice's variable has a value here only when this run is given one, and its step does not run.
    `binds` has the values given for binds of the document's sources; the document's own are in
    the steps' args.
    `today` is the day of the run, which every date in it counts from, and `dates` what each date
    word of it is on that day.
    `cap` is a dry run's rows of each source, None in a real run, and `allow` the level this run
    may write into a lake that holds less strict rows. `is_latest`: no later revision was saved.
    `unfit`: why the document may not run, in a plan for the features alone."""

    document: PipelineDocument
    kinds: Mapping[str, VariableKind]
    values: Mapping[str, Any] = field(repr=False)
    binds: Mapping[str, Any] = field(repr=False)
    today: date
    cap: int | None
    dates: tuple[Dated, ...] = ()
    allow: Classification | None = None
    id: str | None = None
    rev: int | None = None
    sha256: str | None = None
    is_latest: bool = False
    warnings: tuple[Issue, ...] = ()
    unfit: HandlerError | None = None

    @property
    def dry_run(self) -> bool:
        return self.cap is not None


@dataclass(frozen=True)
class Runnable:
    """A step with its op and its args, read, with the day in the path of a file. `known` is what
    main worked out of its call: its binds' values in this run, and a saved query's SQL."""

    step: Step
    op: Op
    args: Any
    known: Mapping[str, Any] = field(default_factory=dict, repr=False)
    tables: tuple[str, ...] = ()  # the temporary tables its SQL reads, beside its inputs
    version: int | None = None  # of the lake table it reads, when the run chose it (`_at_one`)

    @property
    def id(self) -> str:
        assert self.step.id is not None  # a document names each of its steps
        return self.step.id

    @property
    def reads_lake(self) -> bool:
        """Whether it is a slice that cuts a lake table, not the rows of a step."""
        return self.op.lake_table(self.step.args) is not None

    @property
    def read_table(self) -> str | None:
        """The lake table it reads, as the step names it; None when it reads none."""
        if self.reads_lake:
            return str(self.op.lake_table(self.step.args))
        if self.op.kind is not OpKind.SOURCE or self.op.call is None:
            return None
        call = self.op.call(self.args)
        table = call.params.get("table")  # none for a query over the lakes
        return str(table) if call.operation == LAKE_READ and table is not None else None

    @property
    def names_no_version(self) -> bool:
        """Whether it reads a lake table, and leaves to the run which version."""
        return self.read_table is not None and "@" not in self.read_table

    @property
    def variable(self) -> str | None:
        """The variable it makes, if it does."""
        made = self.step.made
        return None if made is None or made.is_table else made.name

    @property
    def output(self) -> str:
        """What the steps after it call its rows: its id, or the name of its temporary table."""
        return self.step.output or self.id

    @property
    def name(self) -> str:
        return f"step `{self.id}` ({self.op.name})"

    @property
    def lake_table(self) -> str | None:
        """The lake table the step writes, or None when it writes none."""
        if self.op.kind is not OpKind.WRITE or self.op.call is None:
            return None
        call = self.op.call(self.args)
        return str(call.params["table"]) if call.operation == LAKE_WRITE else None

    def call(self, asked: Asked, rows: StepFile | None = None) -> Call:
        """What the step runs, for a source or a write (`child_call`)."""
        known = self.known
        if self.version is not None:
            known = {**known, "table": f"{self.read_table}@{self.version}"}
        return child_call(
            self.id,
            self.op,
            self.args,
            rows=rows,
            cap=asked.cap,
            allow=asked.allow,
            known=known,
        )

    def rows(
        self, inputs: Sequence[StepFile], level: Classification | str | None = None
    ) -> StepFile:
        """What the steps after it are told of its rows. A source's are at the `level` it gives, and
        so are those a slice reads itself; an SQL step's are as strict as the strictest of what it
        reads, its `inputs` and then the slices it names, and say which that is; a check's and a
        write's are the ones it was given."""
        if self.op.kind in (OpKind.CHECK, OpKind.WRITE):
            return inputs[0]
        file = file_name(self.id)
        read = [*inputs]
        if self.op.kind is OpKind.SOURCE or self.reads_lake:
            read.append(StepFile(file, strictest(level), self.name))
        most = strictest(*(given.level for given in read))
        named = (given.level_from for given in read if given.level is most)
        return StepFile(file, most, next(named, self.name))


@dataclass(frozen=True, kw_only=True)
class Ready:
    """A run that nothing in its document refuses: its steps, each after those it takes rows
    from, and the lookups their expressions read, by name."""

    asked: Asked
    steps: tuple[Runnable, ...]
    lookups: Mapping[str, Any] = field(repr=False)

    def runs(self, step: Runnable) -> bool:
        """Whether a step has anything to run: a constant has not, nor a slice whose variable this
        run is given a value for."""
        return step.step.made is None or step.step.made.name not in self.asked.values

    @property
    def values(self) -> dict[str, Any]:
        """What each parameter of a step's SQL is bound to: the variables, and the lookups."""
        read = {lookup_parameter(name): value for name, value in self.lookups.items()}
        return {**self.asked.values, **read}

    @property
    def constants(self) -> list[Any]:
        """The values the document itself holds for the binds of its sources, and the day of each
        date word."""
        held = source_binds(self.asked.document.steps)
        days = [dated.day for dated in self.asked.dates]
        return [*(each for values in held.values() for each in own_text(values)), *days]

    @property
    def is_job(self) -> bool:
        """Whether the run is one job in a runtime."""
        return needs_runtime(self.asked.document)

    @property
    def lake_tables(self) -> dict[str, str]:
        """The lake table each write step writes, by the step's id."""
        return {step.id: step.lake_table for step in self.steps if step.lake_table is not None}


# -- what was asked for ----------------------------------------------------------------------


def asked(
    p: RunParams,
    ask: Ask,
    config: PipelineConfig,
    *,
    features_only: bool = False,
) -> Asked:
    """What the call asks for: the saved revision (`pipeline.load`) or the document given, with
    the values given for its variables. With `features_only` (`Planner.features_only`) one that has
    no value has one that stands in for it (`_stood_in`), and a saved document that does not
    validate any more is `Asked.unfit`, where a run of it is refused."""
    cap = None
    if p.dry_run:
        cap = config.dry_run_rows if p.rows is None else p.rows
    saved: Mapping[str, Any] = {}
    if p.document is not None:
        document = PipelineDocument.from_dict(p.document, strict=True)
    else:
        saved = ask("pipeline.load", name=p.name, rev=p.revision)
        if p.id is not None and p.id != saved["id"]:
            raise _renamed(saved["name"])
        document = PipelineDocument.from_dict(saved["document"])
    unfit = None
    try:
        with about(saved["name"], saved["rev"]) if saved else contextlib.nullcontext():
            document.validate()
    except HandlerError as exc:
        if not (features_only and saved and _has_shape(document)):
            raise
        unfit = exc
    with refused_as(unfit):
        kinds = document.names.kinds
        given = _stood_in(document, p.vars) if features_only else p.vars
        today = run_day(p.today)
        values = _values(document, given, today, p.dry_run)
    unread = saved.get("ignored")
    return Asked(
        document=document,
        kinds=kinds,
        values=values.variables,
        binds=values.binds,
        today=today,
        cap=cap,
        dates=values.dates,
        allow=p.allow_classification,
        **{name: saved.get(name) for name in ("id", "rev", "sha256")},
        is_latest=bool(saved) and saved["rev"] == saved["latest"],
        warnings=(
            *(ignored(saved["name"], saved["rev"], unread) if unread else ()),
            *values.warnings,
        ),
        unfit=unfit,
    )


@contextlib.contextmanager
def refused_as(unfit: HandlerError | None) -> Iterator[None]:
    """Refuse with why the document is `unfit`, when it is, and not with what comes of that."""
    try:
        yield
    except HandlerError:
        if unfit is not None:
            raise unfit from None
        raise


def _has_shape(document: PipelineDocument) -> bool:
    """Whether each step is of an op toft has and takes no fewer inputs than that needs: so what
    the steps call can be planned, whatever else is wrong with the document."""
    ops = [(step, OPS.get(step.op)) for step in document.steps]
    return all(
        op is not None and (len(step.inputs) >= op.min_inputs or op.lake_table(step.args))
        for step, op in ops
    )


def _stood_in(document: PipelineDocument, given: Mapping[str, Any]) -> dict[str, Any]:
    """`given`, with a value for each variable and each bind that has none: only a run gives those,
    and what features it needs, none of them says. A bind that has one in another step has that."""
    held = {name: [value] for name, value in document.names.constants.items()}
    held |= source_binds(document.steps)
    stands = {
        name: next((value for value in values if value is not None), _STANDS_IN)
        for name, values in held.items()
        if None in values
    }
    return {**stands, **given}


def _renamed(name: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "PIPELINE_RENAMED",
        f"the pipeline that was saved or loaded here is no longer called `{name}`: another "
        "one is, and it was not run",
        f"See what there is: toft pipeline list. For the one called `{name}` now: "
        f"toft.pipeline.load({name!r}).",
    )


@dataclass(frozen=True)
class _Values:
    """The values of a run: of its `variables`, and those given for `binds` of its sources, with
    the day of each date word (see `Asked`)."""

    variables: dict[str, Any]
    binds: dict[str, Any]
    dates: tuple[Dated, ...]
    warnings: list[Issue]


def _values(
    document: PipelineDocument, given: Mapping[str, Any], today: date, dry_run: bool
) -> _Values:
    """Each variable's value, the one given, else the document's own, and the values given for
    binds of the document's sources. A variable or a bind that has neither is refused, as a
    comparison with null is never true: the run would keep no rows, and say nothing. A slice's
    variable that is not given has its value once its step has run."""
    names, held = document.names, source_binds(document.steps)
    kinds = names.kinds
    for place, name in enumerate(given, 1):
        if name in names.tables:
            raise _no_table_given(name)
        if name not in kinds and name not in held:
            raise _unknown(place, name, sorted(kinds), sorted(held))
    constants, given, dates = _with_days(document, given, today)
    for name, value in given.items():
        if name in kinds:
            _refuse_kind(name, value, kinds[name])
        else:
            _refuse_unbound(name, value)
    known = {**constants, **{name: value for name, value in given.items() if name in kinds}}
    variables = {name: known[name] for name in kinds if name in known}
    missing = [name for name, value in variables.items() if value is None and name not in given]
    unbound = [name for name in held if None in held[name] and name not in given]
    if missing or unbound:
        raise _not_given(missing, unbound, dry_run)
    warnings = [_null(name) for name in kinds if name in given and given[name] is None]
    warnings += [_null_in(name) for name, v in variables.items() if _has_null(kinds[name], v)]
    warnings += [_null_bind(name) for name in held if name in given and given[name] is None]
    binds = {name: given[name] for name in held if name in given}
    return _Values(variables, binds, dates, warnings)


def dates_of(
    document: PipelineDocument, given: Mapping[str, Any], today: date
) -> tuple[list[Dated], dict[str, HandlerError]]:
    """What each date word is in a run of `document` on the day `today`, `given` these values: what
    the run has (`Asked.dates`), for who asks before it. And the refusal of each value of `given`
    that can't be read, by the name of its variable or its bind. What else is wrong, the run
    refuses."""
    wrong: dict[str, HandlerError] = {}
    for name, value in given.items():
        try:
            _with_days(document, {name: value}, today)
        except HandlerError as exc:
            if exc.param is None:  # the document's own value is
                raise
            wrong[name] = exc
    read = {name: value for name, value in given.items() if name not in wrong}
    return [one for one in _with_days(document, read, today)[2] if one.name not in wrong], wrong


def _with_days(
    document: PipelineDocument, given: Mapping[str, Any], today: date
) -> tuple[dict[str, Any], dict[str, Any], tuple[Dated, ...]]:
    """The values of the document's constants, and those `given` for its variables and its sources'
    binds, each as what its value in the document is, with the day of each date word; and what those
    are. A bind's own value keeps its word: the step it is of has its day (`_resolved`)."""
    constants, held = dict(document.names.constants), source_binds(document.steps)
    kinds, out, own = document.names.kinds, dict(given), document.names.constants
    dates: dict[str, list[Dated]] = {}
    for name, value in own.items():
        constants[name], dates[name] = own_days(name, value, today)
    for name, values in held.items():
        dates[name] = own_days(name, values, today)[1]
    for name in given:
        with about_param("vars"):
            if name in kinds:
                out[name] = value = _said(name, given[name], own.get(name))
                dates[name] = []
                if (kinds[name] is VariableKind.LIST) is isinstance(value, list | tuple):
                    its = own.get(name)  # none for a slice's
                    owns = its if isinstance(its, list | tuple) else (its,)
                    cut = name not in own
                    out[name], dates[name] = given_days(name, value, owns, today, cut=cut)
            elif name in held:
                value = _said(name, given[name], None, held[name])
                out[name], dates[name] = given_days(name, value, held[name], today, "bind")
    found = [dated for name in (*kinds, *held) for dated in dates.get(name, ())]
    return constants, out, tuple(dict.fromkeys([*found, *file_days(document.steps, today)]))


def _unknown(place: int, name: str, known: Sequence[str], binds: Sequence[str]) -> HandlerError:
    hint = "The pipeline has no variables: `vars` in its document declares them."
    if known or binds:
        ones = [f"The pipeline's variables are {_listed(known)}."] if known else []
        ones += [f"The binds of its sources are {_listed(binds)}."] if binds else []
        hint = f"{did_you_mean(name, [*known, *binds])} {' '.join(ones)}".lstrip()
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "UNKNOWN_VARIABLE",
        f"variable {place} of those given is none of the pipeline's",
        hint,
    )


def _no_table_given(name: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_VARIABLE",
        f"`{name}` is a temporary table of the pipeline, and a run is given values, not rows",
        "Leave it out: its slice makes it. A slice of one column makes a variable, which a run "
        "may give a value.",
    )


def _said(name: str, value: Any, own: Any, bound: Sequence[Any] | None = None) -> Any:
    """`value`, given for a variable, as what its value in the document is: `own`, one value or a
    list (see `values.said`). For a bind, `bound` has its value in each step."""
    many = isinstance(own, list | tuple)
    if isinstance(value, list | tuple) is not many:
        return value  # refused by its kind
    owns = own if many else bound if bound is not None else (own,)
    try:
        return [said(one, owns) for one in value] if many else said(value, owns)
    except ValueError as exc:
        if any(isinstance(one, bool) for one in owns):
            holds = "holds true and false" if many else "is true or false"
            fix = "Give true or false."
        else:
            holds = "holds numbers" if many else "is a number"
            fix = "Give a number, such as 2.5 or -3, of at most 38 digits."
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_VARIABLE",
            f"the {'variable' if bound is None else 'bind'} `{name}` {holds} in the document, and "
            f"was given {exc}",
            f"{fix} It takes any text once its value in the document is text or null.",
        ) from None


def _refuse_unbound(name: str, value: Any) -> None:
    """Refuse what no source's operation takes for a bind."""
    if isinstance(value, _BOUND) and not (isinstance(value, float) and not math.isfinite(value)):
        return
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_VARIABLE",
        f"the bind `{name}` takes text, a number, true, false or null, and was given another value",
        "Give a date or a decimal as text and convert it in the query, such as "
        f"to_date(:{name}, 'YYYY-MM-DD') on Oracle, cast(%({name})s as date) on PostgreSQL or "
        f"cast(${name} as date) over the lakes.",
    )


def _refuse_kind(name: str, value: Any, kind: VariableKind) -> None:
    """Refuse a list for a variable of one value, one value for a list, and what is neither."""
    many = isinstance(value, list | tuple)
    each = value if many else (value,)
    if kind is VariableKind.LIST and not many:
        what = "takes a list, and was given one value"
        hint = f"Give it a list of its own: --var '{name}=[\"a\",\"b\"]', or {name}=['a', 'b']."
        if isinstance(value, str) and value.lstrip().startswith("["):
            hint += " A list on the command line is JSON: write 2.5 and not 2.50, 1000 and not 1e3."
    elif kind is VariableKind.SCALAR and many:
        what = "takes one value, and was given a list"
        hint = (
            f"Give it one value. For text that reads as JSON, put it in quotes: "
            f"--var '{name}=\"[1,2]\"'. A list needs a variable whose value in the document is one."
        )
    elif not all(isinstance(one, ONE_VALUE) for one in each):
        what = "was given what is no value of a variable"
        hint = "Give it text, a number, true, false, null, a date or a time."
    elif many and list_column(value) is None:
        what, hint = "was given values that are not of one type", OF_ONE_TYPE
    else:
        return
    raise HandlerError(
        ErrorCategory.INVALID_INPUT, "INVALID_VARIABLE", f"the variable `{name}` {what}", hint
    )


def _not_given(variables: Sequence[str], binds: Sequence[str], dry_run: bool) -> HandlerError:
    missing = [*variables, *binds]
    several = len(missing) > 1
    what = " and the ".join(
        f"{kind}{'s' * (len(names) > 1)} {_listed(names)}"
        for kind, names in (("variable", variables), ("bind", binds))
        if names
    )
    named = " ".join(f"--var {name}=VALUE" for name in missing[:3])
    call = f"p.run({missing[0]}=...)"
    if dry_run:
        call = f"p.dry_run(vars={{'{missing[0]}': ...}})"
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "VARIABLE_NOT_GIVEN",
        f"the {what} {'have' if several else 'has'} no value "
        "in the document, and the run gives none",
        f"Give {'each' if several else 'it'} a value: {named}, or {call}. A comparison with null "
        "is never true, so a run without one could keep no rows; --var NAME=null says that null "
        "is meant.",
    )


def _null(name: str) -> Issue:
    return Issue(
        "NULL_VARIABLE",
        f"the variable `{name}` is null in this run",
        f"A comparison with null is never true, so a filter on it keeps no rows. Test for it in "
        f"the expression (is_null(:{name}) or ...), or give it a value.",
    )


def _has_null(kind: VariableKind, value: Any) -> bool:
    return kind is VariableKind.LIST and any(one is None for one in value)


def _null_in(name: str) -> Issue:
    return Issue(
        "NULL_VARIABLE",
        f"the list `{name}` has a null in it in this run",
        f"`not in :{name}` is never true then, so a filter with it keeps no rows. Leave the null "
        "out of the list; `in` finds the same rows without it.",
    )


def _null_bind(name: str) -> Issue:
    return Issue(
        "NULL_VARIABLE",
        f"the bind `{name}` is null in this run",
        "A comparison with null is never true, so a query that compares with it gives no rows. "
        "Test for null in the query, or give it a value.",
    )


def _listed(names: Sequence[str], most: int = 10) -> str:
    more = len(names) - most
    shown = [f"`{name}`" for name in names[:most]]
    return ", ".join([*shown, *([f"{more} more"] if more > 0 else [])])


# -- whether it can run ----------------------------------------------------------------------


def ready(run: Asked, ask: Ask) -> Ready:
    """The steps and the lookups of a document that this toft can run (see the module)."""
    document = run.document
    steps = tuple(_runnable(step, document.names) for step in document.order())
    steps = _at_one(tuple(_resolved(step, run, ask) for step in steps), run, ask)
    lookups: dict[str, Any] = {}
    for step in steps:
        for _, text in expressions(step.op, step.step.args):
            for name in parse(text, lookups=True).lookups:
                if name not in lookups:
                    lookups[name] = _lookup(step, name, ask)
    return Ready(asked=run, steps=steps, lookups=lookups)


def _runnable(step: Step, names: Names) -> Runnable:
    op = OPS[step.op]
    made = Runnable(step, op, step.read, tables=step.tables(names.by_word))
    if not op.can_run:
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "STEP_NOT_RUNNABLE",
            f"{made.name}: this toft can save a pipeline with a `{op.kind}` step like it, and "
            "not run it yet",
            "Run a pipeline without it, or a newer toft.",
        )
    return made


def _resolved(step: Runnable, run: Asked, ask: Ask) -> Runnable:
    """The step with what main knows of its call: the values this run gives its binds, and what
    its op has to ask."""
    op, known = step.op, {}
    step = dataclasses.replace(step, args=on_day(op, step.args, run.today))
    binds: dict[str, Any] = {}
    if op.binds is not None:
        held = getattr(step.args, op.binds)
        own = {name: own_days(name, value, run.today)[0] for name, value in held.items()}
        binds = {name: run.binds.get(name, value) for name, value in own.items()}
        known[op.binds] = binds
    if op.resolve is not None:
        saved = None if run.rev is None else SavedStep(run.document.name, step.id)
        try:
            known.update(op.resolve(step.args, binds, saved, ask))
        except HandlerError as exc:
            raise _of(step, exc, exc.hint) from None
    return dataclasses.replace(step, known=known)


def _at_one(steps: Sequence[Runnable], run: Asked, ask: Ask) -> tuple[Runnable, ...]:
    """The steps, with one version for each lake table that several of them read: the newest now,
    whatever is written to it before the last of them. A step that names a version reads that, and
    one after a write of the run's own reads what that wrote, which no plan can number (a dry
    run writes nothing, so there it reads what the others do). A table whose version can't be told
    has none here: the read of it says what is wrong."""
    readers: dict[str, list[str]] = {}
    written: set[str] = set()
    for step in steps:
        if step.names_no_version and (table := str(step.read_table)) not in written:
            readers.setdefault(table, []).append(step.id)
        if step.lake_table is not None and not run.dry_run:
            written.add(step.lake_table)
    shared = [table for table, ids in readers.items() if len(ids) > 1]
    if not shared:
        return tuple(steps)
    told = ask("dataset.newest", tables=shared)["tables"]
    versions = {id_: one["version"] for one in told for id_ in readers[one["table"]]}
    return tuple(dataclasses.replace(step, version=versions.get(step.id)) for step in steps)


def _lookup(step: Runnable, name: str, ask: Ask) -> Any:
    """A lookup's value, for a step whose expression reads it."""
    try:
        value = ask("lookups.get", name=name)["value"]
    except HandlerError as exc:
        raise _of(step, exc, exc.hint) from None
    if value is None or not isinstance(value, str | bool | int | float):
        kind = "null" if value is None else "a list" if isinstance(value, list) else "an object"
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "LOOKUP_NOT_ONE_VALUE",
            f"{step.name}: the lookup `{name}` is {kind}, and an expression reads one value",
            f"Keep one text, number, true or false under a name: toft lookups set {name} VALUE. "
            "Or write the values in the expression.",
        )
    return value


def _of(step: Runnable, exc: HandlerError, hint: str | None) -> HandlerError:
    return HandlerError(exc.category, exc.code, f"{step.name}: {exc.message}", hint)


def lake_tables(document: PipelineDocument) -> dict[str, str]:
    """The lake table each write step of a document writes, by the step's id."""
    steps = [Runnable(s, OPS[s.op], s.read) for s in document.order()]
    return {step.id: step.lake_table for step in steps if step.lake_table is not None}


# -- what it calls ---------------------------------------------------------------------------


def plan_steps(run: Ready, planner: Planner) -> None:
    """Name each call the run makes: every source's and every write's, with the level its rows
    will have, and the link of each lake table to the run (a job's are made by what is told of its
    end, `pipeline.record_run`). What refuses one of them refuses the run here, before it reads a
    row or writes one.

    A dry run is for finding all that is wrong, so it takes no such refusal for its answer: the
    call is named all the same, and its step says what is wrong when it comes. It reads each
    source as a real run does, so what that needs is planned too. A plan for the features alone
    (`Planner.features_only`) takes no refusal either."""
    reading = planner.reading()
    made: dict[str, StepFile] = {}  # by what the steps after it call it (`Runnable.output`)
    sliced: dict[str, StepFile] = {}  # the slices that are variables, by their names
    tables: dict[str, Runnable] = {}  # each lake table written so far, with its step
    for step in run.steps:
        if not run.runs(step):
            continue
        inputs = read_by(step, made, sliced)
        level = None
        if step.op.call is not None or step.reads_lake:
            rows = inputs[0] if step.op.kind is OpKind.WRITE else None
            call = step.call(run.asked, rows)
            try:
                level = (planner if rows else reading).child(call.operation, **call.params)
            except HandlerError as exc:
                refusal = _step_refused(step, exc, rows, call, tables)
                if planner.features_only:
                    planner.goes_on(refusal)
                elif not run.asked.dry_run:
                    raise refusal from None
        if step.lake_table is not None:
            tables.setdefault(step.lake_table, step)
        keep_rows(step, step.rows(inputs, level), made, sliced)
    for table in () if run.is_job else tables:
        planner.defer("artifacts.link", **produced_by(table, planner.run_id))


def read_by[T](step: Runnable, made: Mapping[str, T], sliced: Mapping[str, T]) -> list[T]:
    """All that a step reads of what the steps before it made: its inputs, in their order, and then
    the temporary tables and the slices' variables it names, which its level and its files come
    from as well. A variable that this run was given a value for was cut from nothing."""
    beside = [made[name] for name in step.tables if name not in step.step.inputs]
    beside += [sliced[name] for name in step.step.variables if name in sliced]
    return [*(made[name] for name in step.step.inputs), *beside]


def keep_rows[T](step: Runnable, rows: T, made: dict[str, T], sliced: dict[str, T]) -> None:
    """Keep what a step made for the steps after it (`read_by`)."""
    if step.variable is not None:
        sliced[step.variable] = rows
    else:
        made[step.output] = rows


def _step_refused(
    step: Runnable,
    exc: HandlerError,
    rows: StepFile | None,
    call: Call,
    tables: Mapping[str, Runnable],
) -> HandlerError:
    writer = tables.get(call.params.get("table", "").partition("@")[0])  # `sales.orders@3`
    if exc.code in _NO_TABLE and rows is None and writer is not None:
        hint = (
            f"{writer.name} writes that table, and a run is planned before any step of it "
            f"writes. Take that step's rows instead: they are what it is given (`inputs`: "
            f"[{writer.id!r}])."
        )
        return _of(step, exc, hint)
    return _of(step, exc, report.child_hint(Issue.from_error(exc), rows))


def produced_by(table: str, run_id: str) -> dict[str, str]:
    """The link that says which run a lake table's rows come from, as `artifacts.link` takes
    it."""
    return {
        "source": table,
        "source_type": LAKE_TABLE,
        "type": "produced_by",
        "target": f"run:{run_id}",
    }
