"""Handlers of the dataset plugin: lake tables written, read and inspected.

They run in main when called from main, so a notebook reads and writes a lake without a
worker start (ADR 0004). `write` and the fetch verbs run in a runtime too, as a job's planned
child (`child_in_runtime`): there `plan()` asked main where the table is (`refs.locate`), and
the handler asks again with the same params, answered from the ticket. One function makes
both sets of calls (`refs.Locator`), so they always match. Rows travel only as the call's value;
reports, metrics and errors carry names, versions and counts.
"""

from __future__ import annotations

import contextlib
import dataclasses
from collections.abc import Iterable, Iterator, Mapping
from typing import TYPE_CHECKING, Any

from toft.contracts import Issue
from toft.core.classification import Classification, check_classification
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import FetchHandler, Handler, HandlerContext, Outcome, Request
from toft.dispatch.fetch import Ask
from toft.dispatch.values import temp_scope
from toft_dataset import refs
from toft_dataset.params import HistoryParams, RowsParams, TableParams, WriteParams

if TYPE_CHECKING:
    import pyarrow as pa

    from toft.dispatch import Planner

# A value's level is its producer's: an operation that writes its rows says so (fetch_all's
# to= passes `classification`); a value from the top level is internal.
VALUE_LEVEL = Classification.INTERNAL


def delta_engine() -> Any:
    """The Delta engine, imported when a call runs (it imports deltalake)."""
    from toft_dataset.types.delta import tables

    return tables


class Asking:
    """`refs.Locator` where a handler runs: its own child dispatch (in a job, answered from the
    ticket, the path too)."""

    def __init__(self, context: HandlerContext) -> None:
        self._context = context

    def __call__(self, operation: str, /, **params: Any) -> Mapping[str, Any]:
        return self._context.dispatch(operation, **params).report

    def path(self, scope: str, relative: str = "", *, write: bool = False) -> ScopedPath:
        found = self._context.dispatch("storage.path", scope=scope, relative=relative, write=write)
        return found.value


class Planning:
    """`refs.Locator` while planning: `planner.ask`, and `planner.path` for the path."""

    def __init__(self, planner: Planner) -> None:
        self._planner = planner

    def __call__(self, operation: str, /, **params: Any) -> Mapping[str, Any]:
        return self._planner.ask(operation, **params)

    def path(self, scope: str, relative: str = "", *, write: bool = False) -> ScopedPath:
        return self._planner.path(scope, relative, write=write)


class DatasetHandler(Handler):
    """A dataset operation. Each one runs in main (ADR 0004): `runs_in` stays "main"."""

    module = "dataset"
    safety_tier = "S0"


class Write(DatasetHandler):
    """Write rows to a lake table: append them, or overwrite the table; the first write makes it.

    The rows are the call's value: a pyarrow.Table (or RecordBatch) from Python, or a
    pyarrow.RecordBatchReader from an operation that writes what it reads (fetch_all's to=).
    Each write makes a new version and keeps the old ones readable (alias.table@N).
    `dry_run=True` checks the table and the columns and counts the rows, and writes nothing.
    Rows above the lake's level are refused unless `allow_classification` allows them. From
    the CLI, write with a fetch: `toft dataset fetch-all sales.raw --to sales.orders`.

    The report's `created` means the write registered a new lake_table artifact (none was
    active under alias.table), not that the folder is new: after a lake's alias changes, its
    tables' first writes say created.
    """

    name = "dataset.write"
    params_cls = WriteParams
    safety_tier = "S1"
    child_in_runtime = True  # fetch_all(to=)'s write, inside the job (ADR 0004)
    value_required = (
        "Write from Python with the rows as the value: s.dataset.write('sales.orders', "
        "value=table). From the CLI, write a fetch's rows: toft dataset fetch-all sales.raw "
        "--to sales.orders (every module's fetch-all takes --to alias.table)."
    )
    history_keys = ("table", "version", "rows", "mode", "created", "dry_run")

    @classmethod
    def plan(cls, params: WriteParams, planner: Planner) -> None:
        """As a job's child: the table's lake and level, its write path (a read path in a
        dry run), and for a new table its registration, deferred until the job is done."""
        _no_real_write_in_a_dry_run(params, planner)
        ref = _target(params)
        ask = Planning(planner)
        found = refs.locate(ask, ref, write=not (planner.dry_run or params.dry_run))
        _allowed_level(params, found)  # before a runtime starts or a row is read
        # a write that is a dry run itself registers nothing, so it plans no register
        if refs.artifact_id(ask, ref) is None and not params.dry_run:
            planner.defer("artifacts.register", **_registration(found))

    def on_handle(self, request: Request) -> Outcome:
        p: WriteParams = request.params
        ref = _target(p)
        ask = Asking(self.context)
        found = refs.locate(ask, ref, write=not p.dry_run)
        artifact = refs.artifact_id(ask, ref)
        delta = delta_engine()
        data = delta.arrow_value(request.value)
        _validate_columns(ref, data)
        override = _allowed_level(p, found)
        batch_rows = self.context.config.write_batch_rows
        left: tuple[Issue, ...] = ()
        if p.dry_run:
            with _scratch(self.context, request) as scratch:
                done = delta.dry_run(
                    found, data, mode=p.mode, batch_rows=batch_rows, scratch=scratch.folder
                )
            left = scratch.left
        else:
            done = delta.write(
                found, data, mode=p.mode, run_id=request.run_id, batch_rows=batch_rows
            )
        outcome = self._written(p, found, done, artifact, override)
        return dataclasses.replace(outcome, warnings=(*outcome.warnings, *left))

    def _written(
        self,
        p: WriteParams,
        found: refs.Located,
        done: Any,
        artifact: str | None,
        override: dict[str, str] | None,
    ) -> Outcome:
        """A write that went through (or a dry run): a new table is registered, unless it
        was a dry run (in a job, by the register main applies once it is done)."""
        created = artifact is None
        touched = (artifact,) if artifact is not None and not p.dry_run else ()
        if created and not p.dry_run:
            made = self.context.dispatch("artifacts.register", **_registration(found)).report
            if "id" in made:  # in main; a job's register is applied, and listed, by main
                touched = (str(made["id"]),)
        report: dict[str, Any] = {
            "table": found.ref.name,
            "version": done.version,
            "rows": done.rows,
            "mode": p.mode,
            "created": created,
            "dry_run": p.dry_run,
        }
        if override is not None:
            report["classification_override"] = override
        cut = done.truncated
        return Outcome(
            report=report,
            warnings=(_truncated_warning(found.ref, cut),) if cut else (),
            metrics={"rows": done.rows, "batches": done.batches},
            artifacts=touched,  # what `@last` finds
        )


@dataclasses.dataclass
class _Scratch:
    """A folder of the call's own, and what storage said as it threw it away: a scope it
    could not remove yet (`TEMP_NOT_REMOVED`, with its fix) is the dry run's warning."""

    folder: ScopedPath
    left: tuple[Issue, ...] = ()


@contextlib.contextmanager
def _scratch(context: HandlerContext, request: Request) -> Iterator[_Scratch]:
    """A folder of the call's own to try a write on an empty copy of the table: in a job,
    the call's temp scope (gone with the call); in main, a temp scope made for it and
    discarded after."""
    planned = request.planned
    if planned is not None and planned.temp is not None:
        yield _Scratch(temp_scope(planned.temp, writable=True))
        return
    made = context.dispatch(
        "storage.temp_create",
        purpose=f"{request.operation} dry run {request.run_id}",
        session=context.dispatcher.session_id,
    )
    scratch = _Scratch(made.value)
    try:
        yield scratch
    finally:
        gone = context.dispatch("storage.temp_discard", scope=made.report["scope"], check=False)
        scratch.left = (*gone.errors, *gone.warnings)


def _registration(found: refs.Located) -> dict[str, Any]:
    """A new table's `artifacts.register` params, as `plan()` defers them and the handler
    asks: named alias.table, and tagged with its lake's scope id (`refs.lake_tag`)."""
    return {
        "type": refs.ARTIFACT_TYPE,
        "name": found.ref.name,
        "tags": [refs.lake_tag(found.lake_id)],
    }


def _truncated_warning(ref: refs.TableRef, cut: Mapping[str, int]) -> Issue:
    """TIMESTAMP_TRUNCATED: Delta keeps timestamps to the microsecond, so a write cuts what
    is below it, the one change it makes to a value; each column and how many values."""
    counts = ", ".join(f"{n} value{'s' * (n != 1)} of {column}" for column, n in cut.items())
    return Issue(
        "TIMESTAMP_TRUNCATED",
        f"{ref.name} keeps timestamps to the microsecond, so the sub-microsecond part was cut "
        f"from {counts}",
        "Nothing to do if microseconds are enough; to keep the nanoseconds, write them as an "
        "integer column of their own as well.",
    )


def _allowed_level(params: WriteParams, found: refs.Located) -> dict[str, str] | None:
    """The rows' level (their producer's, else a top-level value's) against the lake's:
    CLASSIFICATION_BLOCKED, whose hint starts with what set the rows' level, or the
    override `allow_classification` records."""
    level = params.classification or VALUE_LEVEL
    try:
        return check_classification(
            level, found.level, params.allow_classification, scope=found.scope
        )
    except HandlerError as exc:
        why = f"The rows are {level} because of {_origin(params)}. "
        raise HandlerError(exc.category, exc.code, exc.message, why + (exc.hint or "")) from None


def _origin(params: WriteParams) -> str:
    """What set the rows' level: the producer's word for it (`level_from`), else whether a
    producer gave it at all."""
    if params.level_from is not None:
        return params.level_from
    if params.classification is not None:
        return "the operation that produced them"
    return "their source, a value passed in (internal unless its producer says)"


def _no_real_write_in_a_dry_run(params: WriteParams, planner: Planner) -> None:
    """DRY_RUN_CHILD_WRITES: a child write that is not a dry run, of a call that is one
    (explaining is not: it refuses as running would). A dry run is granted no write path, so
    without this the write would fail in the runtime, after the parent had started."""
    if planner.dry_run and not planner.explain and not params.dry_run:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "DRY_RUN_CHILD_WRITES",
            f"dataset.write of {params.table} would write, and the call it runs in is a dry run",
            "A dry run writes nothing, its children included: pass dry_run=True to "
            "dataset.write when the calling operation is a dry run (pass its own dry_run "
            "on), or run that operation without dry_run.",
        )


def _validate_columns(ref: refs.TableRef, data: pa.Table | pa.RecordBatchReader) -> None:
    """No table can hold rows with no columns, or with two columns (or two fields of a
    struct) of one name, as Delta takes `a` and `A` as one: refused here, not by Delta, whose
    error says only that the table was not written, or by a pyarrow error that names no
    column."""
    if not data.schema.names:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "NO_COLUMNS",
            f"the rows passed have no columns, so {ref.name} was not written",
            "Pass a table with at least one column.",
        )
    if repeated := _repeated(data.schema):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "DUPLICATE_COLUMNS",
            "the rows passed repeat column names, which Delta does not tell apart by case: "
            f"{'; '.join(repeated)}; {ref.name} was not written",
            "Rename or drop one of each pair, then write again.",
        )


def _repeated(fields: Iterable[pa.Field], path: str = "") -> list[str]:
    """Each name given more than once among `fields`, ignoring case, by its path, in the
    order first given (`id twice`, or `a and A` when the cases differ); then those inside
    each struct, also one in a list, map or dictionary (`s.a and s.A`)."""
    groups: dict[str, list[str]] = {}
    for field in fields:
        groups.setdefault(field.name.casefold(), []).append(path + field.name)
    said: list[str] = []
    for group in (group for group in groups.values() if len(group) > 1):
        if len(set(group)) == 1:
            times = "twice" if len(group) == 2 else f"{len(group)} times"
            said.append(f"{group[0]} {times}")
        else:
            said.append(f"{', '.join(group[:-1])} and {group[-1]}")
    for field in fields:
        said += _repeated(_struct_fields(field.type), f"{path}{field.name}.")
    return said


def _struct_fields(type_: pa.DataType) -> list[pa.Field]:
    """The fields of the struct `type_` is or holds: in a list or dictionary its values',
    in a map its items'. None for any other type."""
    import pyarrow as pa

    while not pa.types.is_struct(type_):
        if pa.types.is_map(type_):
            type_ = type_.item_type
            continue
        type_ = getattr(type_, "value_type", None)  # every list kind, and a dictionary
        if type_ is None:
            return []
    return list(type_)


def _target(params: WriteParams) -> refs.TableRef:
    """The table a write goes to; how it may write is checked first."""
    if params.mode == "merge":
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "MERGE_NOT_YET",
            "dataset.write cannot merge yet",
            "Use mode append (add the rows) or overwrite (replace the table); merge by keys "
            "is not built yet.",
        )
    if params.keys:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "KEYS_NEED_MERGE",
            f"keys name the columns a merge matches on, and mode is {params.mode}",
            "Leave out keys for append or overwrite.",
        )
    ref = refs.parse_table(params.table)
    refs.no_version(ref, "a write makes the next version itself")
    return ref


class Show(DatasetHandler):
    """Show a lake table: its version, rows, files, bytes, columns, level and artifact."""

    name = "dataset.show"
    params_cls = TableParams
    history_keys = ("table", "version", "rows")

    def on_handle(self, request: Request) -> Outcome:
        ask = Asking(self.context)
        found = refs.find_table(ask, refs.parse_table(request.params.table))
        facts = delta_engine().describe(found)
        return Outcome(
            report={
                "table": found.ref.name,
                "lake": found.ref.alias,
                "scope": found.scope,
                **facts,
                "level": str(found.level),
                "artifact_id": refs.artifact_id(ask, found.ref),
            },
        )


class History(DatasetHandler):
    """List a lake table's versions, newest first: when, the operation, rows added, the run."""

    name = "dataset.history"
    params_cls = HistoryParams
    history_keys = ("table",)
    tables = {"versions": {"version": int, "at": str, "operation": str, "rows": int, "run_id": str}}

    def on_handle(self, request: Request) -> Outcome:
        p: HistoryParams = request.params
        if p.limit < 1:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"limit {p.limit} is below 1",
                "Pass --limit 1 or more (default 50).",
            )
        ref = refs.parse_table(p.table)
        refs.no_version(ref, "history lists every version of the table")
        found = refs.find_table(Asking(self.context), ref)
        versions = delta_engine().history(found, p.limit)
        return Outcome(
            report={"table": found.ref.name, "versions": versions},
            metrics={"versions": len(versions)},
        )


class Rows(FetchHandler):
    """A lake table's rows, at its latest version or at alias.table@N."""

    module = "dataset"
    source_cls = RowsParams
    runs_in = "main"  # a notebook's read starts no worker (ADR 0004)
    child_in_runtime = True  # and a job reads a lake itself
    history_keys = ("table", "version")

    def __init__(self) -> None:
        super().__init__()
        self._read: dict[str, Any] = {}  # the table and version read, for the report
        self._level: Classification | None = None  # the table's lake's, once it is found

    @classmethod
    def plan(cls, params: RowsParams, planner: Planner) -> None:
        refs.find_table(Planning(planner), refs.parse_table(params.table))
        super().plan(params, planner)

    def batches(self, params: RowsParams, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        self._read, self._level = {}, None
        found = refs.find_table(Asking(context), refs.parse_table(params.table))
        self._level = found.level
        version, batches = delta_engine().read_batches(found, context.config.fetch_size)
        self._read = {"table": found.ref.name, "version": version}
        yield from batches

    def source_report(self) -> Mapping[str, Any]:
        return dict(self._read)

    def source_classification(self, params: RowsParams) -> Classification | None:
        return self._level  # the lake's effective level

    @classmethod
    def planned_classification(cls, params: RowsParams, ask: Ask) -> Classification:
        """The lake's level, from the calls plan() makes anyway."""
        return refs.lake_of(ask, refs.parse_table(params.table)).level

    @classmethod
    def classification_origin(cls, params: RowsParams, ask: Ask) -> str:
        alias = refs.parse_table(params.table).alias
        return f"lake {alias}, where they are read from"


HANDLERS: tuple[type[Handler], ...] = (Write, Show, History, *Rows.verbs())
