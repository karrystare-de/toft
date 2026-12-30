"""`runs.list` and `runs.counts`: the runs a set of filters leaves, a page at a time, and how
many each filter would leave. The console's Runs and jobs screen is built on both, so they
stay quick over a long history: a page reads from the end of the table on, where the last run to
come in stands (`toft.runs.order`), and the counts read one index that holds every column a filter
tells runs apart by (`runs_told_apart`)."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from functools import cache
from typing import Any

from toft.contracts import Issue
from toft.core.ages import parse_moment, stamp
from toft.core.errors import did_you_mean
from toft.core.params import Params
from toft.core.personal import personal_part
from toft.core.search import folded_words
from toft.dispatch import OPERATION_NAMES, Dispatcher, Level, NameSource, OpenedBy
from toft.runs.catalog import (
    LIVE,
    RUNNING,
    ListedRow,
    RunCatalog,
    RunRow,
    RunStatus,
    process_runs,
    status_of,
)
from toft.runs.finding import condition, first_error
from toft.runs.left_jobs import going_on
from toft.runs.order import by_index
from toft.runs.reading import (
    MAIN,
    Read,
    Report,
    invalid,
    limit_field,
    line,
    older_deleted,
    refuse_below_one,
    runs_in,
    runtime_operations,
)

HISTORY_KEY = re.compile(r"[a-z_][a-z0-9_]*")  # history keys are report keys: identifiers
RUN_ID = re.compile(r"[0-9A-Za-z]{26}")
NONE = "-"  # a filter's value for a run that has none: no environment, nothing kept
ABOUT_MAX = 80  # the most characters of what a run was about that a wide list shows
# what `toft.core.params.sanitize` writes for what it leaves out: `<redacted>`, `<3 not recorded>`
NOT_WHOLE = re.compile(r"<redacted>|^<\d+ not recorded>$")


@dataclass(frozen=True, kw_only=True)
class RunFilters(Params):
    """What both operations keep runs by."""

    operation: str | None = field(
        default=None,
        metadata={
            "help": "Only runs of this operation, or of those it starts: storage.",
            "positional": True,
            "complete": OPERATION_NAMES,
        },
    )
    exact: bool = field(
        default=False,
        metadata={"help": "Only runs of OPERATION itself, not of others whose names begin so."},
    )
    level: Level | None = field(
        default=None,
        metadata={"help": "Only runs at this level: personal (through s.personal) or tenant."},
    )
    status: RunStatus | None = field(default=None, metadata={"help": "Only runs with this status."})
    failed: bool = field(default=False, metadata={"help": "Only failed runs (--status failed)."})
    since: str | None = field(
        default=None,
        metadata={"help": "Only runs started within an age (1h, 2d) or after an ISO time."},
    )
    all: bool = field(default=False, metadata={"help": "Child runs too."})
    where: str | None = field(
        default=None,
        metadata={
            "help": "KEY=VALUE: only runs whose history kept VALUE under KEY (compared as text; "
            "true or false match a yes/no value), e.g. dry_run=true."
        },
    )
    find: str | None = field(
        default=None,
        metadata={
            "help": "Words in the operation, a param, or an error's code or first sentence (any "
            "case and order), or the first part of the run's id or of an artifact's it touched."
        },
    )
    artifact: str | None = field(
        default=None,
        metadata={
            "help": "Only runs that touched this artifact: its whole id (or @last).",
            "complete": "artifact",
        },
    )
    module: str | None = field(
        default=None, metadata={"help": "Only runs of this module.", "complete": "module_in_runs"}
    )
    in_environment: str | None = field(
        default=None,
        metadata={
            "help": "Only runs made in this environment, or - for those in none.",
            "complete": "in_environment_in_runs",
        },
    )
    runtime: str | None = field(
        default=None,
        metadata={
            "help": "Only runs that ran in this runtime, or main for those in main.",
            "complete": "runtime_in_runs",
        },
    )
    opened_by: OpenedBy | None = field(
        default=None,
        metadata={"help": "Only runs whose session was a notebook's, a script's, the CLI's or "
                  "the console's."},
    )  # fmt: skip


@dataclass(frozen=True, kw_only=True)
class ListParams(RunFilters):
    session: str | None = field(
        default=None,
        metadata={
            "help": "Only runs of the session with this token (toft sessions list).",
            "complete": "session",
        },
    )
    before: str | None = field(
        default=None,
        metadata={"help": "Only runs older than this one: the last run id of the page before."},
    )
    wide: bool = field(
        default=False,
        metadata={
            "help": "More columns: what it was about, its module, where it ran, its "
            "environment, what opened its session, and its error."
        },
    )
    limit: int = limit_field(50)


# -- the filters as SQL ----------------------------------------------------------------------------

# A history value is compared as text, but SQLite reads a JSON true or false as 1 or 0, so a
# yes/no value is matched by `true` or `false` (in any case) instead.
WHERE_SQL = (
    "CASE json_type(result_json, ?)"
    " WHEN 'true' THEN lower(?) = 'true'"
    " WHEN 'false' THEN lower(?) = 'false'"
    " ELSE CAST(json_extract(result_json, ?) AS TEXT) = ? END"
)


@dataclass(frozen=True)
class Clause:
    """A condition and the values it binds."""

    sql: str
    values: tuple[Any, ...] = ()


def where_text(clauses: Iterable[Clause]) -> tuple[str, list[Any]]:
    """The WHERE of every clause (or nothing) and the values it binds."""
    clauses = list(clauses)
    text = " AND ".join(c.sql for c in clauses)
    return f" WHERE {text}" if text else "", [v for c in clauses for v in c.values]


def scope(p: RunFilters) -> list[Clause]:
    """The filters that say which runs are looked at, but for `all`; a bad `since` or `where`
    refused."""
    found: list[Clause] = []
    if p.exact:
        if not p.operation:
            raise invalid(
                "`exact` is for one operation, and none is named",
                "Name it: toft runs list db.fetch --exact.",
            )
        found.append(Clause("operation = ?", (p.operation,)))  # an index answers it
    elif p.operation:
        found.append(Clause("substr(operation, 1, ?) = ?", (len(p.operation), p.operation)))
    if p.level:
        found.append(Clause("level = ?", (p.level,)))
    if p.since is not None:
        found.append(Clause("started_at >= ?", (stamp(parse_moment(p.since, "since")),)))
    if p.where is not None:
        key, value = _key_and_value(p.where)  # one still running has no result yet: no match
        path = f"$.report.{key}"
        found.append(Clause(WHERE_SQL, (path, value, value, path, value)))
    if p.artifact is not None:
        found.append(Clause("instr(artifacts_json, ?)", (_artifact(p.artifact),)))
    if words := folded_words(p.find or ""):
        found.append(Clause(*condition(words)))
    return found


def _artifact(text: str) -> str:
    """An artifact's id as a run's list of them ends it. One of personal's is found with or
    without `personal:`: a tenant's runs that read it are in the tenant's history."""
    key = (personal_part(text.strip()) or text.strip()).upper()
    if not RUN_ID.fullmatch(key):
        raise invalid(
            "`artifact` is not an artifact's id",
            "Pass its whole id: toft artifacts find lists them.",
        )
    return f'{key}"'


def _key_and_value(text: str) -> tuple[str, str]:
    """`KEY=VALUE` as (key, value). The key goes into a JSON path, so only an identifier."""
    key, eq, value = text.partition("=")
    if not eq or not HISTORY_KEY.fullmatch(key):
        raise invalid(
            "`where` is not KEY=VALUE with a key run history keeps",
            "Pass KEY=VALUE, KEY a report key run history keeps (toft runs show ID lists "
            "them under result.report), e.g. --where dry_run=true.",
        )
    return key, value


# A filter that takes one of the values the runs have: its column, and the value that stands
# for none. `runs.counts` counts each; `status` is told by the row, so it goes by itself.
COLUMNS = {
    "module": ("module", NONE),
    "in_environment": ("environment", NONE),
    "runtime": ("runtime", MAIN),
    "opened_by": ("opened_by", NONE),
}


def status_wanted(p: RunFilters) -> str | None:
    if p.failed and p.status not in (None, "failed"):
        raise invalid(
            f"--failed and --status {p.status} ask for different runs",
            "Pass one of them: --failed is --status failed.",
        )
    return "failed" if p.failed else p.status


def narrowing(p: RunFilters, status: str | None) -> list[Clause]:
    """The filters `runs.counts` counts, as conditions."""
    found = [Clause("status = ?", (RUNNING if status in LIVE else status,))] if status else []
    for name, (column, none) in COLUMNS.items():
        wanted = getattr(p, name)
        if wanted is None:
            continue
        if wanted == none:
            found.append(Clause(f"{column} IS NULL"))
        else:
            found.append(Clause(f"{column} = ?", (wanted,)))
    return found


# -- the list -------------------------------------------------------------------------------------


FINDS_NOTHING = "FILTER_FINDS_NOTHING"
_ONE_OF = "id IN (SELECT value FROM json_each(?))"
INDEXED = ("operation = ?", "status = ?")  # what an index answers of `scope` and `narrowing`


def _nothing_has(cat: RunCatalog, dispatcher: Dispatcher, p: RunFilters) -> tuple[Issue, ...]:
    """Which filter of `p`, that found no run, has a name that nothing here has, with the closest
    one: a mistyped name looks like an operation that never ran."""
    modules = dispatcher.modules()
    operations = {h.name for m in modules for h in m.handlers}
    begins = not p.exact
    named = {
        "operation": (
            "operation",
            "an operation that begins with" if begins else "the operation",
            operations,
        ),
        "module": ("module", "the module", {m.name for m in modules}),
        "in_environment": ("environment", "the environment", {NONE}),
        "runtime": ("runtime", "the runtime", {MAIN}),
    }
    said: list[Issue] = []
    for name, (column, what, known) in named.items():
        wanted = getattr(p, name)
        if wanted is None or wanted == NONE:
            continue
        rows = cat.query(f"SELECT DISTINCT {column} AS one FROM runs WHERE {column} IS NOT NULL")
        names = known | {str(row["one"]) for row in rows}
        prefix = begins and name == "operation"
        if any(one.startswith(wanted) if prefix else one == wanted for one in names):
            continue
        see = "toft runs list --all" if name == "operation" else "toft runs counts --all"
        hint = f"{did_you_mean(wanted, names)} What there is: {see}".lstrip()
        said.append(Issue(FINDS_NOTHING, f"no run here is of {what} {wanted!r}", hint))
    return tuple(said)


class ListRuns(Read):
    """List runs, newest first, with status and duration.

    A page at a time: --before takes the last run id of the page before."""

    name = "runs.list"
    params_cls = ListParams

    def warnings(self, cat: RunCatalog, p: ListParams, report: Report) -> tuple[Issue, ...]:
        return () if report["runs"] else _nothing_has(cat, self.context.dispatcher, p)

    def run(self, cat: RunCatalog | None, p: ListParams) -> Report:
        refuse_below_one(p.limit)
        status = status_wanted(p)
        clauses = [
            replace(one, sql=by_index(one.sql)) if one.sql in INDEXED else one
            for one in (*scope(p), *narrowing(p, status))
        ]
        if p.session is not None:
            clauses.append(Clause("session_id = ?", (p.session.strip().upper(),)))
        before = None if p.before is None else _run_id(p.before)
        if cat is None:
            return self.found([])
        runs = cache(process_runs)
        if not p.all:
            clauses.append(_by_itself(going_on(cat, runs)))
        if before is not None:
            clauses.append(Clause("rowid < ?", (_place(cat, before),)))
        since = None if p.since is None else stamp(parse_moment(p.since, "since"))
        where, values = where_text(clauses)
        sql = (
            "SELECT *, (SELECT count(*) FROM runs c WHERE c.parent_run_id = runs.id) AS children,"
            " (SELECT operation FROM runs u WHERE u.id = runs.parent_run_id) AS parent_operation,"
            " (SELECT params_json FROM runs h WHERE h.id = runs.handed_by) AS handing_params_json"
            f" FROM runs{where} ORDER BY rowid DESC"  # the last to come in first: `toft.runs.order`
        )
        if status not in LIVE:  # live rows are told apart below, so fetch them all
            sql += " LIMIT ?"
            values.append(p.limit)
        rows = [(r, line(r, status_of(r, runs))) for r in cat.query(sql, values, row=ListedRow)]
        if status:
            rows = [(r, shown) for r, shown in rows if shown["status"] == status]
        # it ends here, and one that runs is never deleted
        ends = len(rows) < p.limit and status != RUNNING
        deleted = older_deleted(cat, since) if ends else None
        in_runtime = runtime_operations(self.context.dispatcher) if p.wide else frozenset()
        return self.found(
            [
                {**shown, "children": r.children, "parent": r.parent_run_id}
                | (
                    wide(r, in_runtime, r.handing_params_json)
                    | {"parent_operation": r.parent_operation}
                    if p.wide
                    else {}
                )
                for r, shown in rows[: p.limit]
            ]
        ) | ({} if deleted is None else {"deleted": deleted})


def _by_itself(jobs: Iterable[str]) -> Clause:
    """The runs that no other made, and these `jobs`, which went on without the one that did."""
    # the + keeps SQLite from the index on it: a page is read from the end of the table
    top = "+parent_run_id IS NULL"
    if ids := list(jobs):
        return Clause(f"({top} OR {_ONE_OF})", (json.dumps(ids),))
    return Clause(top)


def _place(cat: RunCatalog, run_id: str) -> int:
    """Where a run is in the list: the number of its row. One that was deleted since came before the
    first with a greater id, or before the clock was put back when that was sooner. Where there are
    more such places it is the last, as a run that is listed twice is better than one left out."""
    (row,) = cat.query(
        "SELECT coalesce((SELECT rowid FROM runs WHERE id = ?1),"
        " (SELECT max(place) FROM"
        " (SELECT rowid AS place, id, lag(id, 1, '') OVER (ORDER BY rowid) AS last FROM runs)"
        " WHERE last < ?1 AND (id > ?1 OR id < last)),"
        " (SELECT max(rowid) + 1 FROM runs), 0) AS place",
        (run_id,),
    )
    return int(row["place"])


def _run_id(text: str) -> str:
    if not RUN_ID.fullmatch(text.strip()):
        raise invalid(
            "`before` is not a run's id",
            "Pass the last run id of the page before, whole (toft runs list).",
        )
    return text.strip().upper()


def wide(row: RunRow, in_runtime: frozenset[str], handing: str | None = None) -> Report:
    """What a wide list adds to a run's line (`in_runtime`: the operations of a runtime;
    `handing`: the params of the run that handed it over, which say what it is about)."""
    failed = row.result_json and row.status != "success"  # one that did well has none to read
    error = first_error(json.loads(row.result_json)) if failed else None
    return {
        "about": about(json.loads(handing or row.params_json)),
        "module": row.module,
        "runs_in": runs_in(row, row.operation in in_runtime),
        "environment": row.environment,
        "opened_by": row.opened_by,
        "notebook": row.notebook,
        "started_at": row.started_at,
        "error_code": error.code if error else None,
        "error": error.text if error else None,
    }


def about(params: Mapping[str, Any]) -> str | None:
    """What a run was about, in a few words: the first text among its params, as history keeps
    them, that is whole (nothing redacted in it, nor the count history keeps instead of a
    field's values); None when there is none."""
    for value in params.values():
        if isinstance(value, str) and value.strip() and not NOT_WHOLE.search(value):
            text = " ".join(value.split())
            return text if len(text) <= ABOUT_MAX else text[: ABOUT_MAX - 1] + "…"
    return None


# -- the counts -----------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class ToldApart:
    """Runs no filter tells apart, and how many; their process and `finished_at` are read for
    those stored `running` only."""

    status: str
    module: str
    environment: str | None
    runtime: str | None
    opened_by: str | None
    runs: int
    pid: int | None = None
    process_started: str | None = None
    finished_at: str | None = None


APART = "status, module, environment, runtime, opened_by"  # as the index has them
LIVE_APART = f"{APART}, pid, process_started, finished_at"


class CountRuns(Read):
    """Count the runs each filter of runs list would leave, by its values.

    Each filter's counts take every other filter given, so they say what picking another of
    its values would show."""

    name = "runs.counts"
    params_cls = RunFilters

    def warnings(self, cat: RunCatalog, p: RunFilters, report: Report) -> tuple[Issue, ...]:
        found = report["counts"][0]["runs"]
        return () if found else _nothing_has(cat, self.context.dispatcher, p)

    def run(self, cat: RunCatalog | None, p: RunFilters) -> Report:
        status = status_wanted(p)
        wanted_of = scope(p)
        looked_at = [*wanted_of, *([] if p.all else [Clause("parent_run_id IS NULL")])]
        if cat is None:
            return {"counts": [_count("total", None, 0)]}
        runs = cache(process_runs)  # each process is looked up once, however many runs it has
        jobs = [] if p.all else list(going_on(cat, runs))  # listed by themselves
        left = [*wanted_of, Clause(_ONE_OF, (json.dumps(jobs),))]
        groups = [
            *self._apart(cat, APART, [*looked_at, Clause("status != ?", (RUNNING,))]),
            *self._apart(cat, LIVE_APART, [*looked_at, Clause("status = ?", (RUNNING,))]),
            *(self._apart(cat, LIVE_APART, left) if jobs else []),
        ]
        found = [({"status": status_of(g, runs), **_values(g)}, g.runs) for g in groups]
        wanted = {"status": status, **{name: getattr(p, name) for name in COLUMNS}}
        counts = [_count("total", None, sum(n for v, n in found if _matches(v, wanted)))]
        for name in wanted:
            others = {k: v for k, v in wanted.items() if k != name}
            tally: Counter[str] = Counter()
            for values_of, n in found:
                if _matches(values_of, others):
                    tally[values_of[name]] += n
            counts += [_count(name, value, n) for value, n in tally.most_common()]
        since = None if p.since is None else stamp(parse_moment(p.since, "since"))
        deleted = None if status == RUNNING else older_deleted(cat, since)
        return {"counts": counts} | ({} if deleted is None else {"deleted": deleted})

    @staticmethod
    def _apart(cat: RunCatalog, columns: str, clauses: list[Clause]) -> list[ToldApart]:
        where, values = where_text(clauses)
        sql = f"SELECT {columns}, count(*) AS runs FROM runs{where} GROUP BY {columns}"
        return cat.query(sql, values, row=ToldApart)


# What Tab offers for a filter: the values that history has for it, so one that is gone, such as a
# runtime that was removed, is among them. Child runs count: most steps of a pipeline are some.
IN_RUNS = {
    f"{name}_in_runs": NameSource(
        CountRuns.name, "counts", field="value", where={"filter": name}, params={"all": True}
    )
    for name in ("module", "in_environment", "runtime")
}


def _values(group: ToldApart) -> dict[str, str]:
    """The value of each filter for the runs of `group`."""
    return {name: getattr(group, column) or none for name, (column, none) in COLUMNS.items()}


def _matches(values: Mapping[str, str], wanted: Mapping[str, str | None]) -> bool:
    return all(want is None or values[name] == want for name, want in wanted.items())


def _count(name: str, value: str | None, runs: int) -> Report:
    return {"filter": name, "value": value, "runs": runs}
