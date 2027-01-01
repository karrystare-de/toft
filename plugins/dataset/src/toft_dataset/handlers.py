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
import sys
from collections.abc import Collection, Iterator, Mapping, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from toft.contracts import Issue, Status
from toft.core import rules as core_rules
from toft.core.classification import (
    Classification,
    check_classification,
    strictest,
    strictest_lake,
)
from toft.core.days import DATE_NAMES, DATES, Dated
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.interrupts import say_committed
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import (
    HISTORY_TEXT_MAX,
    FetchHandler,
    Handler,
    HandlerContext,
    Outcome,
    Request,
)
from toft.dispatch.binds import told_days, validate_binds, with_days
from toft.dispatch.calls import OwnTemp, own_temp
from toft.dispatch.fetch import LAKE_TABLE, Ask, Asking
from toft.dispatch.values import shared_file
from toft.dispatch.writes import say_no_write, say_write
from toft_dataset import locking, refs
from toft_dataset.catalog import (
    NO_ENTRY,
    DatasetCatalog,
    contract_unreadable,
    key_of,
    mark_of,
    table_id,
)
from toft_dataset.params import (
    HistoryParams,
    RegisterParams,
    RowsParams,
    TableParams,
    WriteParams,
    WriteQueryParams,
    table_or_sql,
)
from toft_dataset.rulesets import (
    UNABLE,
    Tested,
    broken,
    constant_in_contract,
    contract_of,
    try_rules,
    verdict_counts,
)

if TYPE_CHECKING:
    import pyarrow as pa

    from toft.dispatch import Planner

# A value's level is its producer's: an operation that writes its rows says so (fetch_all's
# to= passes `classification`); a value from the top level is internal.
VALUE_LEVEL = Classification.INTERNAL
NOT_GRANTED = "NOT_GRANTED"  # a job's answer to an ask its plan did not make (toft.dispatch)
TRIES = 5  # how often a staged write begins with a table that changes under it each time


def delta_engine() -> Any:
    """The Delta engine, imported when a call runs (it imports deltalake)."""
    from toft_dataset.types.delta import tables

    return tables


def delta_sizes() -> Any:
    """What tells how large a table was, by its log alone (it imports no deltalake)."""
    from toft_dataset.types.delta import sizes

    return sizes


def duckdb_engine() -> Any:
    """The DuckDB engine, imported when an SQL fetch, a checked write or a merge runs (it
    imports duckdb)."""
    from toft_dataset.types.duckdb import engine

    return engine


def column_names(found: refs.Located) -> list[str]:
    """The table's columns, for a hint: none when it can't be opened, as a call that reads it says
    why."""
    try:
        return list(delta_engine().column_names(found))
    except HandlerError:
        return []


class Locating(Asking):
    """`refs.Locator` where a handler runs: its own child dispatch (in a job, answered from the
    ticket, the path too)."""

    def path(self, scope: str, relative: str = "", *, write: bool = False) -> ScopedPath:
        found = self._context.dispatch("storage.path", scope=scope, relative=relative, write=write)
        return found.value


class Reading(Locating):
    """`Locating` for an operation that only reads (`reads_only`): what it asks leaves no run
    where the call itself leaves none, so a page may ask for it."""

    def path(self, scope: str, relative: str = "", *, write: bool = False) -> ScopedPath:
        if write:
            return super().path(scope, relative, write=True)
        return self._context.dispatch("storage.read_path", scope=scope, relative=relative).value


class Planning:
    """`refs.Locator` while planning: `planner.ask`, and `planner.path` for the path."""

    def __init__(self, planner: Planner) -> None:
        self._planner = planner

    def __call__(self, operation: str, /, **params: Any) -> Mapping[str, Any]:
        return self._planner.ask(operation, **params)

    def path(self, scope: str, relative: str = "", *, write: bool = False) -> ScopedPath:
        return self._planner.path(scope, relative, write=write)


class DatasetHandler(Handler):
    """A dataset operation. It runs in main (ADR 0004) unless it says otherwise: stats, check
    and reconcile set `runs_in = "runtime"`, as main only reads, writes and queries lake
    tables and checks the contract of one it writes."""

    module = "dataset"
    safety_tier = "S0"


class Write(DatasetHandler):
    """Write rows to a lake table: append, overwrite or merge by key; the first write makes it.

    The rows are the call's value: a pyarrow.Table (or RecordBatch) from Python, or a
    pyarrow.RecordBatchReader from an operation that writes what it reads (fetch_all's to=).
    A pipeline's write step gives a Parquet file in its run's temp scope instead.
    Each write makes a new version and keeps the old ones readable (alias.table@N).
    `dry_run=True` checks the table and the columns and counts the rows, and writes nothing.
    Rows above the lake's level are refused unless `allow_classification` allows them. From
    the CLI, write with a fetch: `toft dataset fetch-all sales.raw --to sales.orders`.

    `mode="merge"` needs `keys`, columns of both the rows and the table: a new row takes the
    place of the rows with its key, and is added when there is none. Merging the same rows
    again changes nothing. Null is a key like any other: it matches null, as SQL's `=` does not.
    New rows that share a key are refused (MERGE_DUPLICATE_KEYS), as one of them would be lost.

    When another write commits while this one's rows are read, an append goes through after it,
    and a merge begins again with the table as it is then. An overwrite, or an append when the
    table's columns changed, is TABLE_CHANGED: no version was made, so run it again.

    A table with a contract (`dataset.contract`) is checked as the write would leave it: an
    append's existing rows and new rows, an overwrite's new rows, and for a merge the existing
    rows no new row matches with the new rows. A failed error-level rule
    writes nothing and fails the call with CONTRACT_FAILED, the verdicts in its report
    (`report["verdicts"]`, with sample rows); a failed warn-level rule writes, with a
    CONTRACT_WARNING. A dry run checks the contract too. Such a table takes one write at a
    time, and any table one merge: another waits for the first (TABLE_BUSY after a minute).
    The contract, and the table's place, stay as they are until a write has committed; a job
    whose contract changed after it was planned is CONTRACT_CHANGED.

    The report's `version` is the version the write made (in a dry run, would make); on
    CONTRACT_FAILED it is the table's current version, as nothing was written. An append to a
    table that was there says how many rows it had and has: `rows_before` and `rows_after`, so
    a fetch that ran twice shows. Its `created`
    means the write registered a new lake_table artifact (none was active under alias.table),
    not that the folder is new: after a lake's alias changes, its tables' first writes say
    created.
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
    # table_id: the table's, whatever its lake's alias is. contract_id and broken: which contract
    # tested the rows, and how each rule went, by place and count alone
    history_keys = (
        "table", "table_id", "version", "rows", "mode", "created", "dry_run", "contract_id",
        "broken",
    )  # fmt: skip

    @classmethod
    def plan(cls, params: WriteParams, planner: Planner) -> None:
        """As a job's child: the table's lake and level, its write path (a read path in a
        dry run), and for a new table its registration, deferred until the job is done."""
        _no_real_write_in_a_dry_run(params, planner)
        ref = _target(params)
        ask = Planning(planner)
        found = refs.locate(ask, ref, write=not (planner.dry_run or params.dry_run))
        refs.require_lake(found)
        allowed_level(params, found)  # before a runtime starts or a row is read
        # the rules and their targets' read paths, for the job, as they are at one moment
        with locking.unchanged(found) as stamp:
            contract_of(ask, ref, found.lake_id, stamp=stamp)
        # a write that is a dry run itself registers nothing, so it plans no register
        if refs.artifact_id(ask, ref) is None and not params.dry_run:
            planner.defer("artifacts.ensure", **_registration(found))

    def on_handle(self, request: Request) -> Outcome:
        p: WriteParams = request.params
        ref = _target(p)
        found = refs.locate(Locating(self.context), ref, write=not p.dry_run)
        refs.require_lake(found)
        delta = delta_engine()
        override = allowed_level(p, found)
        with (
            _telling_what_was_committed(found, request),
            _telling_the_way_out(request.caller),
            self._rows(request) as data,
        ):
            validate_columns(ref, data.schema)
            there = refs.is_there(found)
            with _held(found, request) as stamp:
                if there and not refs.is_there(found):  # a drop moved it before this write's hold
                    raise delta.table_gone(found)
                write = self._begin(request, found, data, override, stamp)
                if write.contract.rules or p.mode == "merge":
                    return self._staged(write)
                return self._streamed(write)

    @contextlib.contextmanager
    def _rows(self, request: Request) -> Iterator[pa.Table | pa.RecordBatchReader]:
        """The rows to write: the call's value, or the Parquet file its caller shares with it
        (`parquet`), read as the write asks and closed when it is over."""
        delta, parquet = delta_engine(), request.params.parquet
        if parquet is None:
            yield delta.arrow_value(request.value)
            return
        if request.value is not None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "dataset.write was given its rows twice: as `parquet` and as a value",
                "Pass one of them.",
            )
        file = shared_file(self.context, request, parquet)
        with delta.parquet_rows(file) as rows:
            yield rows

    def _begin(
        self,
        request: Request,
        found: refs.Located,
        data: pa.Table | pa.RecordBatchReader,
        override: dict[str, str] | None,
        stamp: str | None,
    ) -> _Writing:
        """The write under its hold, with the table's artifact and contract, which nothing
        changes now. The contract comes after the level: a refused write learns no more. In a
        job both are the plan's answers, for the contract's stamp then: CONTRACT_CHANGED for
        another one, and TABLE_GONE when the table the plan found is not there."""
        ask, ref = Locating(self.context), found.ref
        artifact = refs.artifact_id(ask, ref)
        planned = request.planned is not None
        gone = planned and artifact is not None and not refs.is_there(found)
        try:
            contract = contract_of(ask, ref, found.lake_id, stamp=stamp)
        except HandlerError as exc:
            if not planned or exc.code != NOT_GRANTED:
                raise
            raise (delta_engine().table_gone(found) if gone else contract_changed(ref)) from None
        if gone and contract.rules and not request.params.dry_run:
            raise delta_engine().table_gone(found)
        return _Writing(request, found, data, contract, artifact, override)

    def _streamed(self, write: _Writing) -> Outcome:
        """An append or overwrite of a table with no contract: its rows go straight to the
        table's files as they are read, and then it commits."""
        p, delta, batch_rows = write.params, delta_engine(), self.context.config.write_batch_rows
        if p.dry_run:
            with own_temp(self.context, write.request, purpose="dry run") as scratch:
                done = delta.dry_run(
                    write.found,
                    write.data,
                    mode=p.mode,
                    batch_rows=batch_rows,
                    scratch=scratch.folder,
                    onto=p.made_for,
                )
            outcome = self._written(write, done)
            return dataclasses.replace(outcome, warnings=(*outcome.warnings, *scratch.left))
        done = delta.write(
            write.found,
            write.data,
            mode=p.mode,
            run_id=write.request.run_id,
            batch_rows=batch_rows,
            handed_over=write.handed_over,
            onto=p.made_for,
        )
        return self._written(write, done)

    def _staged(self, write: _Writing) -> Outcome:
        """A merge, or a write to a table with a contract: its rows are kept in a temp scope of
        its own first, as they are read more than once. Under a contract the outcome is as strict
        as what the verdicts' samples hold: the table's rows, the new ones and the targets'."""
        ruled = bool(write.contract.rules)
        with own_temp(
            self.context, write.request, purpose="contract" if ruled else "merge"
        ) as scratch:
            outcome = self._stage_test_and_commit(write, scratch.folder)
        if not ruled:
            return dataclasses.replace(outcome, warnings=(*outcome.warnings, *scratch.left))
        rows = write.params.classification or VALUE_LEVEL
        level = strictest(write.found.level, rows, *write.contract.levels)
        return dataclasses.replace(
            outcome, warnings=(*outcome.warnings, *scratch.left), classification=level
        )

    def _stage_test_and_commit(self, write: _Writing, scratch: ScopedPath) -> Outcome:
        """In this order: the rows' columns compared with the table's (a quick refusal, before
        a reader's source is read or a lock waited for); the rows staged once, cast to the
        types the table keeps, so the contract reads the values the table will hold (staging
        reads only the producer: a slow source holds no write lock meanwhile); a merge's new
        keys, each of which may come once; the write lock, held until the commit (a dry run
        takes none); the columns again, only if the table changed meanwhile; the contract, over
        the table as the write would leave it; then the commit. If what takes no write lock
        changed the table meanwhile, the last three are done again; but rows that are made for
        one version (`onto`) go to no other, and are TABLE_CHANGED."""
        p, found, delta = write.params, write.found, delta_engine()
        batch_rows = self.context.config.write_batch_rows
        first = delta.fit_for_write(found, write.data.schema, p.mode, scratch, p.keys)
        delta.require_onto(found, p.made_for, first.now)
        with contextlib.ExitStack() as held:
            rows = held.enter_context(delta.staged(write.data, scratch, batch_rows, first.fit))
            nulls = _nulls_in_keys(found.ref, rows.source, first.keys, scratch)
            if not p.dry_run:
                run = _run_to_name(write.request)
                held.enter_context(locking.one_write(found, run, p.mode))
            for _ in range(TRIES):
                fits, verdicts = first, []
                if not delta.unchanged(found, first):
                    fits = delta.fit_for_write(found, rows.schema, p.mode, scratch, p.keys)
                    delta.require_onto(found, p.made_for, fits.now)
                if write.contract.rules:
                    version, verdicts = self._tested(write, rows, fits, scratch)
                    if core_rules.failed_rules(verdicts):
                        return _contract_failed(write, version, verdicts)
                done = self._commit(write, rows, fits, nulls, verdicts, there=first.version > 0)
                if done is not None:
                    break
            else:
                raise _never_rests(found.ref, p.mode)
        outcome = self._written(write, done)
        return _with_verdicts(outcome, write, verdicts) if write.contract.rules else outcome

    def _tested(
        self, write: _Writing, rows: Any, fits: Any, scratch: ScopedPath
    ) -> tuple[int | None, list[core_rules.Verdict]]:
        """The contract over the table as the write would leave it: the table's version, and a
        verdict per rule."""
        return duckdb_engine().contract(
            write.found,
            rows.source,
            write.contract.rules,
            write.contract.targets,
            mode=write.params.mode,
            keys=fits.keys,
            spill=_own_folder(scratch),
            now=datetime.now(UTC),
            sample=self.context.config.sample_rows,
        )

    def _commit(
        self,
        write: _Writing,
        rows: Any,
        fits: Any,
        nulls: Collection[str],
        verdicts: Sequence[core_rules.Verdict],
        *,
        there: bool,
    ) -> Any:
        """Write the staged rows, or count them (a dry run); None when the table is not as `fits`
        saw it. The commit says by which contract they were tested, and the `verdicts`.
        TABLE_GONE when the table that was there is not: toft's own drop waits for this write, a
        folder removed by hand does not, and a new table would lack the old one's rows, and what
        the contract tested."""
        p, found, delta = write.params, write.found, delta_engine()
        batch_rows = self.context.config.write_batch_rows
        if p.dry_run:
            counts = delta.count(rows.rows(), batch_rows, fits.fit)
            same = p.mode == "merge" and fits.version > 0 and counts[0] == 0  # no new version
            had = delta.rows_had(found, p.mode)
            done = delta.Written(fits.version - same, *counts, had=had)
        elif there and not refs.is_there(found):
            raise delta.table_gone(found)
        else:
            done = delta.write_as_seen(
                found,
                rows.rows(),
                mode=p.mode,
                seen=fits,
                nulls=nulls,
                run_id=write.request.run_id,
                batch_rows=batch_rows,
                contract_id=write.contract.contract_id,
                broken=broken(verdicts),
                handed_over=write.handed_over,
            )
        # cut by the staging
        return None if done is None else dataclasses.replace(done, truncated=rows.truncated)

    def _written(self, write: _Writing, done: Any) -> Outcome:
        """A write that went through (or a dry run): a new table is registered, unless it
        was a dry run (in a job, by the register main applies once it is done). One that
        can't be makes the write PARTIAL, not FAILED: its rows are in the table."""
        p, artifact = write.params, write.artifact
        if done.rows or p.mode != "merge":  # a merge of no rows makes no version
            write.say(done.version)
        else:
            write.say_none()
        created, failed = artifact is None, ()
        if created and not p.dry_run:
            try:
                artifact, created = self._registered(write.found)
            except HandlerError as exc:
                created, failed = False, (_not_registered(write.found.ref, exc),)
        touched = (artifact,) if artifact is not None and not p.dry_run else ()
        report: dict[str, Any] = {
            "table": write.found.ref.name,
            "table_id": table_id(write.found),
            "version": done.version,
            "rows": done.rows,
            "mode": p.mode,
            "created": created,
            "dry_run": p.dry_run,
        }
        if done.had is not None:
            report |= {"rows_before": done.had, "rows_after": done.had + done.rows}
        if write.override is not None:
            report["classification_override"] = write.override
        cut = done.truncated
        return Outcome(
            status=Status.PARTIAL if failed else Status.SUCCESS,
            report=report,
            warnings=(_truncated_warning(write.found.ref, cut),) if cut else (),
            errors=failed,
            metrics={"rows": done.rows, "batches": done.batches},
            artifacts=touched,  # what `@last` finds
        )

    def _registered(self, found: refs.Located) -> tuple[str | None, bool]:
        """The new table's artifact, and whether this write registered it: another first write,
        done since this one began, may have. (None in a job: main registers it, and lists it.)"""
        made = self.context.dispatch("artifacts.ensure", **_registration(found)).report
        if "id" in made:
            return str(made["id"]), made["created"]
        return None, not made.get("again", False)  # an earlier write of this job asked for it


@dataclasses.dataclass(frozen=True)
class _Writing:
    """One write, as its steps need it: the call, its table, its rows, the contract they must
    keep, the table's artifact (None: a new table) and the level override it uses."""

    request: Request
    found: refs.Located
    data: pa.Table | pa.RecordBatchReader
    contract: Tested
    artifact: str | None
    override: dict[str, str] | None

    @property
    def params(self) -> WriteParams:
        return self.request.params

    def handed_over(self) -> None:
        """Its rows may be committed from here on: for whoever tells of a job that never answers."""
        self.say(None)

    def say(self, version: int | None) -> None:
        if not self.params.dry_run:
            say_write(self.request, self.found.ref.name, version)

    def say_none(self) -> None:
        if not self.params.dry_run:
            say_no_write(self.request)


@contextlib.contextmanager
def _held(found: refs.Located, request: Request) -> Iterator[str | None]:
    """The write's hold on its table (`locking.writing`), which gives the contract's stamp. It
    is named by the run a user looks up (`_run_to_name`), and its own when that is another. A dry
    run commits nothing, so it holds nothing."""
    if request.params.dry_run:
        yield locking.stamp_of(found)
        return
    run, own = _run_to_name(request), request.run_id
    named = run if run == own else f"{run}-{own}"
    with locking.writing(found, named) as stamp:
        yield stamp


def _run_to_name(request: Request) -> str:
    """The run that a user finds in history first: the fetch's or the job's a write is a step
    of, or its own."""
    return request.parent_run_id or request.run_id


@contextlib.contextmanager
def _telling_what_was_committed(found: refs.Located, request: Request) -> Iterator[None]:
    """Ctrl-C (or SIGTERM) while deltalake writes is answered once that is done: the rows may be
    in the table then, and the run is only `cancelled`. So say on stderr, which the run's log
    keeps, the version this run made, and on what was raised, for a caller (a pipeline's run).
    The look hides no Ctrl-C, whatever becomes of it."""
    delta, before = delta_engine(), None
    with contextlib.suppress(OSError):  # the write itself says what is wrong with the log
        before = delta.newest_version(found)
    try:
        yield
    except Exception:
        raise
    except BaseException as stop:
        with contextlib.suppress(Exception):
            version = delta.version_made_by(found, request.run_id, after=before)
            if version is None:
                say_no_write(request)
            else:
                say_write(request, found.ref.name, version)
                say_committed(stop, table=found.ref.name, version=version)
                by = (
                    "Ctrl-C was answered"
                    if isinstance(stop, KeyboardInterrupt)
                    else "it was stopped"
                )
                said = f"version {version} of {found.ref.name} was committed before {by}"
                print(said, file=sys.stderr, flush=True)
        raise


@contextlib.contextmanager
def _telling_the_way_out(caller: str | None) -> Iterator[None]:
    """A day or a moment that a lake table can't hold is refused with what the module that gave the
    rows can do about it."""
    try:
        yield
    except HandlerError as exc:
        delta_engine().say_the_way_out(exc, caller)
        raise


def contract_changed(ref: refs.TableRef) -> HandlerError:
    """CONTRACT_CHANGED: the contract is not the one the job was planned with, or the table
    was dropped or restored since: its rules are main's to say, so the job can't go on."""
    return HandlerError(
        ErrorCategory.CONFLICT,
        "CONTRACT_CHANGED",
        f"{ref.name}'s contract (or the table) was changed after this job was planned and "
        "before it began to write: nothing was written",
        f"Run it again: it is then planned with the contract as it is now (toft dataset show "
        f"{ref.name}).",
    )


def _contract_failed(
    write: _Writing, version: int | None, verdicts: Sequence[core_rules.Verdict]
) -> Outcome:
    """CONTRACT_FAILED, returned so the verdicts stay in the report: nothing was written, and
    `version` is the table's (None: it has none yet)."""
    failed = core_rules.failed_rules(verdicts)
    p, ref = write.params, write.found.ref
    name, n = ref.name, len(failed)
    return Outcome(
        status=Status.FAILED,
        report={
            "table": name,
            "table_id": table_id(write.found),
            "version": version,
            "mode": p.mode,
            "dry_run": p.dry_run,
            **_as_tested(write, verdicts),
        },
        warnings=_contract_warnings(ref, verdicts),
        errors=(
            Issue(
                "CONTRACT_FAILED",
                f"{n} contract rule{'s' * (n != 1)} failed on {name}: "
                f"{core_rules.rule_places(verdicts, failed)}",
                "Nothing was written. The report's `verdicts` hold every rule's result and up "
                "to `sample_rows` violating rows each (--json; from Python, OperationError's "
                ".result.report; in a notebook sys.last_value is that error). Check the table as "
                f"it is now: toft dataset check {name}. Fix the rows, or set other rules: "
                f"toft dataset contract {name} --rules-scope SCOPE --rules-file FILE.",
                ErrorCategory.CONFLICT,
            ),
        ),
        metrics=verdict_counts(verdicts),
    )


def _as_tested(write: _Writing, verdicts: Sequence[core_rules.Verdict]) -> dict[str, Any]:
    """What the report of a checked write says of its test."""
    return {
        "contract_id": write.contract.contract_id,
        "broken": broken(verdicts),
        "verdicts": [v.to_dict() for v in verdicts],
    }


def _with_verdicts(
    written: Outcome, write: _Writing, verdicts: Sequence[core_rules.Verdict]
) -> Outcome:
    """A checked write that went through: its verdicts, their counts, and a warning for each
    failed warn-level rule."""
    return dataclasses.replace(
        written,
        report={**written.report, **_as_tested(write, verdicts)},
        warnings=(*written.warnings, *_contract_warnings(write.found.ref, verdicts)),
        metrics={**written.metrics, **verdict_counts(verdicts)},
    )


def _contract_warnings(
    ref: refs.TableRef, verdicts: Sequence[core_rules.Verdict]
) -> tuple[Issue, ...]:
    return tuple(
        Issue(
            "CONTRACT_WARNING",
            f"a warn-level rule of {ref.name}'s contract failed: "
            f"{core_rules.rule_places(verdicts, [v])}",
            f"It was not tested, and stopped no write. {try_rules(ref.name)}"
            if v.detail == UNABLE
            else "A warn-level rule does not stop a write; the report's `verdicts` hold its "
            "sample rows.",
        )
        for v in core_rules.warned_rules(verdicts)
    )


def _nulls_in_keys(
    ref: refs.TableRef, new: Any, keys: Sequence[str], scratch: ScopedPath
) -> Collection[str]:
    """The key columns that some of a merge's new rows have no value for (none of a write by no
    `keys`). MERGE_DUPLICATE_KEYS when two new rows have the same key: which of them the table
    would keep is nobody's to guess."""
    if not keys:
        return ()
    repeated, nulls = duckdb_engine().new_keys(new, keys, spill=_own_folder(scratch))
    if repeated:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "MERGE_DUPLICATE_KEYS",
            f"{repeated} key{'s are' if repeated > 1 else ' is'} in more than one of the new "
            f"rows, so {ref.name} can't be merged by: {', '.join(keys)}",
            "Nothing was written. Keep one row for each key, or name more columns in `keys`, "
            "until they tell every new row from the others (null is a key like any other).",
        )
    return nulls


def _never_rests(ref: refs.TableRef, mode: str) -> HandlerError:
    left = "" if mode == "append" else delta_engine().FILES_LEFT
    return HandlerError(
        ErrorCategory.CONFLICT,
        "TABLE_BUSY",
        f"{ref.name} was changed {TRIES} times while this {mode} ran: no version was made",
        f"The {mode} begins again when the table it looked at changes. Run it again when the "
        f"other writes are done (toft dataset history {ref.name} says whose they are).{left}",
    )


def _own_folder(scratch: ScopedPath) -> ScopedPath:
    """A new folder in the call's scratch, for one DuckDB to spill to: in a job the scratch is
    the whole call's, and two connections never share the folder they spill to."""
    folder = scratch / f"contract-{new_id()}"
    folder.mkdir()
    return folder


def _registration(found: refs.Located) -> dict[str, Any]:
    """A new table's `artifacts.ensure` params, as `plan()` defers them and the handler
    asks: named alias.table, and tagged with its lake's scope id (`refs.lake_tag`). Another
    first write's is as good, one of the same job's too: main registers those once it is over."""
    return {
        "type": LAKE_TABLE,
        "name": found.ref.name,
        "tags": [refs.lake_tag(found.lake_id)],
    }


def _not_registered(ref: refs.TableRef, exc: HandlerError) -> Issue:
    """The error of a write that is done, all but its table's artifact."""
    return Issue(
        exc.code,
        f"{ref.name} was written, but its artifact was not registered: {exc.message}",
        "The rows are in the table, so don't write them again; the table's next write registers "
        f"it. {exc.hint or ''}".rstrip(),
        exc.category,
    )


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


def allowed_level(params: WriteParams, found: refs.Located | refs.Lake) -> dict[str, str] | None:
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
    """DRY_RUN_CHILD_WRITES: a child write that is not a dry run, of a call that is one, run
    or explained (`call_dry_run`: explaining a call makes it no dry run). A dry run is granted
    no write path, so without this the write would fail in the runtime, after the parent had
    started."""
    if planner.call_dry_run and not params.dry_run:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "DRY_RUN_CHILD_WRITES",
            f"dataset.write of {params.table} would write, and the call it runs in is a dry run",
            "A dry run writes nothing, its children included: pass dry_run=True to "
            "dataset.write when the calling operation is a dry run (pass its own dry_run "
            "on), or run that operation without dry_run.",
        )


def validate_columns(ref: refs.TableRef, schema: pa.Schema) -> None:
    """No table can hold rows with no columns, or with two columns (or two fields of a
    struct) of one name, as Delta takes `a` and `A` as one: refused here, not by Delta, whose
    error says only that the table was not written, or by a pyarrow error that names no
    column."""
    from toft_dataset.types.delta.columns import repeated_names

    if not schema.names:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "NO_COLUMNS",
            f"the rows passed have no columns, so {ref.name} was not written",
            "Pass a table with at least one column.",
        )
    if repeated := repeated_names(schema):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "DUPLICATE_COLUMNS",
            "the rows passed repeat column names, which Delta does not tell apart by case: "
            f"{'; '.join(repeated)}; {ref.name} was not written",
            "Rename or drop one of each pair, then write again.",
        )


def _target(params: WriteParams) -> refs.TableRef:
    """The table a write goes to; how it may write is checked first."""
    if params.mode == "merge" and not params.keys:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "a merge needs `keys`",
            "Name in `keys` the columns that say which rows are the same one: "
            "keys=('order_id',), or --keys order_id. To add every row, use mode append.",
        )
    if params.keys and params.mode != "merge":
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "KEYS_NEED_MERGE",
            f"keys name the columns a merge matches on, and mode is {params.mode}",
            "Leave out keys for append or overwrite.",
        )
    ref = refs.parse_table(params.table)
    refs.no_version(ref, "a write makes the next version itself")
    return ref


class RegisterTable(DatasetHandler):
    """Register a lake table that is there with no artifact, for the operation that wrote it.

    Main registers a job's new table once the job is over, and never does when the job was stopped
    or its worker died. One that has an artifact keeps it. `written`: its run names the table as
    changed, for a write that run history does not have, or that had no artifact to name."""

    name = "dataset.register"
    params_cls = RegisterParams
    safety_tier = "S1"
    hidden = True
    child_only = True
    history_keys = ("table", "artifact_id")

    def on_handle(self, request: Request) -> Outcome:
        p: RegisterParams = request.params
        found = refs.find_table(Locating(self.context), refs.parse_table(p.table))
        id_ = self.context.dispatch("artifacts.ensure", **_registration(found)).report["id"]
        return Outcome(
            report={"table": found.ref.name, "artifact_id": id_},
            artifacts=(id_,) if p.written else (),
        )


class Show(DatasetHandler):
    """Show a lake table: version, rows, files, columns, level, artifact, note and contract.

    `at`, `operation` and `run_id` say when the version was made, how, and by which toft run
    (none: another tool made it, or the log no longer says). A contract's `tested` says whether
    the write that made it tested its rows by the contract the table has now."""

    name = "dataset.show"
    params_cls = TableParams
    reads_only = True
    history_keys = ("table", "version", "rows")
    persons_words = ("note",)
    tables = {"columns": {"name": str, "type": str}}  # a notebook's to_arrow(), typed

    def on_handle(self, request: Request) -> Outcome:
        ask = Reading(self.context)
        found = refs.find_table(ask, refs.parse_table(request.params.table))
        stamp = delta_engine().stamp(found)  # first: a write from here on makes another
        facts = delta_engine().describe(found)
        catalog = DatasetCatalog.existing(self.context.tenant)
        entry = None
        if catalog is not None:
            with catalog:
                entry = catalog.entry(key_of(found))
        contract = (entry or NO_ENTRY).told(facts)
        del facts["tested_by"]  # it is what the contract's `tested` says
        warnings: tuple[Issue, ...] = ()
        if contract.get("unreadable"):  # and how to put it right
            warnings = (Issue.from_error(contract_unreadable(found.ref.name)),)
        else:
            rules = [] if entry is None or entry.rules is None else entry.rules
            contract["rules"] = rules
            names = [str(column["name"]) for column in facts["columns"]]
            constant = constant_in_contract(found.ref.name, rules, names)
            warnings = () if constant is None else (constant,)
        artifact = refs.artifact_id(ask, found.ref)
        return Outcome(
            report={
                "table": found.ref.name,
                "table_id": table_id(found),
                "lake": found.ref.alias,
                "scope": found.scope,
                **facts,
                "level": str(found.level),
                "artifact_id": artifact,
                "note": None if entry is None else entry.note,
                "contract": contract,
                "mark": mark_of(stamp, found, artifact, entry),
            },
            warnings=warnings,
        )


class History(DatasetHandler):
    """List a lake table's versions, newest first: when, what, rows, run, and if still readable.

    `readable` is false for a version with a file that a vacuum took, or a log entry that is gone;
    and nothing where toft did not look, as in a very long log."""

    name = "dataset.history"
    params_cls = HistoryParams
    reads_only = True
    history_keys = ("table",)
    tables = {
        "versions": {
            "version": int,
            "at": str,
            "operation": str,
            "rows": int,
            "run_id": str,
            "readable": bool,
        }
    }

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
        found = refs.find_table(Reading(self.context), ref)
        versions = delta_engine().history(found, p.limit)
        return Outcome(
            report={"table": found.ref.name, "versions": versions},
            metrics={"versions": len(versions)},
        )


class _TableRows:
    """What `Rows` reads for `table=`: one lake table, at its latest version or at @N."""

    dates: Sequence[Dated] = ()  # a table takes no binds

    def __init__(self, ref: refs.TableRef) -> None:
        self.ref = ref
        self.level: Classification | None = None  # the table's lake's, once it is found
        self._read: dict[str, Any] = {}  # the table and version read, for the report

    def plan(self, ask: refs.Locator) -> None:
        found = refs.find_table(ask, self.ref)
        if self.ref.version is not None:  # one that is not there refuses the call before it runs
            delta_engine().open_table(found)

    def planned_level(self, ask: Ask) -> Classification:
        return refs.lake_of(ask, self.ref).level

    def origin(self, ask: Ask) -> str:
        return f"lake {self.ref.alias}, where they are read from"

    def batches(self, context: HandlerContext, request: Request) -> Iterator[pa.RecordBatch]:
        found = refs.find_table(Locating(context), self.ref)
        self.level = found.level
        delta = delta_engine()
        read = delta.open_whole(found)
        batches = delta.read_batches(read, context.config.fetch_size)
        self._read = {"table": found.ref.name, "version": read.version}
        with contextlib.suppress(HandlerError):  # the rows are read all the same
            self._read["version_id"] = delta.version_id(read)
        yield from batches

    def report(self) -> dict[str, Any]:
        return dict(self._read)

    def warnings(self) -> Sequence[Issue]:
        return ()


class QueryRows:
    """What `Rows` reads for `sql=`: one SELECT over every active lake's tables, read where
    the call runs (in main for a call from main), on a DuckDB connection of the call's own
    that spills into a folder of the call's own. Its `binds` have the day of each date word."""

    def __init__(self, params: RowsParams | WriteQueryParams) -> None:
        validate_binds(params.binds)
        params, self.dates = with_days(params)
        assert params.sql is not None  # who makes one has it
        self.sql, self.binds = params.sql, params.binds
        self.level: Classification | None = None  # the strictest visible lake's
        self._strictest: str | None = None  # that lake, by alias
        self._query: Any = None  # engine.Query once it runs: its versions and skipped tables
        self._spill: OwnTemp | None = None  # its folder, and what storage said removing it

    def plan(self, ask: refs.Locator) -> None:
        refs.visible_lakes(ask)  # the paths the read needs; no scratch database

    def planned_level(self, ask: Ask) -> Classification:
        return strictest_lake(refs.lake_levels(ask)).level

    def origin(self, ask: Ask) -> str | None:
        """The lake that sets the level, which the query may not even read."""
        alias = strictest_lake(refs.lake_levels(ask)).alias
        return None if alias is None else f"lake {alias}, the strictest lake the query can see"

    def batches(self, context: HandlerContext, request: Request) -> Iterator[pa.RecordBatch]:
        lakes = refs.visible_lakes(Locating(context))
        self.level, self._strictest = strictest_lake({x.alias: x.lake.level for x in lakes})
        with own_temp(context, request, purpose="query") as spill:
            self._spill = spill
            size = context.config.fetch_size
            self._query = duckdb_engine().Query(
                self.sql, lakes, binds=self.binds, spill=spill.folder, size=size
            )
            yield from self._query.batches()

    def columns(self, ask: refs.Locator) -> pa.Schema:
        """The columns of its rows, of which it makes none."""
        lakes = refs.visible_lakes(ask)
        self._query = duckdb_engine().Query(self.sql, lakes, binds=self.binds, spill=None, size=1)
        return self._query.columns()

    def report(self) -> dict[str, Any]:
        """What the query could see, at which version, and the lake that set its level."""
        if self._query is None:
            return {}
        report: dict[str, Any] = {
            "versions": dict(sorted(self._query.versions.items())),
            "version_ids": dict(self._query.version_ids),
        }
        if self._query.read:
            report["read"] = _said_read(self._query.read, self._query.versions)
        if self._strictest is not None:
            report["strictest_lake"] = self._strictest
        return report

    def warnings(self) -> Sequence[Issue]:
        skipped = () if self._query is None else tuple(self._query.skipped)
        return (*skipped, *(() if self._spill is None else self._spill.left))


def _said_read(names: Sequence[str], versions: Mapping[str, int]) -> str:
    """The tables a query names, each with the version it read: short enough for run history, which
    has no other place that says which version was the newest then."""
    said = [n if "@" in n else f"{n}@{versions[n]} (the newest then)" for n in names]
    text, shown = ", ".join(said), len(said)
    while len(text) > HISTORY_TEXT_MAX and shown:
        shown -= 1
        text = ", ".join((*said[:shown], f"and {len(said) - shown} more"))
    return text


def source_of(params: RowsParams) -> _TableRows | QueryRows:
    """The one source a call reads, a table or a query, chosen once."""
    if params.sql is not None:
        return QueryRows(params)
    if params.table is not None:
        return _TableRows(refs.parse_table(params.table))
    raise table_or_sql(params)  # never: the params refused it as they parsed


class Rows(FetchHandler):
    """A lake table's rows, at its latest version or at alias.table@N; or the rows of one
    SELECT over every active lake's tables (sql=...), each a view "alias"."table" of its latest
    version. A query names an older one as "alias"."table@N", and is refused when it can't be read.

    A query's values go in `binds`, each for its `$name` in the text, and reach only DuckDB. A
    date word there (`@last-month`) is the day it is, and the report says which (`dates`).

    A query runs in a DuckDB sandbox: one SELECT only (READ_ONLY_SQL), no file, extension or
    database (SQL_SANDBOX_REFUSED), timestamps in UTC. Its result is as strict as the
    strictest lake it can see, even when it reads none of them (fail-closed: the level is told
    before the query runs); the report names that lake (`strictest_lake`) and the version read of
    each table that the query names (`versions`, `read` in words, and `version_ids`, which no other
    version of that number has), also while a cursor is open.
    Only those tables are opened, or every one for a query that lists them (`SHOW TABLES`). One
    that cannot be read is no table to the query, with a TABLE_SKIPPED warning."""

    module = "dataset"
    source_cls = RowsParams
    runs_in = "main"  # a notebook's read starts no worker (ADR 0004)
    child_in_runtime = True  # and a job reads a lake itself
    history_keys = ("table", "version", "read")
    tables = {"dates": DATES}
    result_names = DATE_NAMES
    reports_at_once = True

    def __init__(self) -> None:
        super().__init__()
        self._source: _TableRows | QueryRows | None = None  # the call's, from its start
        self._days: dict[str, Any] = {}  # what its date words became

    @classmethod
    def plan(cls, params: RowsParams, planner: Planner) -> None:
        source_of(params).plan(Planning(planner))
        super().plan(params, planner)

    def batches(self, params: RowsParams, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        """The call's source, chosen as the call opens it (before any row is read, so its
        report and level are never an earlier call's), and its rows."""
        self._source = source_of(params)
        self._days = told_days(context, self._source.dates)
        return self._source.batches(context, self.request)

    def source_report(self) -> Mapping[str, Any]:
        return {} if self._source is None else {**self._source.report(), **self._days}

    def source_warnings(self) -> Sequence[Issue]:
        return () if self._source is None else self._source.warnings()

    def source_classification(self, params: RowsParams) -> Classification | None:
        return None if self._source is None else self._source.level

    def refuse_write(self, params: RowsParams, write: Mapping[str, Any]) -> None:
        """`to=`'s write from the lake list alone, the rows' level known before a row is read
        (in a job the plan refused it already): CLASSIFICATION_BLOCKED, or LAKE_NOT_FOUND."""
        target = WriteParams(**write)
        allowed_level(target, refs.lake_of(Locating(self.context), _target(target)))

    @classmethod
    def planned_classification(cls, params: RowsParams, ask: Ask) -> Classification:
        """The lake's level, or the strictest active lake's for a query, from the calls
        plan() makes anyway."""
        return source_of(params).planned_level(ask)

    @classmethod
    def classification_origin(cls, params: RowsParams, ask: Ask) -> str | None:
        return source_of(params).origin(ask)


HANDLERS: tuple[type[Handler], ...] = (Write, RegisterTable, Show, History, *Rows.verbs())
