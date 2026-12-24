"""`runs.touching`: the last runs that changed some artifacts, by groups of them. A module that
gathers things (the work plugin's initiatives) asks it what moved last in each, for a whole list in
one read. `runs.named` says what some runs are, by their ids.

A run changed an artifact when it says it touched it and isn't one that only reads (S0). Left out
are those that were called with `dry_run`, those that were undone since (a `MODULE.undo` that names
the run), and those the caller leaves out: by operation (`*.rename`), and by what their report says
under a key (`{"*": {"changed": 0}}`: nothing changed). A child run tells what it changed, and its
parent the rest.

A run counts at its end, and while it runs at its start: that is the order of the `touched` table
(`toft.runs.catalog`), and the `at` given with it. So it takes the same time however long the
history is, and the newest alone is the newest of many."""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from fnmatch import fnmatchcase
from functools import cache
from typing import Any

from toft.core.params import Params
from toft.core.personal import PERSONAL, PREFIX, from_tenant, level_catalog, own_part, personal_part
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
            "or those whose report has this value under this key."
        },
    )
    tell: list[str] = field(
        default_factory=list,
        metadata={"help": "Keys of a run's report to give with it, as history keeps them."},
    )
    limit: int = field(default=1, metadata={"help": "At most this many runs of each group."})


class _Levels(Read):
    """A read that also reads personal's history, for what a tenant names with `personal:`."""

    def catalog(self, personal: bool) -> RunCatalog | None:
        tenant = self.context.tenant
        assert isinstance(tenant, TenantContext)  # run history is a level's
        return level_catalog(RunCatalog, tenant, UPGRADE, personal=personal)

    def by_level(self, ids: Iterable[str]) -> dict[bool, dict[str, str]]:
        """Each of `ids` as its level names it, and as it was given; under whether it is one of
        personal's, read from a tenant."""
        found: dict[bool, dict[str, str]] = {}
        away = from_tenant(self.context.tenant) if self.context.tenant is not None else False
        for ref in ids:
            personal = personal_part(ref) is not None and away
            found.setdefault(personal, {})[own_part(ref)] = ref
        return found


@dataclass(frozen=True)
class Changed:
    """A run that changed some artifacts of a group, and when it counts."""

    run_id: str
    at: str
    artifacts: tuple[str, ...]


class Touching(_Levels):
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
        runs_of: dict[str, list[Changed]] = {}
        for personal, keys_ in self.by_level(
            a for ids in p.artifacts.values() for a in ids
        ).items():
            catalog = self.catalog(personal)
            if catalog is None:
                continue
            with catalog:
                for id_, run_id, at in newest(catalog, keys_, p.leave_out, p.limit):
                    one = Changed((PREFIX if personal else "") + run_id, at, (keys_[id_],))
                    runs_of.setdefault(keys_[id_], []).append(one)
        groups = {key: told(ids, runs_of)[: p.limit] for key, ids in p.artifacts.items()}
        wanted = {run.run_id for runs in groups.values() for run in runs}
        rows = {ref: row for ref, row in self.rows(wanted)}
        report = {
            "groups": [
                {
                    "key": key,
                    "runs": [said(rows[run.run_id], run, p.tell) for run in runs],
                }
                for key, runs in groups.items()
            ]
        }
        return Outcome(report=report)

    def rows(self, ids: Collection[str]) -> Iterable[tuple[str, RunRow]]:
        for personal, keys in self.by_level(ids).items():
            catalog = self.catalog(personal)
            if catalog is not None:
                with catalog:
                    for id_, row in rows_of(catalog, keys).items():
                        yield keys[id_], row


def newest(
    cat: RunCatalog, ids: Collection[str], leave_out: Mapping[str, Mapping[str, Any]], limit: int
) -> list[tuple[str, str, str]]:
    """The last `limit` runs that changed each of the artifacts `ids`, but for what a child of
    them tells: the artifact, the run, and when it counts."""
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
    counts, values = counted("r", operations, back, leave_out)
    child_counts, more = counted("c", operations, back, leave_out)
    rows = cat.query(
        f"SELECT a.value AS artifact, up.id AS run_id, {at_of('up')} AS at FROM json_each(?) a "
        "JOIN runs up ON up.id IN (SELECT t.run_id FROM touched t JOIN runs r ON r.id = t.run_id "
        f"WHERE t.artifact = a.value AND {counts} AND NOT EXISTS (SELECT 1 FROM runs c "
        "JOIN touched its ON its.artifact = t.artifact AND its.run_id = c.id "
        f"AND its.at = {at_of('c')} WHERE c.parent_run_id = r.id AND {child_counts}) "
        "ORDER BY t.at DESC, t.run_id DESC LIMIT ?)",
        (json.dumps(list(ids)), *values, *more, limit),
    )
    return [(row["artifact"], row["run_id"], row["at"]) for row in rows]


def counted(
    run: str,
    operations: Collection[str],
    back: Collection[str],
    leave_out: Mapping[str, Mapping[str, Any]],
) -> tuple[str, list[Any]]:
    """The condition that `run`, a row of `runs` in a statement, counts, and its values."""
    where = [f"json_extract({run}.params_json, '$.dry_run') IS NOT 1"]
    values: list[Any] = []

    def one_of(column: str, names: Collection[str]) -> str:
        values.extend(names)  # each bound by itself: a list in one value is read again for each run
        return f"{run}.{column} IN ({', '.join('?' * len(names))})"

    where.append(f"NOT {one_of('id', back)}")
    for pattern, report in leave_out.items():
        named = [name for name in operations if fnmatchcase(name, pattern)]
        if not report:
            where.append(f"NOT {one_of('operation', named)}")
        for key, value in report.items():
            where.append(
                f"NOT ({one_of('operation', named)} AND json_extract({run}.result_json, ?) IS ?)"
            )
            values += [f"$.report.{key}", value]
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


class NamedRuns(_Levels):
    """What each of some runs is: its operation, what it was about, its status and when
    (modules only)."""

    name = "runs.named"
    params_cls = NamedParams
    hidden = True

    def on_handle(self, request: Request[NamedParams]) -> Outcome:
        ids = request.params.ids
        found: dict[str, Report] = {}
        runs = cache(process_runs)
        for personal, keys in self.by_level(ids).items():
            catalog = self.catalog(personal)
            if catalog is None:
                continue
            with catalog:
                for id_, row in rows_of(catalog, keys).items():
                    found[keys[id_]] = {
                        "run_id": keys[id_],
                        "operation": row.operation,
                        "about": about(json.loads(row.params_json)),
                        "status": status_of(row, runs),
                        "started_at": row.started_at,
                        "finished_at": row.finished_at,
                    }
        gone = dict.fromkeys(("operation", "about", "started_at", "finished_at"))
        lost = {"status": "missing", **gone}
        return Outcome(report={"runs": [found.get(id_, {"run_id": id_, **lost}) for id_ in ids]})
