"""`dataset.write_query`: the rows of one SELECT over the lakes into a lake table, as one version.

It is a fetch and a write in one, by the parts of both: DuckDB makes the rows as the fetch verbs
have it (`handlers.QueryRows`), and they go batch by batch, never all held, to a `dataset.write` of
its own, which tests the table's contract and commits (`toft.dispatch.fetch.into_lake_table`). As
those two it runs in main, and in a job as its child (ADR 0004).

**What can be refused is refused before a row is made**, and a dry run refuses the same: the way the
table is to be written, the query, its columns against the table's, its level against the lake's.

**The table stays what the call began with.** A query may read the table that it writes: it reads
the version from before. Rows that are made of one version go to no later one, and a table that is
replaced is the one that was there when the call began: what another write put in it meanwhile would
be gone, and nobody told (`WriteParams.onto`)."""

from __future__ import annotations

import contextlib
import dataclasses
import itertools
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from toft.contracts import Issue, Status
from toft.core.ages import now
from toft.core.classification import Classification, strictest, strictest_lake
from toft.core.days import DATE_NAMES, DATES
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.sql_text import LAKES
from toft.dispatch import Handler, Outcome, Request
from toft.dispatch.binds import told_days
from toft.dispatch.calls import own_temp
from toft.dispatch.fetch import LAKE_WRITE, WriteMode, into_lake_table
from toft_dataset import locking, refs
from toft_dataset.catalog import table_id
from toft_dataset.handlers import (
    NOT_GRANTED,
    DatasetHandler,
    Locating,
    Planning,
    QueryRows,
    allowed_level,
    contract_changed,
    delta_engine,
    duckdb_engine,
    validate_columns,
)
from toft_dataset.params import WriteParams, WriteQueryParams
from toft_dataset.rulesets import Tested, contract_of

if TYPE_CHECKING:
    from toft.dispatch import Planner

# the mode of its `dataset.write`
WRITES_AS: Mapping[str, WriteMode] = {"new": "append", "append": "append", "replace": "overwrite"}
CONTRACT_NOT_TESTED = "CONTRACT_NOT_TESTED"
NO_ROWS = "NO_ROWS"


@dataclass(frozen=True)
class _Ready:
    """A call as far as it is known before its query is asked anything: the plan of a job and the
    call itself find the same. `write` has the params of its `dataset.write`."""

    params: WriteQueryParams
    rows: QueryRows
    query: Mapping[str, Any]  # what the report says of a saved query
    found: refs.Located
    version: int | None  # the one the table is at; None: there is no table
    level: Classification  # the rows'
    lake: str | None  # whose level that is
    write: Mapping[str, Any]


def _ready(p: WriteQueryParams, ask: refs.Locator) -> _Ready:
    ref = refs.parse_table(p.table)
    refs.no_version(ref, "a write makes the next version itself")
    found = refs.locate(ask, ref)
    refs.require_lake(found)
    version, there = _now(ask, found, p.mode)
    p, query = _with_sql(p, ask)
    rows, levels = QueryRows(p), refs.lake_levels(ask)
    reads = duckdb_engine().reads(rows.sql, levels.keys())
    level, lake = strictest_lake({alias: levels[alias] for alias in reads.lakes})
    # an append whose rows are made of nothing in the table may go after another one
    bound = p.mode != "append" or reads.newest_of(ref.name)
    made_for = there if bound else refs.Onto("any_version")
    write = {
        "table": ref.name,
        "mode": WRITES_AS[p.mode],
        "allow_classification": p.allow_classification,
        "classification": level,
        "level_from": None
        if lake is None
        else f"lake {lake}, which the query {'may read' if reads.all else 'reads'}",
        "onto": made_for.what,
        "onto_id": made_for.version_id,
    }
    try:
        allowed_level(WriteParams(**write), found)
    except HandlerError:
        if reads.all:  # as the level of a query with a wrong name is: then that is what to mend
            rows.columns(ask)
        raise
    return _Ready(p, rows, query, found, version, level, lake, write)


def _now(ask: refs.Locator, found: refs.Located, mode: str) -> tuple[int | None, refs.Onto]:
    """The version the table is at, or that there is none, also as a write has it: TABLE_EXISTS or
    TABLE_NOT_FOUND when it can't be written by `mode`. In a job it is as main saw it when it
    planned the job."""
    (told,) = ask("dataset.newest", tables=[found.ref.name])["tables"]
    problem, name = told["problem"], found.ref.name
    if problem is None and mode == "new":
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "TABLE_EXISTS",
            f"{name} is there already, at version {told['version']}",
            f"Say what becomes of its rows: mode append adds the query's to them, and mode replace "
            f"takes the query's in their place (version {told['version']} stays readable). Or "
            "name a table that is not there yet.",
        )
    if problem is None:
        return told["version"], refs.Onto("version", told["version_id"])
    if problem["code"] != "TABLE_NOT_FOUND":
        raise Issue(**problem).to_error()
    if mode == "new":
        return None, refs.Onto("no_table")
    missing = refs.table_not_found(found)
    hint = f"{missing.hint} To make {name} of the query's rows: mode new."
    raise HandlerError(missing.category, missing.code, missing.message, hint)


def _with_sql(p: WriteQueryParams, ask: refs.Locator) -> tuple[WriteQueryParams, Mapping[str, Any]]:
    """`p` with the SQL of its saved query, and what the report says of that; `p` itself when it has
    the SQL. A query of a database has no rows here."""
    if p.saved_query is None:
        return p, {}
    found = ask("query.text", name=p.saved_query, rev=p.rev)
    name = found["name"]
    if found["engine"] != LAKES:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "ENGINE_MISMATCH",
            f"the query `{name}` is written for {found['engine']}, and this one reads the lakes",
            "The rows of a database go to a lake table with a fetch: toft query fetch-all "
            f"{name} PROFILE --to {p.table}",
        )
    said = {"query": name, "query_id": found["id"], "rev": found["rev"]}
    return dataclasses.replace(p, sql=found["sql"], saved_query=None, rev=None), said


class WriteQuery(DatasetHandler):
    """Write the rows of one SELECT over the lakes to a lake table, as one version.

    `mode` says what becomes of a table that is there: `replace` takes the query's rows and columns
    in place of its own, and `append` adds the rows to it; `new` makes one that is not there. The
    query is `sql`, or a saved one over the lakes by its name (`saved_query`). It is read as
    `dataset.fetch_all(sql=...)` reads it, and the rows go to the table as they come, so there may
    be more of them than the memory holds.

    The query may read the table that it writes: `SELECT DISTINCT * FROM sales.orders` with mode
    replace. It reads the version from before. When another write changes the table meanwhile, this
    one is TABLE_CHANGED and writes nothing; only an append of rows that are made of other tables
    goes through after it.

    The table's contract is tested as for every write. The rows are as strict as the strictest lake
    that the query reads, and a lake that holds less refuses them unless `allow_classification`
    allows it, once. What ends the call, Ctrl-C too, leaves the table at its old version. That one
    stays readable: the report says which it is (`version_before`) and the command that brings its
    rows back (`restore`).

    `dry_run=True` makes no row: it says the columns with their types, the version the table is at
    and what the write would do to it. What happens every day is a pipeline, not this."""

    name = "dataset.write_query"
    params_cls = WriteQueryParams
    safety_tier = "S1"
    child_in_runtime = True  # as the fetch and the write that it is (ADR 0004)
    # `read` is cut for a list of runs; `versions` and `version_ids` have every table
    history_keys = (
        "table", "table_id", "mode", "version", "version_before", "rows", "created", "dry_run",
        "read", "versions.*", "version_ids.*", "query", "query_id", "rev", "contract_id", "broken",
    )  # fmt: skip
    tables = {"dates": DATES, "columns": {"name": str, "type": str}}
    result_names = (*DATE_NAMES, "report.read", "report.versions", "report.version_ids.*")

    @classmethod
    def plan(cls, params: WriteQueryParams, planner: Planner) -> None:
        """As a job's child: the table, the lakes' read paths, and its `dataset.write`, whose own
        plan has the contract and the write path."""
        ask = Planning(planner)
        ready = _ready(params, ask)
        refs.visible_lakes(ask)
        _contract(ready.found, ask)
        if not params.dry_run:
            planner.child(LAKE_WRITE, **ready.write)

    def on_handle(self, request: Request[WriteQueryParams]) -> Outcome:
        ready = _ready(request.params, Locating(self.context))
        days = told_days(self.context, ready.rows.dates)
        with _hints_for_a_query(ready.found.ref):
            done = (self._would if ready.params.dry_run else self._write)(request, ready)
        return dataclasses.replace(done, report={**_about(ready), **done.report, **days})

    def _fitted(self, request: Request, ready: _Ready) -> tuple[Any, bool]:
        """The query's columns as the table takes them (`Writable`), refused when it can't, or when
        a rule of its contract can't run on them; and whether it has a contract. No row is made, and
        none is read."""
        delta, found = delta_engine(), ready.found
        columns = ready.rows.columns(Locating(self.context))
        validate_columns(found.ref, columns)
        with own_temp(self.context, request, purpose="columns") as scratch:
            fits = delta.fit_for_write(found, columns, ready.write["mode"], scratch.folder)
        delta.require_onto(found, WriteParams(**ready.write).made_for, fits.now)
        contract = self._contract(request, ready)
        if contract.rules:
            duckdb_engine().contract(
                found,
                fits.fit.schema.empty_table(),
                contract.rules,
                contract.targets,
                mode=ready.write["mode"],
                spill=None,
                now=now(),
                sample=0,
                no_rows=True,
            )
        return fits, bool(contract.rules)

    def _contract(self, request: Request, ready: _Ready) -> Tested:
        """The table's contract; in a job the one that it was planned with."""
        try:
            return _contract(ready.found, Locating(self.context))
        except HandlerError as exc:
            if request.planned is None or exc.code != NOT_GRANTED:
                raise
            raise contract_changed(ready.found.ref) from None

    def _would(self, request: Request, ready: _Ready) -> Outcome:
        """What the write would do, with no row made."""
        fits, ruled = self._fitted(request, ready)
        found, name = ready.found, ready.found.ref.name
        columns = [{"name": f.name, "type": str(f.type)} for f in fits.fit.schema]
        untested = Issue(
            CONTRACT_NOT_TESTED,
            f"{name} has a contract, which is tested with the query's rows: a dry run makes none",
            "The write tests it before it commits, and writes nothing when a rule of level error "
            f"fails. See its rules with: toft dataset show {name}",
        )
        return Outcome(
            report={
                "version": fits.version,
                "would": _what_it_does(ready, delta_engine().rows_now(found), len(columns)),
                "columns": columns,
                **_read_by(ready),
            },
            warnings=(*ready.rows.warnings(), *((untested,) if ruled else ())),
            classification=ready.level,
        )

    def _write(self, request: Request, ready: _Ready) -> Outcome:
        """The query's rows through `dataset.write`, whose report is the call's. The first batch is
        made before the write begins, so most of what is wrong with a query's values is said before
        the table is touched."""
        self._fitted(request, ready)
        had = delta_engine().rows_now(ready.found)
        with contextlib.closing(ready.rows.batches(self.context, request)) as batches:
            first = next(batches)
            every = itertools.chain((first,), batches)
            done, errors, _ = into_lake_table(self.context, first.schema, every, ready.write)
        written = done.status is not Status.FAILED
        report = {**done.report, "mode": ready.params.mode}
        if ready.version is not None and written:
            before = report["version"] - 1  # an append's may be another write's, made meanwhile
            back = _way_back(ready.found.ref, before)
            report = {"rows_before": had, **report, "version_before": before, "restore": back}
        empty = (_no_rows(ready, report),) if written and report["rows"] == 0 else ()
        return Outcome(
            status=done.status,
            report={**report, **_read_by(ready)},
            errors=tuple(_with_query_hint(ready.found.ref, e) for e in errors),
            warnings=(*empty, *ready.rows.warnings(), *done.warnings),
            metrics=done.metrics,
            classification=strictest(ready.level, done.classification),
        )


def _contract(found: refs.Located, ask: refs.Locator) -> Tested:
    return contract_of(ask, found.ref, found.lake_id, stamp=locking.stamp_of(found))


def _about(ready: _Ready) -> dict[str, Any]:
    """What the report of every call says first."""
    p = ready.params
    return {
        "table": ready.found.ref.name,
        "table_id": table_id(ready.found),
        "mode": p.mode,
        "dry_run": p.dry_run,
        **({} if ready.version is None else {"version_before": ready.version}),
        "level": str(ready.level),
        **ready.query,
    }


def _read_by(ready: _Ready) -> dict[str, Any]:
    """What the query read, as a fetch says it, with the lake whose level the rows have."""
    said = ready.rows.report()
    said.pop("strictest_lake", None)  # a fetch's: of all that it could see
    return said if ready.lake is None else {**said, "strictest_lake": ready.lake}


def _way_back(ref: refs.TableRef, version: int) -> str:
    return f"toft dataset fetch-all {ref.name}@{version} --to {ref.name} --mode overwrite"


def _what_it_does(ready: _Ready, had: int | None, columns: int) -> str:
    name, its = ready.found.ref.name, f"{columns} column{'s' * (columns != 1)}"
    if ready.version is None:
        return f"make {name} with the query's rows and its {its}"
    rows = "its rows" if had is None else f"its {had:,} row{'s' * (had != 1)}"
    if ready.params.mode == "append":
        return f"add the query's rows to {name}, which keeps {rows}"
    return (
        f"put the query's rows and its {its} in {name}, in place of {rows}, which stay readable as "
        f"{name}@{ready.version}"
    )


def _no_rows(ready: _Ready, report: Mapping[str, Any]) -> Issue:
    """NO_ROWS: a query that gives none is no mistake, and may well be one."""
    name, mode = ready.found.ref.name, ready.params.mode
    if mode == "replace":
        said, hint = f"{name} is empty now", f"Bring its rows back with: {report['restore']}"
    elif mode == "append":
        said, hint = f"{name} has the rows it had", "Look at the query's WHERE and its joins."
    else:
        said = f"{name} was made with its columns and no row"
        hint = (
            "Look at the query, then write it again with mode replace, or drop the table: toft "
            f"dataset drop {name}"
        )
    return Issue(NO_ROWS, f"the query gives no rows: {said}", hint)


@contextlib.contextmanager
def _hints_for_a_query(ref: refs.TableRef) -> Iterator[None]:
    """What a write refuses of a table that is passed to it, said of a query's columns."""
    try:
        yield
    except HandlerError as exc:
        raise _with_query_hint(ref, Issue.from_error(exc)).to_error() from None


_OVERWRITE = "--mode overwrite"  # dataset.write's word, in the hints of what it refuses


def _with_query_hint(ref: refs.TableRef, issue: Issue) -> Issue:
    """`issue` with what can be done about it in a query."""
    match issue.code:
        case "TYPE_NOT_IN_DELTA":
            hint = (
                "Give each of them another type in the query, such as CAST(a AS VARCHAR) AS a, or "
                "leave it out."
            )
        case "DUPLICATE_COLUMNS":
            hint = "Give one of each pair a name of its own in the query, with AS, or leave it out."
        case "SCHEMA_MISMATCH":
            hint = (
                "Let the query give the table's columns, each by its name (see them with: toft "
                f"dataset show {ref.name}). Or take mode replace, which gives the table the "
                "query's columns too; its older versions stay readable."
            )
        case "VALUE_DOES_NOT_FIT" if _OVERWRITE in (issue.hint or ""):
            hint = (
                "Leave such rows out in the query, or CAST the column to a type that holds them, "
                "DECIMAL(38, 0) or VARCHAR say. A table that is there takes another type with mode "
                "replace alone; its older versions stay readable."
            )
        case _:
            hint = (issue.hint or "").replace(_OVERWRITE, "mode replace") or None
    return dataclasses.replace(issue, hint=hint)


HANDLERS: tuple[type[Handler], ...] = (WriteQuery,)
