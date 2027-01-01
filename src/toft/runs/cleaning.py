"""`runs.gc`: delete old runs for good (the design, "Cleaning up run history", which lists who keeps
a run's id and what each needs of it).

**What goes** is a whole tree of runs: a run with its children, with the run that handed it its
work, and with the one that undid it. It goes when all of it is older than the moment that is asked
for, none of it still goes on, and nothing needs any of it. Run history knows its own reasons
(`_last_runs`), and each module says its own (`<module>.needs_runs`). What can't be asked is never
taken for a no: a module that fails, and a catalog whose module isn't here, end the call with
nothing deleted.

**In parts**, each a transaction of its own with whole trees, so a killed gc leaves none half. The
modules are asked again right before each, as a run may have been linked to since: quickly, for what
is added to their first answer, which went over the whole history."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from functools import cached_property
from itertools import chain
from typing import NamedTuple, cast

from toft.contracts import Issue, Status
from toft.core.ages import parse_age, stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.level_copy import catalog_names
from toft.core.params import Params
from toft.core.sizes import human_size
from toft.core.tenant import TenantContext
from toft.dispatch import Handler, Outcome, Request
from toft.dispatch.needed_runs import NEEDS_RUNS
from toft.runs.catalog import MIB, RunCatalog, RunsConfig, at_of, log_cutoff, utc_now
from toft.runs.doctor import index_stale
from toft.runs.gone import GC, OLDER_THAN
from toft.runs.reading import Report, invalid

AT_LEAST = timedelta(hours=1)  # an undo uses the runs of the last hour
PART = 500  # runs deleted in one transaction, and more when one tree has more
FREE = 0.2  # of the file's pages: from there on it is made smaller
MOST_LEFT = 128 * MIB  # that may be left for it: other programs wait meanwhile, 5 s at most
KEEPS_SIZE = "HISTORY_KEEPS_SIZE"
READ = "another program reads it just now"
LATER = "Run toft runs gc again later."
LAST = "the last run of an operation or a preset, or the last to change an artifact"
ZIPS = "toolkit.gc"  # the kits' zips after their seven days: an age of their own
NO_END = "it has no end: it still runs, or it was cut short (toft runs doctor)"


@dataclass(frozen=True, kw_only=True)
class GcParams(Params):
    older_than: str = field(
        default=OLDER_THAN,
        metadata={
            "help": "Delete runs that ended longer ago than this, e.g. 30d or 365d (default "
            f"{OLDER_THAN}, at least 1h)."
        },
    )
    dry_run: bool = field(
        default=False, metadata={"help": "Say what would go, and what stays and why."}
    )


class _Run(NamedTuple):
    id: str
    operation: str
    parent_run_id: str | None
    handed_by: str | None
    started_at: str
    finished_at: str | None


type Tree = list[_Run]


@dataclass(frozen=True)
class _Chosen:
    """The trees that go, the oldest first, and how many old runs stay, by why."""

    goes: list[Tree]
    stays: Mapping[str, int]

    @cached_property
    def runs(self) -> list[_Run]:
        return list(chain.from_iterable(self.goes))

    def report(self) -> Report:
        by_operation: dict[str, list[_Run]] = {}
        for run in self.runs:
            by_operation.setdefault(run.operation, []).append(run)
        return {
            "goes": [
                {
                    "operation": operation,
                    "runs": len(runs),
                    "oldest": min(run.started_at for run in runs),
                    "newest": max(run.started_at for run in runs),
                }
                for operation, runs in sorted(
                    by_operation.items(), key=lambda one: (-len(one[1]), one[0])
                )
            ],
            "stays": [{"why": why, "runs": runs} for why, runs in self.stays.items()],
        }

    def nothing(self, older_than: str, logs: int, zips: int) -> str:
        """What is said when no run goes, before it and after it."""
        old_ones = [
            f"{count:,} old {what}{'' if count == 1 else 's'}"
            for what, count in (("log", logs), ("zip", zips))
            if count
        ]
        but = f" but {' and '.join(old_ones)}" if old_ones else ""
        old = len(self.runs) + sum(self.stays.values())
        if not old:
            why = f"no run is older than {older_than}"
        else:
            all_ = "run" if old == 1 else "runs"
            stay = "stays" if old == 1 else "all stay"
            why = f"the {old:,} {all_} older than {older_than} {stay}"
        return f"Nothing to delete{but}: {why}."


class Gc(Handler):
    """Delete old runs for good, with their logs (toft runs gc --dry-run says which).

    Runs that ended longer ago than --older-than (90 days) go, a run always with its child runs.
    What is still needed stays, however old: a run without an end, the last one of each operation,
    preset, pipeline, saved query and profile's test, the last that changed each artifact, and
    runs that something links to. toft never does this by itself. Afterwards the file of the
    history gets smaller, when that is worth it. A module that can't say what it needs ends it, and
    nothing goes. The toolkit's zips whose seven days are over go too, as they do anyway."""

    name = GC
    module = "runs"
    safety_tier = "S1"
    full_help = True
    asks_first = (
        "Runs that ended longer ago than older_than are deleted for good, with their logs. The "
        "last ones stay, and so do those that something still needs."
    )
    # not `logs`: old ones go by themselves too, whenever a new one is kept
    deletes_for_good = ("goes",)
    params_cls = GcParams
    history_keys = ("removed", "would_remove", "older_than", "before", "logs", "size", "size_was")
    tables = {
        "goes": {"operation": str, "runs": int, "oldest": str, "newest": str},
        "stays": {"why": str, "runs": int},
    }

    @property
    def tenant(self) -> TenantContext:
        return cast(TenantContext, self.context.tenant)  # run history is a level's

    def on_handle(self, request: Request[GcParams]) -> Outcome:
        p = request.params
        if (older_than := parse_age(p.older_than, "older_than")) < AT_LEAST:
            raise invalid(
                "`older_than` is less than an hour",
                "Pass 1h or more: an undo still uses the runs of the last hour. E.g. 90d.",
            )
        now = utc_now()
        before = stamp(now - older_than)
        report = {"older_than": p.older_than, "before": before}
        logs_before = log_cutoff(now, cast(RunsConfig, self.context.config).keep_log_days)
        with RunCatalog.for_tenant(self.tenant) as cat:
            if (why := cat.touched_problem()) is not None:  # it says which runs are the last ones
                raise _index_stale(why)
            needed = self.needed(cat)
            chosen = _chosen(cat, before, needed)
            report |= {"size_was": human_size(cat.size()), **chosen.report()}
            zips, warned = self.zips(dry_run=p.dry_run)
            report |= zips
            if p.dry_run:
                logs, would = _old_logs(cat, logs_before), len(chosen.runs)
                hint = chosen.nothing(p.older_than, logs, zips.get("zips", 0))
                nothing = {} if would else {"hint": hint}
                return Outcome(
                    report={"would_remove": would, "logs": logs, **report, **nothing},
                    warnings=warned,
                )
            removed, failed = self.remove(cat, chosen.goes, needed)
            logs = _prune(cat, logs_before)
            cat.empty_log()
            said = None if failed else _smaller(cat)
            # while the log is not emptied, the file is not what the catalog says of itself
            size = cat.path.stat().st_size if cat.log_is_due else cat.size()
            report |= {"logs": logs, "size": human_size(size)}
            if not removed and not failed:
                report["hint"] = chosen.nothing(p.older_than, logs, zips.get("zips", 0))
        return Outcome(
            Status.PARTIAL if failed else Status.SUCCESS,
            {"removed": removed, **report},
            (*warned, *([said] if said else ())),
            (failed,) if failed else (),
        )

    def zips(self, *, dry_run: bool) -> tuple[Report, tuple[Issue, ...]]:
        """Delete the zips of the toolkit's kits whose last day is over, where there are some: how
        many, and why some stay. They are in nobody's way: no run is kept for it."""
        names = {h.name for spec in self.context.dispatcher.modules() for h in spec.handlers}
        if ZIPS not in names:
            return {}, ()
        done = self.context.dispatch(ZIPS, check=False, dry_run=dry_run)
        gone = done.report.get("deleted", 0)
        return {"zips": gone} if gone else {}, (*done.errors, *done.warnings)

    def remove(
        self, cat: RunCatalog, trees: Sequence[Tree], first: Mapping[str, str]
    ) -> tuple[int, Issue | None]:
        """Delete the trees, a part at a time: how many runs went, and what stopped it. `first`:
        what was needed when they were chosen, over the whole history. That still is."""
        removed = 0
        for part in _parts(trees):
            try:
                needed = {**first, **self.needed(cat, whole=False)}  # right before its delete
                ids = [run.id for tree in part if not _is_needed(tree, needed) for run in tree]
                # first: a run without its link goes the next time, and a link without its run stays
                self.context.dispatch("artifacts.forget_runs", runs=ids)
                with cat.transaction():
                    removed += _delete(cat, ids)
            except HandlerError as exc:
                if not removed:
                    raise
                hint = f"{exc.hint} Then delete the rest: toft runs gc".strip()
                message = f"it stopped after {removed} runs, each deleted whole: {exc.message}"
                return removed, Issue(exc.code, message, hint, exc.category)
        return removed, None

    def needed(self, cat: RunCatalog, *, whole: bool = True) -> dict[str, str]:
        """The runs that a module needs, each with the module's name. `whole`: over all of the
        history, which takes long to ask for each part."""
        modules = {spec.name: spec for spec in self.context.dispatcher.modules()}
        for name in catalog_names(cat.path.parent):
            if name not in modules:
                raise _not_here(name)
        found: dict[str, str] = {}
        for name, spec in modules.items():
            asks = f"{name}.{NEEDS_RUNS}"
            if asks not in {handler.name for handler in spec.handlers}:
                continue
            said = self.context.read(asks, check=False, whole=whole)
            if not said.ok:
                raise _not_told(name, said.errors[0])
            found |= dict.fromkeys(said.report["runs"], name)
        return found


def _index_stale(why: str) -> HandlerError:
    found = index_stale(why)
    return HandlerError(
        ErrorCategory.CONFLICT,
        found.code,
        f"{found.what}. So no run was deleted",
        f"{found.fix}. Then run this again.",
    )


def _not_here(name: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "RUNS_NEEDED_UNKNOWN",
        f"this level has a catalog of the module {name}, which is not here: nobody can say which "
        "runs it still needs, so no run was deleted",
        f"Install the plugin toft-{name} again, then run this again. If you are done with it for "
        f"good, move catalogs/{name}.sqlite out of the level's folder first.",
    )


def _not_told(name: str, why: Issue) -> HandlerError:
    return HandlerError(
        why.category or ErrorCategory.INTERNAL,
        why.code,
        f"{name} can't say which runs it still needs, so no run was deleted: {why.message}",
        why.hint,
    )


# -- which runs go ------------------------------------------------------------------------------


def _chosen(cat: RunCatalog, before: str, needed: Mapping[str, str]) -> _Chosen:
    """The trees of which every run ended before `before`, and that nothing needs."""
    runs = cat.query(
        "SELECT id, operation, parent_run_id, handed_by, started_at, finished_at FROM runs"
        " ORDER BY id",
        row=_Run,
    )
    undid = _undone(cat)
    last = _last_runs(cat, set(undid.values()))
    goes: list[Tree] = []
    stays: Counter[str] = Counter()
    for tree in _trees(runs, undid):
        if any((run.finished_at or run.started_at) >= before for run in tree):
            continue
        if any(run.finished_at is None for run in tree):
            stays[NO_END] += len(tree)
        elif any(run.id in last for run in tree):
            stays[LAST] += len(tree)
        elif (module := _is_needed(tree, needed)) is not None:
            stays[f"needed by {module}"] += len(tree)
        else:
            goes.append(tree)
    return _Chosen(goes, stays)


def _is_needed(tree: Tree, needed: Mapping[str, str]) -> str | None:
    return next((needed[run.id] for run in tree if run.id in needed), None)


def _trees(runs: Sequence[_Run], undid: Mapping[str, str]) -> list[Tree]:
    """The runs by what belongs together: a run, its parent, the one that handed it its work, and
    the one that it undid."""
    over: dict[str, str] = {run.id: run.id for run in runs}

    def top(id_: str) -> str:
        while (above := over[id_]) != id_:
            over[id_] = id_ = over[above]  # a shorter way for the next one
        return id_

    for run in runs:
        for other in (run.parent_run_id, run.handed_by, undid.get(run.id)):
            if other in over:
                over[top(run.id)] = top(other)
    found: dict[str, Tree] = {}
    for run in runs:
        found.setdefault(top(run.id), []).append(run)
    return list(found.values())


def _undone(cat: RunCatalog) -> dict[str, str]:
    """The run that each successful `MODULE.undo` took back, by the undo's own id."""
    rows = cat.query(
        "SELECT id, json_extract(params_json, '$.run_id') AS undone FROM runs "
        "WHERE operation LIKE '%.undo' AND status = 'success' AND json_valid(params_json)"
    )
    return {row["id"]: str(row["undone"]).strip().upper() for row in rows if row["undone"]}


# A dry run changed nothing
_REAL = "(NOT json_valid(r.params_json) OR json_extract(r.params_json, '$.dry_run') IS NOT 1)"
# What `runs.touching` tells runs of one operation apart by, as some are no change to who asks it:
# whether another run made it, what its report says was none, so or not so (`changed: 0`), and how
# it was done. A run stands for the ones before it that are alike in all of it, and for no other.
# `tests/unit/test_runs_kept.py` holds this against each rule of the work plugin
_HOW = "mode"
_ALIKE = (
    "r.operation || iif(r.parent_run_id IS NULL, '', ' by another') || ifnull("
    "(SELECT group_concat(' ' || key || '=' || atom, '') FROM json_each("
    "CASE WHEN json_valid(r.result_json) THEN r.result_json ELSE '{}' END, '$.report') "
    f"WHERE atom = 0 OR type = 'true' OR key = '{_HOW}'), '')"
)


def _last_runs(cat: RunCatalog, undone: Collection[str]) -> set[str]:
    """The runs that history itself still needs: the last of each operation, and the last that
    ended well; the last of each preset; and of the runs that changed an artifact, but for those
    that were undone, the last of all that are `_ALIKE`."""
    last = cat.query(
        "SELECT id FROM runs WHERE rowid IN ("  # the last to come in: `toft.runs.order`
        f"SELECT max(r.rowid) FROM runs r WHERE {_REAL} GROUP BY r.operation, r.status = 'success' "
        "UNION SELECT max(rowid) FROM runs WHERE preset IS NOT NULL GROUP BY preset)"
    )
    changed = cat.query(
        # each run's result is read once, however many artifacts it changed
        f"WITH told AS MATERIALIZED (SELECT r.id, {_ALIKE} AS alike FROM runs r"
        f" WHERE {_REAL} AND r.id NOT IN (SELECT value FROM json_each(?)))"
        " SELECT t.run_id AS id, max(t.at || t.run_id) FROM touched t"
        " JOIN told ON told.id = t.run_id GROUP BY t.artifact, told.alike",
        (json.dumps(list(undone)),),
    )
    return {row["id"] for row in (*last, *changed)}


# -- deleting -----------------------------------------------------------------------------------


def _parts(trees: Iterable[Tree]) -> Iterator[list[Tree]]:
    """The trees in parts of `PART` runs, none of them cut."""
    part: list[Tree] = []
    size = 0
    for tree in trees:
        if part and size + len(tree) > PART:
            yield part
            part, size = [], 0
        part.append(tree)
        size += len(tree)
    if part:
        yield part


def _delete(cat: RunCatalog, ids: Sequence[str]) -> int:
    """Delete these runs with their logs, and what history keeps of what they changed; how many
    there still were."""
    these = "(SELECT value FROM json_each(?))"
    cat.execute(
        "DELETE FROM touched WHERE (artifact, at, run_id) IN "
        f"(SELECT each.value, {at_of('r')}, r.id FROM runs r, json_each("
        "CASE WHEN json_valid(r.artifacts_json) THEN r.artifacts_json ELSE '[]' END) each "
        f"WHERE r.id IN {these})",
        (json.dumps(ids),),
    )
    return len(
        cat.execute(f"DELETE FROM runs WHERE id IN {these} RETURNING id", (json.dumps(ids),))
    )


def _old_logs(cat: RunCatalog, before: str) -> int:
    (row,) = cat.query("SELECT count(*) AS n FROM logs WHERE kept_at < ?", (before,))
    return int(row["n"])


def _prune(cat: RunCatalog, before: str) -> int:
    return len(cat.execute("DELETE FROM logs WHERE kept_at < ? RETURNING run_id", (before,)))


# -- the file's size ----------------------------------------------------------------------------


def _smaller(cat: RunCatalog) -> Issue | None:
    """Give the room of deleted rows back to the disk, when that is worth it; why not, when it was
    and could not be done. SQLite uses the room again by itself, so nothing is lost then."""
    page, free = cat.pragma("page_size"), cat.pragma("freelist_count")
    left = cat.size() - free * page
    if free * page < MIB or free * page < FREE * cat.size():
        return None
    if left > MOST_LEFT:
        why = f"{human_size(left)} of history stay, and to write them anew keeps toft waiting"
        return _keeps_size(free * page, why, "Delete more: toft runs gc --older-than 30d")
    if cat.log_is_due:  # a new file would only wait in the log, as large as that
        return _keeps_size(free * page, READ, LATER)
    # in memory: a copy of the history has no place in the computer's temp folder
    cat.execute("PRAGMA temp_store = MEMORY")
    try:
        cat.execute("VACUUM")
    except HandlerError as exc:
        return _keeps_size(free * page, exc.message, LATER)
    cat.empty_log()
    return _keeps_size(free * page, READ, LATER) if cat.log_is_due else None


def _keeps_size(free: int, why: str, hint: str) -> Issue:
    return Issue(
        KEEPS_SIZE,
        f"the file of the run history keeps its size, with {human_size(free)} free in it for new "
        f"runs: {why}",
        hint,
    )


HANDLERS = (Gc,)
