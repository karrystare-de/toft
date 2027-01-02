"""Run history: one row per recorded run in the tenant's `catalogs/runs.sqlite`, and the log
of each call (what it wrote to stderr) beside it.

A row is written as `running` when the run starts and updated when it ends. A process that dies
mid-run leaves `running` behind; readers show such a row as `interrupted` once its process
(`pid` and `process_started`: a pid is used again) is gone, or once its session is finished
(`end_session` gives it an end and a failed result contract, INTERRUPTED). Params arrive
sanitized and results as history keeps them (the handler's `history_keys`, every issue
redacted) from the Dispatcher, and so does the log: redacted and cut to its end. Logs older
than `RunsConfig.keep_log_days` are pruned whenever a new one is kept; the run's row stays."""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal, Protocol, Self, get_args

from toft.contracts import ExecutionResult, Issue
from toft.core import ages
from toft.core.ages import parse_moment, stamp
from toft.core.catalog import Catalog, CatalogPaths
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.kept import other_types
from toft.core.level_copy import caught_running
from toft.core.processes import Liveness, ProcessIdentity, liveness, own_start
from toft.dispatch import Level, OpenedBy, RunLog, RunStart, failed_result
from toft.runs.finding import finds

# A run's status as readers show it. A row stores every one but `interrupted`: a `running`
# row whose process is gone, or that ended with its session (`status_of`).
RunStatus = Literal["running", "interrupted", "success", "partial", "failed", "cancelled"]
STATUSES: tuple[str, ...] = get_args(RunStatus)
RUNNING, INTERRUPTED, CANCELLED = "running", "interrupted", "cancelled"
STORED = tuple(s for s in STATUSES if s != INTERRUPTED)
JOB_CANCELLED = "JOB_CANCELLED"  # the error of a job's call that `runs.cancel` ended
LIVE = (RUNNING, INTERRUPTED)  # both stored as `running`; told apart by the process
LEVELS: tuple[str, ...] = get_args(Level)


def _sql_in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


MAX_JSON_BYTES = 64 * 1024  # stored params larger than this keep a marker only
MIB = 1024 * 1024


def at_of(run: str) -> str:
    """When `run` counts, wherever that is asked: at its end, and while it runs at its start."""
    return f"coalesce({run}.finished_at, {run}.started_at)"


def _text_at(column: str, key: str) -> str:
    """The text under `key` in a column of JSON: nothing of another type is told, nor of a text
    that is no JSON."""
    return (
        f"CASE WHEN json_valid({column}) AND json_type({column}, '{key}') = 'text'"
        f" THEN json_extract({column}, '{key}') END"
    )


# What a run was of, for `runs.ran`: the `id` that its report kept, else the `name` it was asked
# for. Names and ids alone, and never a bound value: both stand in the run's own row, as history
# keeps them. An index has it, so a statement says it in the same words (SQLite compares them).
OF = f"coalesce({_text_at('result_json', '$.report.id')}, {_text_at('params_json', '$.name')})"

BEGAN = "unixepoch(started_at)"


def _touched(name: str, when: str, *, before: str = "") -> str:
    """The trigger that keeps `touched` when a run's artifacts, or its times, are written."""
    return f"""CREATE TRIGGER {name} AFTER {when} ON runs
        WHEN new.safety_tier != 'S0' AND new.artifacts_json != '[]' BEGIN{before}
        INSERT OR IGNORE INTO touched SELECT value, {at_of("new")}, new.id
            FROM json_each(new.artifacts_json) WHERE type = 'text';
        END"""


# what `touched` holds of a history's runs
_TOUCHES = f"""SELECT each.value, {at_of("runs")}, runs.id FROM runs, json_each(
            CASE WHEN json_valid(artifacts_json) THEN artifacts_json ELSE '[]' END) each
        WHERE safety_tier != 'S0' AND artifacts_json != '[]' AND each.type = 'text'"""
_NO_LONGER = f"""
        DELETE FROM touched WHERE run_id = old.id AND at = {at_of("old")}
            AND artifact IN (SELECT value FROM json_each(old.artifacts_json));"""

_TOUCHED_BY = {
    "runs_touched_new": _touched("runs_touched_new", "INSERT"),
    "runs_touched_ended": _touched(
        "runs_touched_ended", "UPDATE OF artifacts_json, finished_at", before=_NO_LONGER
    ),
}


MIGRATIONS = (
    f"""
    CREATE TABLE runs (
        id TEXT PRIMARY KEY,
        operation TEXT NOT NULL,
        module TEXT NOT NULL,
        safety_tier TEXT NOT NULL,
        tenant TEXT,
        level TEXT NOT NULL CHECK (level IN ({_sql_in(LEVELS)})),
        environment TEXT,
        parent_run_id TEXT,
        caller TEXT,
        session_id TEXT,
        status TEXT NOT NULL CHECK (status IN ({_sql_in(STORED)})),
        pid INTEGER,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        params_json TEXT NOT NULL,
        result_json TEXT,
        artifacts_json TEXT NOT NULL DEFAULT '[]',
        log_written INTEGER
    );
    CREATE INDEX runs_started_at ON runs (started_at);
    CREATE INDEX runs_parent ON runs (parent_run_id);
    CREATE TABLE logs (
        run_id TEXT PRIMARY KEY REFERENCES runs (id) ON DELETE CASCADE,
        text TEXT NOT NULL,
        written INTEGER NOT NULL,
        cut INTEGER NOT NULL,
        kept_at TEXT NOT NULL
    );
    CREATE INDEX logs_kept_at ON logs (kept_at)
    """,
    # what opened the run's session, and the runtime it ran in (its ticket's: an operation of
    # its own may report a `runtime` too), each to filter on and count
    """
    ALTER TABLE runs ADD COLUMN opened_by TEXT;
    ALTER TABLE runs ADD COLUMN notebook TEXT;
    ALTER TABLE runs ADD COLUMN runtime TEXT;
    UPDATE runs SET runtime = json_extract(result_json, '$.report.runtime')
        WHERE json_valid(result_json)
        AND json_extract(result_json, '$.report.ticket_id') IS NOT NULL;
    CREATE INDEX runs_told_apart ON runs (parent_run_id, status, module, environment,
        runtime, opened_by, pid, finished_at, started_at);
    CREATE INDEX runs_by_status ON runs (status, id)
    """,
    # the run that handed this call over (a saved query's fetch_many, for the db cursor it
    # opened): neither is the other's child
    """
    ALTER TABLE runs ADD COLUMN handed_by TEXT;
    CREATE INDEX runs_handed_by ON runs (handed_by) WHERE handed_by IS NOT NULL
    """,
    # the run a re-run repeats; the params that held a value JSON has no type for, which are
    # kept as its text (NULL: none); and the presets: a call saved under a name, which its
    # artifact has (its id), with its params as history keeps a run's
    """
    ALTER TABLE runs ADD COLUMN rerun_of TEXT;
    ALTER TABLE runs ADD COLUMN other_types_json TEXT;
    CREATE TABLE presets (
        id TEXT PRIMARY KEY,
        operation TEXT NOT NULL,
        params_json TEXT NOT NULL,
        saved_at TEXT NOT NULL
    )
    """,
    # when the run's process started, beside its pid, which Windows gives to another process
    # within seconds (NULL: a run kept before this, told by its pid alone)
    """
    ALTER TABLE runs ADD COLUMN process_started TEXT;
    DROP INDEX runs_told_apart;
    CREATE INDEX runs_told_apart ON runs (parent_run_id, status, module, environment,
        runtime, opened_by, pid, process_started, finished_at, started_at)
    """,
    # an operation's runs, the newest first (`runs.latest`)
    "CREATE INDEX runs_by_operation ON runs (operation, id)",
    # the preset whose call the run made, by its artifact's id
    """
    ALTER TABLE runs ADD COLUMN preset TEXT;
    CREATE INDEX runs_of_preset ON runs (preset, id) WHERE preset IS NOT NULL
    """,
    # the runs of each artifact that one changed, in the order they count (`runs.touching`): the
    # triggers keep it, whichever way a run's artifacts are written. It is filled in its own
    # order, which takes a quarter of the time: 400,000 runs in 2 s
    f"""
    CREATE TABLE touched (
        artifact TEXT NOT NULL,
        at TEXT NOT NULL,
        run_id TEXT NOT NULL,
        PRIMARY KEY (artifact, at, run_id)
    ) STRICT, WITHOUT ROWID;
    INSERT OR IGNORE INTO touched
        {_TOUCHES}
        ORDER BY 1, 2, 3;
    {_TOUCHED_BY["runs_touched_new"]};
    {_TOUCHED_BY["runs_touched_ended"]}
    """,
    # whether a person asked for the run and read its answer at once, in a terminal or on a page
    # (0: a script, a notebook, or a command that nobody sees; NULL: a run kept before this)
    "ALTER TABLE runs ADD COLUMN typed INTEGER",
    # what each run was of (`runs.ran`) and the notebook that made it, so that a list of thousands
    # of things says how often each ran, when last and from where, without a look at every run.
    # When it began is a number there: a sixth of what its text takes
    f"CREATE INDEX runs_of ON runs (operation, {OF}, notebook, {BEGAN})",
)


@dataclass(frozen=True, kw_only=True)
class RunsConfig(ModuleConfig):
    """How run history keeps each call's log."""

    max_log_bytes: int = field(
        default=MIB,
        metadata={
            "help": "The most of a call's log that is kept: the end of what it wrote to "
            "stderr, in bytes (default 1 MiB, 1048576). 0 keeps no log."
        },
    )
    keep_log_days: int = field(
        default=30,
        metadata={
            "help": "Days a log is kept; an older one is pruned, and its run stays in the "
            "history (default 30)."
        },
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.max_log_bytes < 0:
            raise _bad_config("max_log_bytes", "0 or more (0 keeps no log), e.g. 1048576")
        if self.keep_log_days < 1:
            raise _bad_config("keep_log_days", "1 or more, e.g. 30")


def _bad_config(name: str, wanted: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_CONFIG",
        f"RunsConfig.{name} is out of range",
        f"Set `{name}` to {wanted}.",
    )


@dataclass(frozen=True, kw_only=True)
class RunRow:
    """A row of `runs`, as SQLite holds it."""

    id: str
    operation: str
    module: str
    safety_tier: str
    tenant: str | None
    level: str
    environment: str | None
    parent_run_id: str | None
    caller: str | None
    session_id: str | None
    status: str
    pid: int | None
    started_at: str
    finished_at: str | None
    params_json: str
    result_json: str | None
    artifacts_json: str
    log_written: int | None
    opened_by: OpenedBy | None
    notebook: str | None
    runtime: str | None
    handed_by: str | None
    rerun_of: str | None
    other_types_json: str | None
    process_started: str | None
    preset: str | None
    typed: int | None


@dataclass(frozen=True, kw_only=True)
class PresetRow:
    """A row of `presets`: the call a preset makes, under its artifact's id."""

    id: str
    operation: str
    params_json: str
    saved_at: str


@dataclass(frozen=True, kw_only=True)
class ListedRow(RunRow):
    """A run as `runs.list` reads it: with how many child runs it has, the operation of the
    run it is a child of, and the params of the one that handed it over."""

    children: int
    parent_operation: str | None
    handing_params_json: str | None


@dataclass(frozen=True, kw_only=True)
class TreeRow(RunRow):
    """A child run as `runs.show` reads it: how many levels below the run shown."""

    depth: int


@dataclass(frozen=True, kw_only=True)
class LogRow:
    """A row of `logs`: a call's log as `RunLog` gave it, and when it was kept."""

    run_id: str
    text: str
    written: int
    cut: int
    kept_at: str


@dataclass(frozen=True, kw_only=True)
class LiveRun:
    """A run that has no end, by what tells whether it goes on."""

    id: str
    operation: str
    session_id: str | None
    status: str
    pid: int | None
    process_started: str | None
    started_at: str
    finished_at: str | None


class RunCatalog(Catalog):
    NAME = "runs"
    MIGRATIONS = MIGRATIONS
    # a pruned log is overwritten on disk, not left in free pages for a reader of the file
    SECURE_DELETE = True

    def _prepare(self, con: sqlite3.Connection) -> None:
        con.create_function("finds", 6, finds, deterministic=True)
        super()._prepare(con)

    def carry_over(self, today: Self | None) -> None:
        """A run that was running when the backup was made (the backup's own) has an end that
        nobody knows: it is ended as cut short. The runs of this process go on, the restore's
        own among them, so today's history hands them over."""
        moment = utc_now()
        with self.transaction():
            for run in _not_ended(self):
                cut = failed_result(run.operation, caught_running(), run_id=run.id)
                _interrupt(self, cut, moment)
            if today is not None:
                # by its start too: a pid is used again, and an earlier process may have left
                # a run `running` under it (NULL: one of a toft that kept no start)
                mine = (
                    "status = ? AND finished_at IS NULL AND pid = ? AND process_started IN (?, '')"
                )
                self.take_rows(today, "runs", mine, (RUNNING, os.getpid(), own_start()))

    def count(self) -> int:
        return self._number("SELECT count(*) AS n FROM runs")

    def _number(self, sql: str, *params: str) -> int:
        (row,) = self.query(sql, params)
        return int(next(iter(row.values())) or 0)

    def pragma(self, name: str) -> int:
        return self._number(f"PRAGMA {name}")

    def size(self) -> int:
        """How many bytes the file has, what is free in it too."""
        return self.pragma("page_count") * self.pragma("page_size")

    def log_bytes(self) -> int:
        """How many bytes the logs take, by what the runs say of theirs: to add up the texts would
        read them all."""
        return self._number(
            "SELECT sum(r.log_written - l.cut) FROM logs l JOIN runs r ON r.id = l.run_id"
        )

    def ended_before(self, moment: str) -> int:
        return self._number("SELECT count(*) FROM runs WHERE finished_at < ?", moment)

    def live(self) -> list[LiveRun]:
        """The runs that have no end, the oldest first: they go on, or their process is gone."""
        return self.query(
            "SELECT id, operation, session_id, status, pid, process_started, started_at, "
            "finished_at FROM runs WHERE status = ? AND finished_at IS NULL ORDER BY id",
            (RUNNING,),
            row=LiveRun,
        )

    def logs_of_none(self) -> int:
        """How many logs there are whose run is gone. A run takes its log with it, but for a
        program that deletes in the file by itself."""
        return self._number(
            "SELECT count(*) FROM logs WHERE NOT EXISTS (SELECT 1 FROM runs WHERE id = run_id)"
        )

    def drop_logs_of_none(self) -> None:
        self.execute("DELETE FROM logs WHERE NOT EXISTS (SELECT 1 FROM runs WHERE id = run_id)")
        self.empty_log()

    def touched_problem(self) -> str | None:
        """What is out of step in `touched`, the index of which run changed what; None when it is
        what the runs say."""
        there = self.query("SELECT name FROM sqlite_master WHERE type = 'trigger'")
        if not _TOUCHED_BY.keys() <= {row["name"] for row in there}:
            return "nothing keeps it any more"
        lost = self._number(f"SELECT count(*) FROM ({_TOUCHES} EXCEPT SELECT * FROM touched)")
        if lost:
            return f"it lacks {lost} of them"
        more = self._number(f"SELECT count(*) FROM (SELECT * FROM touched EXCEPT {_TOUCHES})")
        return f"it has {more} that the runs don't" if more else None

    def touched_anew(self) -> None:
        with self.transaction():
            self.execute("DELETE FROM touched")
            self.execute(f"INSERT OR IGNORE INTO touched {_TOUCHES} ORDER BY 1, 2, 3")
            for name, trigger in _TOUCHED_BY.items():
                self.execute(f"DROP TRIGGER IF EXISTS {name}")
                self.execute(trigger)

    def preset(self, artifact: str) -> PresetRow | None:
        return self.one("SELECT * FROM presets WHERE id = ?", (artifact,), row=PresetRow)

    def presets(self) -> dict[str, PresetRow]:
        """Every preset's call, by its artifact's id."""
        return {row.id: row for row in self.query("SELECT * FROM presets", row=PresetRow)}

    def last_of_presets(self) -> dict[str, RunRow]:
        """The newest run of each preset that has made one, by its artifact's id."""
        newest = "SELECT max(rowid) FROM runs WHERE preset IS NOT NULL GROUP BY preset"
        rows = self.query(f"SELECT * FROM runs WHERE rowid IN ({newest})", row=RunRow)
        return {row.preset: row for row in rows if row.preset is not None}

    def save_preset(self, row: PresetRow, *, replace: bool) -> bool:
        """Keep a preset's call; False, changing nothing, when its artifact has one already
        and `replace` is not set. One statement, so of two saves at once one is told."""
        kept = self.query(
            "INSERT INTO presets (id, operation, params_json, saved_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (id) DO UPDATE SET operation = excluded.operation, "
            "params_json = excluded.params_json, saved_at = excluded.saved_at WHERE ? "
            "RETURNING id",
            (row.id, row.operation, row.params_json, row.saved_at, replace),
        )
        return bool(kept)


def utc_now() -> datetime:
    return ages.now()


def log_cutoff(now: datetime, keep_log_days: int) -> str:
    """The time before which a kept log is pruned."""
    return stamp(now - timedelta(days=keep_log_days))


def _fit(value: Any) -> Any:
    size = len(json.dumps(value, default=str).encode("utf-8"))
    return value if size <= MAX_JSON_BYTES else {"truncated": True, "bytes": size}


@dataclass
class MadeAgain:
    """The call a re-run or a preset makes (`operation`), for the store to know its run by: the
    run it repeats (`rerun_of`), or the preset's artifact (`preset`), and the run it got
    (`run_id`), None for one that history leaves out."""

    operation: str
    rerun_of: str | None = None
    preset: str | None = None
    run_id: str | None = None


# set while `runs.rerun` or `runs.preset_run` makes its call, which is no child in history: it
# is the run a person asked for
MAKING: ContextVar[MadeAgain | None] = ContextVar("toft-runs-making", default=None)


class _Kept(threading.local):
    """What a thread is in while it keeps the history open: the block's end (`until`), and the
    `catalog` once an event needed it."""

    until: contextlib.ExitStack | None = None
    catalog: RunCatalog | None = None


class RunHistory:
    """The RunStore a tenant session injects (`ModuleSpec.run_store`, through
    `for_session`). Each event opens the catalog briefly, or uses the one its thread has
    `kept_open`, and is written at once, so the store works from any thread and holds no lock
    between two events. `clock` gives the time each event is stamped with (tests pass their
    own)."""

    def __init__(
        self,
        tenant: CatalogPaths,
        config: RunsConfig,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self.tenant = tenant
        self.max_log_bytes = config.max_log_bytes
        self.keep_log_days = config.keep_log_days
        self._clock = clock
        self._kept = _Kept()

    @classmethod
    def for_session(cls, tenant: CatalogPaths, config: ModuleConfig) -> RunHistory:
        """The store of `tenant`'s history, with the session's config for this module."""
        if not isinstance(config, RunsConfig):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_CONFIG",
                f"the config for module 'runs' is a {type(config).__name__}",
                "Pass a RunsConfig for module `runs`: toft.init(runs=RunsConfig(...)).",
            )
        return cls(tenant, config)

    def _now(self) -> str:
        return stamp(self._clock())

    @contextlib.contextmanager
    def kept_open(self) -> Iterator[None]:
        """Keep the catalog open for this thread's events in the block, from the first one on: to
        open and close it takes most of a short run's time. Each event is written at once, and
        nothing is locked between two."""
        if self._kept.until is not None:
            yield
            return
        with contextlib.ExitStack() as until:
            self._kept.until = until
            try:
                yield
            finally:
                self._kept.until = self._kept.catalog = None

    @contextlib.contextmanager
    def _catalog(self) -> Iterator[RunCatalog]:
        if self._kept.until is None:
            with RunCatalog.for_tenant(self.tenant) as cat:
                yield cat
            return
        if self._kept.catalog is None:
            catalog = RunCatalog.for_tenant(self.tenant)
            self._kept.catalog = self._kept.until.enter_context(catalog.kept())
        cat = self._kept.catalog
        try:
            yield cat
        except BaseException:
            cat.close()  # it may be the connection that failed: the next event has a new one
            raise

    def started(self, run: RunStart) -> None:
        opener = run.opener
        making = MAKING.get()
        # not a run that the call made again makes itself
        if making is not None and (making.run_id or making.operation != run.operation):
            making = None
        with self._catalog() as cat:
            cat.execute(
                "INSERT INTO runs (id, operation, module, safety_tier, tenant, level, "
                "environment, parent_run_id, caller, session_id, status, pid, started_at, "
                "params_json, opened_by, notebook, handed_by, rerun_of, other_types_json, "
                "process_started, preset, typed) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (id) DO NOTHING",  # a runtime's run, imported before a crash
                (
                    run.run_id,
                    run.operation,
                    run.module,
                    run.safety_tier,
                    run.tenant,
                    run.level,
                    run.environment,
                    run.parent_run_id,
                    run.caller,
                    run.session_id,
                    RUNNING,
                    os.getpid(),
                    stamp(run.started_at) if run.started_at else self._now(),
                    json.dumps(_fit(run.params), default=str),
                    opener.kind if opener else None,
                    opener.notebook if opener else None,
                    run.handed_by,
                    making.rerun_of if making is not None else None,
                    json.dumps(other) if (other := other_types(run.params)) else None,
                    own_start(),
                    making.preset if making is not None else None,
                    int(opener.typed) if opener else None,
                ),
            )
        if making is not None:
            making.run_id = run.run_id

    def param_dropped(self, run_id: str, param: str) -> None:
        """Make null a param of run `run_id` that it has no use for (`Planner.day_unused`)."""
        with self._catalog() as cat, cat.transaction():
            row = cat.one("SELECT params_json FROM runs WHERE id = ?", (run_id,))
            params = json.loads(row["params_json"]) if row is not None else {}
            if param in params:  # not those that were too long to keep
                cat.execute(
                    "UPDATE runs SET params_json = ? WHERE id = ?",
                    (json.dumps({**params, param: None}), run_id),
                )

    def finished(
        self, result: ExecutionResult, *, log: RunLog | None = None, at: datetime | None = None
    ) -> None:
        body = result.to_dict()
        self._ended(
            result.run_id,
            result.status.value,
            json.dumps(_fit(body), default=str),
            json.dumps(list(result.artifacts)),
            log,
            at,
            # where an executor ran it, never a `runtime` the operation reports of its own
            result.report.get("runtime") if "runtime" in result.executor_keys else None,
            by_job=result.errors[0].code if result.errors else None,
        )

    def cancelled(
        self,
        run_id: str,
        reason: str,
        *,
        log: RunLog | None = None,
        worker_log: RunLog | None = None,
        at: datetime | None = None,
        report: Mapping[str, Any] | None = None,
        warnings: Sequence[Issue] = (),
    ) -> None:
        """Record run `run_id` cancelled, for `reason`; `report`: what its history keeps of
        it all the same (where a job ran); `warnings`: what it left. One cancelled already stays as
        it is; a log kept before stays when `log` is None. `worker_log`: what a job's worker wrote,
        kept when main keeps no log of the job: main's has its own lines too, whichever comes
        first."""
        body: dict[str, Any] = {"status": "cancelled", "reason": reason}
        if report:
            body["report"] = report
        if warnings:
            body["warnings"] = [issue.to_dict() for issue in warnings]
        runtime = (report or {}).get("runtime")
        self._ended(run_id, "cancelled", json.dumps(body), None, log, at, runtime, worker_log)

    def _ended(
        self,
        run_id: str,
        status: str,
        result_json: str,
        artifacts_json: str | None,
        log: RunLog | None,
        at: datetime | None,
        runtime: str | None,
        worker_log: RunLog | None = None,
        by_job: str | None = None,
    ) -> None:
        moment = self._clock()  # the run's end, unless it came with its own; prunes logs
        ended = (run_id, status, result_json, artifacts_json, runtime, at or moment)
        with self._catalog() as cat:
            with cat.transaction():
                if by_job == JOB_CANCELLED and _started_a_job(cat, run_id):
                    ended = (run_id, CANCELLED, *ended[2:])
                if log is None and worker_log is not None and not _log_known(cat, run_id):
                    log = worker_log
                pruned = self._update(cat, *ended, log, moment)
            if pruned:
                cat.empty_log()

    def _update(
        self,
        cat: RunCatalog,
        run_id: str,
        status: str,
        result_json: str,
        artifacts_json: str | None,
        runtime: str | None,
        finished_at: datetime,
        log: RunLog | None,
        moment: datetime,
    ) -> int:
        """Record the run's end and keep its log; how many old logs were pruned. The first end it
        gets stays, its log too, as a job's end may be told twice; but a cancel stands over any. One
        cancelled already (`toft runs cancel`) stays cancelled: only its log is kept, and what it
        warns of, as whoever was first may not have known what the job left in a table."""
        result_json = _with_warnings(cat, run_id, status, result_json)
        ended = cat.execute(
            "UPDATE runs SET status = ?, finished_at = ?, result_json = ?, "
            "artifacts_json = coalesce(?, artifacts_json), runtime = coalesce(?, runtime) "
            "WHERE id = ? AND (status = 'running' OR (? = 'cancelled' AND status != ?)) "
            "RETURNING id",
            (status, stamp(finished_at), result_json, artifacts_json, runtime, run_id)
            + (status, status),
        )
        if not ended and not cat.query(
            "SELECT id FROM runs WHERE id = ? AND status = 'cancelled'", (run_id,)
        ):
            return 0
        if log is None:
            return 0
        cat.execute("UPDATE runs SET log_written = ? WHERE id = ?", (log.written, run_id))
        return self._keep(cat, run_id, log, moment) if log.written else 0

    def _keep(self, cat: RunCatalog, run_id: str, log: RunLog, moment: datetime) -> int:
        """Keep `log` for `run_id`, and prune the logs older than `keep_log_days`: how many."""
        cat.execute(
            "INSERT OR REPLACE INTO logs (run_id, text, written, cut, kept_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (run_id, log.text, log.written, log.cut, stamp(moment)),
        )
        pruned = cat.execute(
            "DELETE FROM logs WHERE kept_at < ? RETURNING run_id",
            (log_cutoff(moment, self.keep_log_days),),
        )
        return len(pruned)


def _with_warnings(cat: RunCatalog, run_id: str, status: str, result_json: str) -> str:
    """The result of an end of run `run_id` that is told again, one of the two a cancel: with the
    warnings of both. The one that stays, where that is the first, gets them here."""
    row = cat.one("SELECT status, result_json FROM runs WHERE id = ?", (run_id,))
    if row is None or row["status"] == RUNNING or "cancelled" not in (row["status"], status):
        return result_json
    kept, given = json.loads(row["result_json"] or "{}"), json.loads(result_json)
    before = list(kept.get("warnings") or ())
    more = [issue for issue in given.get("warnings") or () if issue not in before]
    if row["status"] == "cancelled" and more:
        cat.execute(
            "UPDATE runs SET result_json = ? WHERE id = ?",
            (json.dumps({**kept, "warnings": [*before, *more]}), run_id),
        )
    return json.dumps({**given, "warnings": [*before, *more]}) if before else result_json


def _started_a_job(cat: RunCatalog, run_id: str) -> bool:
    """Whether a call in a runtime is a part of the run: when that is cancelled, so is the run."""
    made = "SELECT id FROM runs WHERE parent_run_id = ? AND runtime IS NOT NULL LIMIT 1"
    return bool(cat.query(made, (run_id,)))


def _log_known(cat: RunCatalog, run_id: str) -> bool:
    """Whether what the run wrote is recorded: a log, or that it wrote none."""
    known = "SELECT 1 FROM runs WHERE id = ? AND log_written IS NOT NULL"
    return bool(cat.execute(known, (run_id,)))


class Stored(Protocol):
    """What a stored status is told by: a run's row, or a group of them."""

    @property
    def status(self) -> str: ...
    @property
    def pid(self) -> int | None: ...
    @property
    def process_started(self) -> str | None: ...
    @property
    def finished_at(self) -> str | None: ...


def process_runs(pid: int | None, started: str | None) -> bool:
    """Whether a run's process still runs: it has the pid, and began when that one did. By the
    pid alone where its start isn't known. One that can't be told may run."""
    return liveness(ProcessIdentity(pid or 0, started or "")) is not Liveness.GONE


def status_of(row: Stored, runs: Callable[[int | None, str | None], bool] = process_runs) -> str:
    """The stored status, or `interrupted` for a `running` row that ended with its session
    (it has an end) or whose process is gone. Who reads many rows passes a `runs` that looks
    each process up once (`cache(process_runs)`)."""
    if row.status != RUNNING:
        return row.status
    ended = row.finished_at is not None
    return INTERRUPTED if ended or not runs(row.pid, row.process_started) else RUNNING


# the result of a run its finished session left running
def interrupted_result(run_id: str, operation: str, session: str) -> ExecutionResult:
    """The result contract of a run its finished session left `running`: failed, as
    INTERRUPTED (the CLI's code for a run stopped part way)."""
    error = HandlerError(
        ErrorCategory.EXTERNAL,
        "INTERRUPTED",
        f"the run never finished: its process was gone when session {session} was finished",
        "It stopped part way: look at what it wrote first, if it writes, then run it again "
        "(toft runs show shows its params).",
    )
    return failed_result(operation, error, run_id=run_id)


def left_result(run_id: str, operation: str) -> ExecutionResult:
    """The result contract of a run that nobody was left to end."""
    error = HandlerError(
        ErrorCategory.EXTERNAL,
        "INTERRUPTED",
        "the run never finished: its process was gone, and no session was left to say so",
        "It stopped part way: look at what it wrote first, if it writes, then run it again "
        "(toft runs show shows its params).",
    )
    return failed_result(operation, error, run_id=run_id)


def never_began_result(run_id: str, operation: str) -> ExecutionResult:
    """The result contract of the run of a job whose main died before it had sent the job to
    its worker: INTERRUPTED too, but nothing of it ran."""
    error = HandlerError(
        ErrorCategory.EXTERNAL,
        "INTERRUPTED",
        "the job never began: the session that started it was gone before its worker had the call",
        "Nothing of it ran. Run it again (toft runs show shows its params).",
    )
    return failed_result(operation, error, run_id=run_id)


@dataclass(frozen=True)
class LeftRun:
    """A run that never got an end; `dry_run`: it was called so."""

    id: str
    operation: str
    dry_run: bool


def end_session(
    cat: RunCatalog, session: str, moment: datetime, keep: Sequence[str] = ()
) -> list[LeftRun]:
    """End each run session `session` left `running` at `moment`, with its result contract
    (`interrupted_result`), so readers show it `interrupted` whatever process now has its
    pid: those runs. The ones in `keep` (its jobs still running) go on."""
    with cat.transaction():
        left = [run for run in _not_ended(cat, "session_id", session) if run.id not in keep]
        for run in left:
            _interrupt(cat, interrupted_result(run.id, run.operation, session), moment)
    return left


def end_left(cat: RunCatalog, ids: Sequence[str]) -> list[LeftRun]:
    """End the runs of `ids` that still have no end, whose process and session are gone: those
    runs. Each ends when the last run that it made did, or else as it began: when it was cut
    short nobody knows, and at this moment it would show as new."""
    with cat.transaction():
        left = [run for run in _not_ended(cat) if run.id in set(ids)]
        for run in reversed(left):  # a child before its parent
            row = cat.one(
                "SELECT max(r.started_at, coalesce((SELECT max(finished_at) FROM runs "
                "WHERE parent_run_id = r.id), '')) AS at FROM runs r WHERE r.id = ?",
                (run.id,),
            )
            assert row is not None
            _interrupt(cat, left_result(run.id, run.operation), parse_moment(row["at"], "at"))
    return left


def end_unbegun(cat: RunCatalog, run_id: str, moment: datetime) -> list[LeftRun]:
    """End run `run_id`, a job's that never began, at `moment` (`never_began_result`), so
    readers show it `interrupted`: that run, or none when it had ended."""
    with cat.transaction():
        left = _not_ended(cat, "id", run_id)
        for run in left:
            _interrupt(cat, never_began_result(run.id, run.operation), moment)
    return left


def _not_ended(
    cat: RunCatalog, column: Literal["id", "session_id"] | None = None, value: str = ""
) -> list[LeftRun]:
    """The runs that never got an end: those with `value` in `column`, or every one."""
    of = "" if column is None else f" AND {column} = ?"
    left = cat.query(
        "SELECT id, operation, CASE WHEN json_valid(params_json) "
        "THEN json_extract(params_json, '$.dry_run') END AS dry_run FROM runs "
        f"WHERE status = ? AND finished_at IS NULL{of}",
        (RUNNING,) if column is None else (RUNNING, value),
    )
    return [LeftRun(row["id"], row["operation"], row["dry_run"] == 1) for row in left]


def _interrupt(cat: RunCatalog, result: ExecutionResult, moment: datetime) -> None:
    """End `result`'s run, one `_not_ended`, at `moment` with it, its stored status left
    `running`: what readers show as `interrupted`."""
    cat.execute(
        "UPDATE runs SET finished_at = ?, result_json = ? WHERE id = ?",
        (stamp(moment), json.dumps(_fit(result.to_dict()), default=str), result.run_id),
    )


def job_running(
    cat: RunCatalog, run_id: str, worker: ProcessIdentity, runtime: str | None = None
) -> bool:
    """Run `run_id` is a job, run by `worker` in `runtime`: it shows as running while that
    process lives, though main, which started it, is gone. Whether it was running."""
    found = cat.execute(
        "UPDATE runs SET pid = ?, process_started = ?, runtime = coalesce(?, runtime) "
        "WHERE id = ? AND status = ? RETURNING id",
        (worker.pid, worker.started, runtime, run_id, RUNNING),
    )
    return bool(found)
