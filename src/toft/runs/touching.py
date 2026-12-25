"""`runs.touching`: the last runs that changed some artifacts, by groups of them. A module that
gathers things (the work plugin's initiatives) asks it what moved last in each, for a whole list in
one read. `runs.named` says what some runs are, by their ids.

A run changed an artifact when it says it touched it and isn't one that only reads (S0). Left out
are those that were called with `dry_run`, those that were undone since (a `MODULE.undo` that names
the run), and those the caller leaves out: by operation (`*.rename`), and by what their report says
under a key (`{"*": {"changed": 0}}`: nothing changed). `asked_for` are those of them that count all
the same when a person called them, not another run. A child run tells what it changed, and its
parent the rest.

A run counts at its end, and while it runs at its start: that is the order of the `touched` table
(`toft.runs.catalog`), and the `at` given with it. So it takes the same time however long the
history is, and the newest alone is the newest of many."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from fnmatch import fnmatchcase
from functools import cache, partial
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.personal import (
    PERSONAL,
    PREFIX,
    from_tenant,
    level_catalog,
    own_part,
    personal_part,
)
from toft.core.search import check_limit
from toft.core.tenant import TenantContext
from toft.dispatch import Outcome, Request
from toft.runs.catalog import RunCatalog, RunRow, at_of, process_runs, status_of
from toft.runs.listing import HISTORY_KEY, about
from toft.runs.reading import Read, Report, invalid

UPGRADE = f"toft --tenant {PERSONAL} runs list"
UNDO = ".undo"
UNDONE_MAX = 10_000  # the runs a level undid that are looked at, twice: SQLite binds 32,766


@dataclass(frozen=True, kw_only=True)
class TouchingParams(Params):
    artifacts: dict[str, list[str]] = field(
        metadata={"help": "Groups of artifacts' ids, each under a key of the caller's."}
    )
    leave_out: dict[str, dict[str, Any]] = field(
        default_factory=dict,
        metadata={
            "help": "Operations, `*` for any part of a name, whose runs don't count: all of them, "
            "or those whose report has these values under these keys (a list: one of them)."
        },
    )
    asked_for: list[str] = field(
        default_factory=list,
        metadata={
            "help": "Operations among those left out that do count when they were asked for: "
            "when no other run made theirs."
        },
    )
    tell: list[str] = field(
        default_factory=list,
        metadata={"help": "Keys of a run's report to give with it, as history keeps them."},
    )
    limit: int = field(default=1, metadata={"help": "At most this many runs of each group."})


class Histories:
    """The run histories one call reads: its level's own and, from a tenant, personal's, for what
    it names with `personal:`. One that can't be read is left out, and a warning says so: who asks
    has other things to show, and its links say as much of them as they can."""

    def __init__(self, tenant: TenantContext | None) -> None:
        assert tenant is not None  # run history is a level's
        self.tenant = tenant
        self.left_out: dict[bool, Issue] = {}  # by whether it is personal's

    @property
    def warnings(self) -> tuple[Issue, ...]:
        return tuple(self.left_out.values())

    def read[T](self, personal: bool, read: Callable[[RunCatalog], T]) -> T | None:
        """What `read` gives of a level's history; None when it has none yet, or can't be read."""
        try:
            catalog = level_catalog(RunCatalog, self.tenant, UPGRADE, personal=personal)
            if catalog is None:
                return None
            with catalog:
                return read(catalog)
        except HandlerError as exc:
            whose = PERSONAL if personal else self.tenant.name
            message = f"{whose}'s run history is left out: {exc.message}"
            self.left_out[personal] = Issue(exc.code, message, exc.hint, exc.category)
            return None

    def by_level(self, ids: Iterable[str]) -> dict[bool, dict[str, str]]:
        """Each of `ids` as its level names it, and as it was given; under whether it is one of
        personal's, read from a tenant."""
        found: dict[bool, dict[str, str]] = {}
        away = from_tenant(self.tenant)
        for ref in ids:
            personal = personal_part(ref) is not None and away
            found.setdefault(personal, {})[own_part(ref)] = ref
        return found

    def rows(self, ids: Iterable[str]) -> dict[str, RunRow]:
        """The runs of `ids` that there are, by those."""
        found = {}
        for personal, keys in self.by_level(ids).items():
            rows = self.read(personal, partial(rows_of, ids=keys)) or {}
            found |= {keys[id_]: row for id_, row in rows.items()}
        return found


@dataclass(frozen=True)
class Changed:
    """A run that changed some artifacts of a group, and when it counts."""

    run_id: str
    at: str
    artifacts: tuple[str, ...]


class Touching(Read):
    """The last runs that changed an artifact of each group, the newest first (modules only)."""

    name = "runs.touching"
    params_cls = TouchingParams
    hidden = True

    def on_handle(self, request: Request[TouchingParams]) -> Outcome:
        p = request.params
        check_limit(p.limit)
        keys = [*p.tell, *(key for each in p.leave_out.values() for key in each)]
        if not all(HISTORY_KEY.fullmatch(key) for key in keys):
            raise invalid(
                "`tell` or `leave_out` has no key run history keeps",
                "Pass a report's keys: changed.",
            )
        histories, runs_of = Histories(self.context.tenant), dict[str, list[Changed]]()
        every = histories.by_level(a for ids in p.artifacts.values() for a in ids)
        for personal, keys_ in every.items():
            its = histories.read(personal, partial(newest, ids=keys_, p=p))
            for id_, run_id, at in its or ():
                one = Changed((PREFIX if personal else "") + run_id, at, (keys_[id_],))
                runs_of.setdefault(keys_[id_], []).append(one)
        groups = {key: told(ids, runs_of)[: p.limit] for key, ids in p.artifacts.items()}
        wanted = {run.run_id for runs in groups.values() for run in runs}
        rows = histories.rows(wanted)
        report = {
            "groups": [
                {
                    "key": key,
                    "runs": [
                        said(rows[run.run_id], run, p.tell) for run in runs if run.run_id in rows
                    ],
                }
                for key, runs in groups.items()
            ]
        }
        return Outcome(report=report, warnings=histories.warnings)


def newest(cat: RunCatalog, ids: Collection[str], p: TouchingParams) -> list[tuple[str, str, str]]:
    """The last runs (`p.limit`) that changed each of the artifacts `ids`, but for what a child
    of them tells: the artifact, the run, and when it counts."""
    # what history has of them, which is few: one step in the index for each
    operations = [
        row["operation"]
        for row in cat.query(
            "WITH RECURSIVE each (operation) AS (SELECT min(operation) FROM runs UNION ALL "
            "SELECT (SELECT min(operation) FROM runs WHERE operation > each.operation) FROM each "
            "WHERE each.operation IS NOT NULL) "
            "SELECT operation FROM each WHERE operation IS NOT NULL"
        )
    ]
    back = undone(cat, operations)
    counts, values = counted("r", operations, back, p)
    child_counts, more = counted("c", operations, back, p)
    rows = cat.query(
        f"SELECT a.value AS artifact, up.id AS run_id, {at_of('up')} AS at FROM json_each(?) a "
        "JOIN runs up ON up.id IN (SELECT t.run_id FROM touched t JOIN runs r ON r.id = t.run_id "
        f"WHERE t.artifact = a.value AND {counts} AND NOT EXISTS (SELECT 1 FROM runs c "
        "JOIN touched its ON its.artifact = t.artifact AND its.run_id = c.id "
        f"AND its.at = {at_of('c')} WHERE c.parent_run_id = r.id AND {child_counts}) "
        "ORDER BY t.at DESC, t.run_id DESC LIMIT ?)",
        (json.dumps(list(ids)), *values, *more, p.limit),
    )
    return [(row["artifact"], row["run_id"], row["at"]) for row in rows]


def counted(
    run: str, operations: Collection[str], back: Collection[str], p: TouchingParams
) -> tuple[str, list[Any]]:
    """The condition that `run`, a row of `runs` in a statement, counts, and its values."""
    where = [f"json_extract({run}.params_json, '$.dry_run') IS NOT 1"]
    values: list[Any] = []

    def one_in(what: str, wanted: Collection[Any]) -> str:
        values.extend(wanted)  # each bound by itself: a list in one value is read again for a run
        return f"ifnull({what} IN ({', '.join('?' * len(wanted))}), 0)"

    def one_of(column: str, names: Collection[str]) -> str:
        return one_in(f"{run}.{column}", names)

    where.append(f"NOT {one_of('id', back)}")
    for pattern, report in p.leave_out.items():
        named = [name for name in operations if fnmatchcase(name, pattern)]
        if not report:
            where.append(
                f"NOT ({one_of('operation', named)} AND NOT ({run}.parent_run_id IS NULL "
                f"AND {one_of('operation', p.asked_for)}))"
            )
            continue
        so = [one_of("operation", named)]
        for key, value in report.items():
            values.append(f"$.report.{key}")
            each = value if isinstance(value, list) else [value]
            so.append(one_in(f"json_extract({run}.result_json, ?)", each))
        where.append(f"NOT ({' AND '.join(so)})")
    return " AND ".join(where), values


def undone(cat: RunCatalog, operations: Collection[str]) -> list[str]:
    """The runs that a `MODULE.undo` took back: it names the run, as it was typed. A module keeps
    its last hundred changes for an hour, so a run is undone at once or never."""
    rows = cat.query(
        "SELECT json_extract(params_json, '$.run_id') AS run_id FROM runs INDEXED BY "
        "runs_by_operation WHERE status = 'success' AND operation IN (SELECT value FROM "
        "json_each(?)) ORDER BY +id DESC LIMIT ?",  # +: the few there are, not every run in order
        (json.dumps([name for name in operations if name.endswith(UNDO)]), UNDONE_MAX),
    )
    return [str(row["run_id"]).strip().upper() for row in rows if row["run_id"]]


def told(ids: Iterable[str], runs_of: Mapping[str, list[Changed]]) -> list[Changed]:
    """The runs that changed the artifacts `ids`, the newest first, each once with all of them
    that it changed."""
    runs: dict[str, Changed] = {}
    for id_ in dict.fromkeys(ids):
        for one in runs_of.get(id_, ()):
            had = runs.get(one.run_id)
            runs[one.run_id] = (
                one if had is None else replace(had, artifacts=(*had.artifacts, *one.artifacts))
            )
    # by its id alone: personal's runs and the tenant's are of one time
    return sorted(runs.values(), key=lambda run: (run.at, own_part(run.run_id)), reverse=True)


def rows_of(cat: RunCatalog, ids: Collection[str]) -> dict[str, RunRow]:
    sql = "SELECT * FROM runs WHERE id IN (SELECT value FROM json_each(?))"
    return {row.id: row for row in cat.query(sql, (json.dumps(list(ids)),), row=RunRow)}


def said(row: RunRow, run: Changed, tell: Collection[str]) -> Report:
    report = json.loads(row.result_json or "{}").get("report") or {}
    return {
        "run_id": run.run_id,
        "operation": row.operation,
        "status": row.status,
        "started_at": row.started_at,
        "at": run.at,
        "artifacts": list(run.artifacts),
        "report": {key: report.get(key) for key in tell},
    }


@dataclass(frozen=True, kw_only=True)
class NamedParams(Params):
    ids: list[str] = field(
        metadata={"help": "The runs, each by its whole id; from a tenant, personal:ID too."}
    )


class NamedRuns(Read):
    """What each of some runs is: its operation, what it was about, its status, when, and what
    opened its session (modules only)."""

    name = "runs.named"
    params_cls = NamedParams
    hidden = True

    def on_handle(self, request: Request[NamedParams]) -> Outcome:
        ids, histories = request.params.ids, Histories(self.context.tenant)
        rows, runs = histories.rows(ids), cache(process_runs)
        unread = {
            id_
            for personal, keys in histories.by_level(ids).items()
            if personal in histories.left_out
            for id_ in keys.values()
        }
        lines = []
        for id_ in ids:
            row = rows.get(id_)
            line = {
                "run_id": id_,
                "operation": row and row.operation,
                "about": row and about(json.loads(row.params_json)),
                "status": "unread" if id_ in unread else "missing",
                "started_at": row and row.started_at,
                "finished_at": row and row.finished_at,
                "opened_by": row and row.opened_by,
            }
            lines.append(line if row is None else line | {"status": status_of(row, runs)})
        return Outcome(report={"runs": lines}, warnings=histories.warnings)
