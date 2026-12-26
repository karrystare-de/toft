"""What the runner's tests run: a pipeline as a chain of steps, ops made up for them, and the
module `probe`, whose operations see what a step's child call sees.

`raw` is an SQL step with any text of the test's, as the `sql` step will take the owner's;
`stack` puts its inputs under one another. `numbers` is a source that can't be told to stop
early, `far` the same one in a runtime (module `distant`), which makes a run a job, `look` a write
that keeps what it finds in the run's temp scope, and `half` one that writes half of its rows, and
may fail once they are committed."""

from __future__ import annotations

import datetime as dt
import functools
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

import pyarrow as pa
import pyarrow.parquet as pq

from toft.contracts import ExecutionResult, Issue, Status
from toft.core.classification import Classification
from toft.core.dsl import Compiled
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import FetchConfig, FetchHandler, Handler, HandlerContext, ModuleSpec, Outcome
from toft.dispatch.handler import Request
from toft.dispatch.values import shared_file
from toft.session import Session
from toft_pipeline.ops import Call, Input, Op, OpKind

DAY = dt.date(2026, 3, 1)


def orders(n: int, note: str = "x", start: int = 0) -> pa.Table:
    """Orders `start` to `start + n - 1`: each one's amount is its id."""
    ids = range(start, start + n)
    return pa.table(
        {
            "id": pa.array(ids, pa.int64()),
            "amount": pa.array([float(i) for i in ids], pa.float64()),
            "day": pa.array([DAY + dt.timedelta(days=i % 28) for i in ids], pa.date32()),
            "note": pa.array([note] * n, pa.string()),
        }
    )


def chain(
    *steps: Any, vars: Mapping[str, Any] | None = None, name: str = "p", version: int = 1
) -> dict[str, Any]:
    """A document whose steps, each `(op, args)` or a whole step, take the one before them,
    unless they say what they take. A step without an id is `s` and its place. `version` 2 has
    date words."""
    made: list[dict[str, Any]] = []
    for n, given in enumerate(steps, 1):
        step = dict(given) if isinstance(given, Mapping) else {"op": given[0], "args": given[1]}
        step.setdefault("id", f"s{n}")
        if "inputs" not in step:
            starts = step["op"] in ("lake", "numbers", "far")
            step["inputs"] = [] if starts or not made else [made[-1]["id"]]
        made.append(step)
    return {"schema_version": version, "name": name, "vars": dict(vars or {}), "steps": made}


def run(
    s: Session, *steps: Any, dry_run: bool = False, vars: Mapping[str, Any] = {}, **more: Any
) -> ExecutionResult:
    """Run `chain(*steps)`, a dry run as it is and a real one once it is saved, by its name. The
    run is given `vars`, which the document only names (a list's by an empty one), and all of
    `more`."""
    lists = {name: [] for name, value in vars.items() if isinstance(value, list)}
    document = chain(*steps, vars={**dict.fromkeys(vars), **lists})
    if dry_run:
        return s.dispatch("pipeline.run", document=document, dry_run=True, vars=vars, **more)
    saved = s.dispatch("pipeline.save", document=document)
    if not saved.ok:
        return saved
    return s.dispatch("pipeline.run", name=document["name"], vars=vars, **more)


def run_over(s: Session, table: pa.Table | Sequence[pa.Table], *steps: Any) -> pa.Table:
    """The rows the last of `steps` has in a run whose source gives `table`: its step's file,
    as whatever writes them to a lake reads it. Several tables are a source each, `t1`, `t2`,
    and the first step takes them all, in that order."""
    Numbers.held = (table,) if isinstance(table, pa.Table) else tuple(table)
    sources = [
        {"id": f"t{n}", "op": "numbers", "args": {"n": n}, "inputs": []}
        for n in range(1, len(Numbers.held) + 1)
    ]
    first = {"id": "over", "inputs": [source["id"] for source in sources]}
    op, args = steps[0]
    try:
        over = {**first, "op": op, "args": args}
        run(s, *sources, over, *steps[1:], ("look", {})).raise_for_error()
    finally:
        Numbers.held = ()
    return Look.seen[-1].table


def ids(s: Session, table: str) -> list[int]:
    """The ids of a lake table's rows, in the order they are read."""
    read = s.dispatch("dataset.fetch_all", table=table).raise_for_error()
    return read.value.column("id").to_pylist()


def version_id(s: Session, table: str) -> str:
    """What tells a lake table's newest version, or the one named (`@N`), from any other."""
    report = s.dispatch("dataset.newest", tables=[table]).raise_for_error().report
    return report["tables"][0]["version_id"]


def lake_files(s: Session, scope: str = "work/sales") -> dict[str, tuple[int, int]]:
    """Every file in a lake, with its size and when it was last changed."""
    path = s.dispatch("storage.path", scope=scope).raise_for_error().report["path"]
    found = (p for p in Path(path).rglob("*") if p.is_file())
    return {str(p): (p.stat().st_size, p.stat().st_mtime_ns) for p in sorted(found)}


def temp_scopes(s: Session) -> list[Any]:
    return list(s.dispatch("storage.list", kind="temp").raise_for_error().report["scopes"])


# -- the module `probe` -----------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class NumberParams(Params):
    n: int
    level: Classification | None = None
    fault: str | None = field(default=None, metadata={"help": "What to break after a batch."})


class Numbers(FetchHandler):
    """The numbers from 0, ten a batch, however few are asked for; or, when a test gives it
    `held`, the rows of the `n`th table."""

    module = "probe"
    source_cls = NumberParams
    runs_in = "main"
    child_in_runtime = True
    given: ClassVar[list[int]] = []  # the rows of each batch
    closed: ClassVar[list[bool]] = []
    held: ClassVar[tuple[pa.Table, ...]] = ()
    turned_out: ClassVar[Classification | None] = None  # their level, when no plan knew it

    def batches(self, params: NumberParams, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        if self.held:
            table = self.held[params.n - 1]
            # the empty batch is made only when it is needed: a type may have none
            empty = functools.partial(pa.RecordBatch.from_pylist, [], table.schema)
            yield from table.to_batches() or [empty()]
            return
        try:
            for start in range(0, max(params.n, 1), 10):
                rows = orders(min(10, params.n - start), start=start)
                self.given.append(rows.num_rows)
                yield from rows.to_batches() or [pa.RecordBatch.from_pylist([], rows.schema)]
                if params.fault == "expected":
                    raise HandlerError(ErrorCategory.EXTERNAL, "SOURCE_BROKE", "it broke", "Retry.")
                if params.fault == "bug":
                    raise RuntimeError("MARKER-VALUE")
        finally:
            self.closed.append(True)

    def source_classification(self, params: NumberParams) -> Classification | None:
        return self.turned_out or params.level

    @classmethod
    def planned_classification(cls, params: NumberParams, ask: Any) -> Classification | None:
        return params.level


class Far(Numbers):
    """`Numbers`, which only a runtime reads."""

    module = "distant"
    runs_in = "runtime"
    child_in_runtime = False


@dataclass(frozen=True, kw_only=True)
class LookParams(Params):
    dry_run: bool = False
    parquet: str | None = field(default=None, metadata={"internal": True})
    classification: Classification | None = field(default=None, metadata={"internal": True})
    level_from: str | None = field(default=None, metadata={"internal": True})


@dataclass(frozen=True)
class Seen:
    """What `probe.look` was given, and what its caller's temp scope held then."""

    params: LookParams
    folder: Path
    files: dict[str, int]
    table: pa.Table

    @property
    def rows(self) -> list[dict[str, Any]]:
        return self.table.to_pylist()


class Look(Handler):
    """Keep what a write step sees. It writes nothing."""

    name = "probe.look"
    module = "probe"
    safety_tier = "S1"
    params_cls = LookParams
    child_in_runtime = True
    seen: ClassVar[list[Seen]] = []
    act: ClassVar[Callable[[Path], None] | None] = None  # done there before it returns

    def on_handle(self, request: Request) -> Outcome:
        p: LookParams = request.params
        file = shared_file(self.context, request, str(p.parquet))
        folder = Path(file.os_path_to_read()).parent
        with pq.ParquetFile(folder / file.name) as rows:
            held = rows.read()
        files = {f.name: f.stat().st_size for f in folder.iterdir() if f.is_file()}
        self.seen.append(Seen(p, folder, files, held))
        act = type(self).act
        if act is not None:
            act(folder)
        return Outcome(report={"table": "probe", "version": 0, "rows": held.num_rows})


@dataclass(frozen=True, kw_only=True)
class HalfParams(LookParams):
    fails: bool = False


class Half(Handler):
    """A write that says it wrote half of its rows, as version 4 of `sales.half`. With `fails`
    it answers as `dataset.write` does when something after its commit failed: partial, with
    what it wrote and the error."""

    name = "probe.half"
    module = "probe"
    safety_tier = "S1"
    params_cls = HalfParams
    child_in_runtime = True

    def on_handle(self, request: Request) -> Outcome:
        p: HalfParams = request.params
        file = shared_file(self.context, request, str(p.parquet))
        rows = pq.read_metadata(file.os_path_to_read()).num_rows // 2
        report = {"table": "sales.half", "version": 4, "rows": rows}
        if not p.fails:
            return Outcome(report=report)
        error = Issue("REGISTER_FAILED", "it was written, and not registered", "Register it.")
        return Outcome(
            status=Status.PARTIAL, report=report, errors=(error,), artifacts=("half-artifact",)
        )


PROBE = ModuleSpec("probe", FetchConfig, (Look, Half, *Numbers.verbs()))
DISTANT = ModuleSpec("distant", FetchConfig, Far.verbs())


def forget_probes() -> None:
    for kept in (Numbers.given, Numbers.closed, Look.seen):
        kept.clear()
    Look.act = None
    Numbers.held = ()
    Numbers.turned_out = None


# -- the ops -----------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class RawArgs(Params):
    """Any SQL, with `{0}` for the first input's view."""

    sql: str


@dataclass(frozen=True, kw_only=True)
class NoArgs(Params):
    """Nothing to say."""


@dataclass(frozen=True, kw_only=True)
class NumbersArgs(Params):
    """How many numbers, at which level."""

    read: ClassVar[list[int]] = []  # the `n` of each, as often as a step's args are read

    n: int
    level: str | None = None
    fault: str | None = None
    max_rows: int | None = None

    def __post_init__(self) -> None:
        NumbersArgs.read.append(self.n)


@dataclass(frozen=True, kw_only=True)
class HalfArgs(Params):
    """Whether it fails once its rows are committed."""

    fails: bool = False


def _raw(args: RawArgs, inputs: tuple[Input, ...], kinds: Any) -> Compiled:
    text = args.sql
    for n, given in enumerate(inputs):
        text = text.replace(f"{{{n}}}", given.view)
    return Compiled(text, scalars=tuple(name for name in kinds if f"${name}" in text))


def _stacked(args: NoArgs, inputs: tuple[Input, ...], kinds: Any) -> Compiled:
    return Compiled(" UNION ALL ".join(f"SELECT * FROM {given.view}" for given in inputs))


def _numbers(args: NumbersArgs, module: str = "probe") -> Call:
    given = {"n": args.n, "level": args.level, "fault": args.fault}
    if args.max_rows is not None:  # an op may give a source's own cap
        given["max_rows"] = args.max_rows
    return Call(f"{module}.fetch_all", given)


def _far(args: NumbersArgs) -> Call:
    return _numbers(args, "distant")


RUNNABLE = (
    Op("raw", OpKind.SQL, RawArgs, min_inputs=0, max_inputs=None, select=_raw),
    Op("stack", OpKind.SQL, NoArgs, max_inputs=None, select=_stacked),
    Op("numbers", OpKind.SOURCE, NumbersArgs, min_inputs=0, max_inputs=0, call=_numbers),
    Op("far", OpKind.SOURCE, NumbersArgs, min_inputs=0, max_inputs=0, call=_far, in_runtime=True),
    Op("look", OpKind.WRITE, NoArgs, call=lambda args: Call("probe.look", {})),
    Op("half", OpKind.WRITE, HalfArgs, call=lambda args: Call("probe.half", vars(args))),
    Op("later", OpKind.PYTHON, NoArgs),  # an op this toft can save and not run
)
