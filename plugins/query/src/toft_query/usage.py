"""How each saved query is used: what it runs on, how its last runs went, how often it ran lately,
whether it is pinned, and who uses it. `query.list`, `query.show` and the page Queries
(`query.overview`) say it, and each says the same, as all of it is put together here.

Other modules know most of it, and each is asked once, whatever the number of queries: run history
(`runs.ran`, which knows the notebooks and the presets too), the pipelines (`pipeline.ran_queries`:
a pipeline runs the text of a query as a step of its own, which is no run of the query's), the
artifacts (pins and links), the vault and the work list. What one of them can't tell is a warning,
and never told as none.

**Whose a run is.** Run history has the query's id of a run that found it, and else the name that
was asked for: that one is the query's only from when it was made, as another had the name before. A
pipeline's run has the text that ran: it is the query's that holds the text, and of several the one
that is called as the pipeline called it.

It is of the call's own level. A query of personal runs in personal alone, so a tenant that lists it
has nothing to tell of it but whether it is pinned there."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from toft.contracts import Issue
from toft.core.sql_text import LAKES
from toft.dispatch import HandlerContext
from toft_query.catalog import QueryCatalog
from toft_query.listing import Listed
from toft_query.params import QUERY

type Report = dict[str, Any]

FETCHES = ("query.fetch_one", "query.fetch_many", "query.fetch_all")
DAYS = 30  # how often a query ran: in so many days
PIPELINES = "pipeline"  # the plugin, which may not be there, and what opened a run of its
LAST_RUNS = 5  # the runs of a query that its page shows
NAMED = 5  # pipelines that a warning names
# a query as list gives it, beside what it says of itself: the columns and their types
COLUMNS = {
    "profile": str,
    "environment": str,
    "pinned": bool,
    "last_run_at": str,
    "last_status": str,
    "last_rows": int,
    "last_seconds": float,
    "last_code": str,
    "last_from": str,
    "last_run": str,
    "runs_30d": int,
}
# those of them that a person looks for in the list, the most wanted first
NEEDED = ("last_status", "last_run_at", "last_rows", "runs_30d", "profile", "pinned", "tags")


@dataclass
class Used:
    """How one query is used. `runs`: its last ones, the newest first. `here` is not so of one of
    personal's that a tenant reads: it runs in personal alone, and nothing of that is told in the
    tenant but whether it is pinned there."""

    here: bool = True
    profile: str | None = None
    environment: str | None = None
    pinned: bool = False
    times: int = 0
    runs: list[Report] = field(default_factory=list)
    by: list[Report] = field(default_factory=list)

    def told(self) -> Report:
        """All of it, as the page of a query has it."""
        return self._known(
            {
                "profile": self.profile,
                "environment": self.environment,
                "pinned": self.pinned,
                "runs_30d": self.times,
                "runs": self.runs,
                "used_by": self.by,
            }
        )

    def line(self) -> Report:
        """It as a list has it (`COLUMNS`)."""
        last = self.runs[0] if self.runs else {}
        return self._known(
            {
                "profile": self.profile,
                "environment": self.environment,
                "pinned": self.pinned,
                "last_run_at": last.get("started_at"),
                "last_status": last.get("status"),
                "last_rows": last.get("rows"),
                "last_seconds": last.get("seconds"),
                "last_code": last.get("code"),
                "last_from": last.get("opener") or last.get("opened_by"),
                "last_run": last.get("run_id"),
                "runs_30d": self.times,
            }
        )

    def _known(self, told: Report) -> Report:
        return told if self.here else dict.fromkeys(told) | {"pinned": self.pinned}


class Usage:
    """Asks the other modules for it; what one can't tell is in `warnings`."""

    def __init__(self, context: HandlerContext, warnings: list[Issue]) -> None:
        self.context = context
        self.warnings = warnings

    def of(
        self,
        catalog: QueryCatalog | None,
        queries: Sequence[Listed],
        *,
        last: int = 1,
        users: bool = False,
        alone: bool = False,
    ) -> dict[str, Used]:
        """How each of the `queries` of a level is used, by its id: with its `last` runs, and with
        its `users` when those are asked for. `alone`: they are not all that the level has, so
        nothing is read of the others."""
        used = {
            one.artifact.id: Used(
                here=not one.artifact.name.personal, pinned=one.artifact.shown_id in self._pinned
            )
            for one in queries
        }
        if not queries or queries[0].artifact.name.personal:
            return used
        names = {one.artifact.name.name: one.artifact.id for one in queries}
        only = [*used, *names] if alone else None
        ran = self._ask(
            "How the queries ran", "runs.ran",
            operations=list(FETCHES), of=only, after=names, last=last, days=DAYS, tell=["profile"],
        )  # fmt: skip
        piped = {}
        if PIPELINES in {module.name for module in self.context.dispatcher.modules()}:
            these = {}
            if alone and catalog is not None:  # a pipeline may have called it otherwise
                these = {"names": list(names), "texts": catalog.digests_of(used)}
            piped = self._ask(
                "How the pipelines ran the queries", "pipeline.ran_queries",
                last=last, days=DAYS, **these,
            )  # fmt: skip
        self._runs(used, names, ran.get("ran", ()))
        self._steps(used, names, piped.get("queries", ()), catalog)
        for one in used.values():
            one.runs.sort(key=lambda run: (run["started_at"], run["run_id"]), reverse=True)
        over_lakes = {one.artifact.id for one in queries if one.query and one.query.engine == LAKES}
        self._where({id_: one for id_, one in used.items() if id_ not in over_lakes}, catalog)
        if users:
            self._users(used, names, ran, piped)
        for one in used.values():
            del one.runs[last:]
            for run in one.runs:
                del run["profile"]  # it says what the query runs on, and run history has it
        return used

    def _ask(self, what: str, operation: str, **params: Any) -> Report:
        """The report of another module's read, which leaves no run; nothing, and a warning that
        `what` is not known, when it fails."""
        result = self.context.read(operation, check=False, **params)
        self.warnings.extend(result.warnings)
        if result.ok:
            return dict(result.report)
        why = result.errors[0]
        self.warnings.append(
            Issue(why.code, f"{what} is not known: {why.message}", why.hint, why.category)
        )
        return {}

    # -- its runs ----------------------------------------------------------------------------

    def _runs(
        self, used: Mapping[str, Used], names: Mapping[str, str], ran: Iterable[Report]
    ) -> None:
        """What run history has of each query, by its id and by its name."""
        for of in ran:
            id_ = of["of"] if of["of"] in used else names.get(of["of"])
            if id_ is None:
                continue
            used[id_].times += of["times"]
            used[id_].runs += (
                _run(
                    run,
                    opened_by=run["opened_by"],
                    opener=run["notebook"],
                    profile=run["params"].get("profile"),
                )
                for run in of["runs"]
            )

    def _steps(
        self,
        used: Mapping[str, Used],
        names: Mapping[str, str],
        ran: Sequence[Report],
        catalog: QueryCatalog | None,
    ) -> None:
        """What the pipelines have of each query, by the text that ran."""
        texts = {one["sha256"] for one in ran if one["sha256"] is not None}
        holding = catalog.holding_any(texts) if catalog is not None and texts else {}
        for one in ran:
            named = names.get(one["name"])
            ids = holding.get(one["sha256"], set()) if one["sha256"] is not None else {named}
            id_ = named if named in ids else next(iter(ids)) if len(ids) == 1 else None
            if id_ is None or id_ not in used:
                continue
            used[id_].times += one["times"]
            used[id_].runs += (
                _run(run, opened_by=PIPELINES, opener=run["pipeline"], profile=run["profile"])
                for run in one["runs"]
            )

    # -- what it runs on, and whether it is pinned -------------------------------------------

    def _where(self, used: Mapping[str, Used], catalog: QueryCatalog | None) -> None:
        """The profile that its page was given last, else the one that its last run had, in a
        pipeline too; and that one's environment, None when there is no such profile any more. A
        query over the lakes runs on none."""
        given = catalog.profiles_given() if catalog is not None else {}
        for id_, one in used.items():
            one.profile = given.get(id_) or (one.runs[0]["profile"] if one.runs else None)
        if not any(one.profile for one in used.values()):
            return
        profiles = self._ask("The environment of the profiles", "vault.list").get("profiles", ())
        environments = {row["name"]: row["environment"] for row in profiles}
        for one in used.values():
            one.environment = environments.get(one.profile or "")

    @cached_property
    def _pinned(self) -> set[str]:
        """The queries that are pinned at the level, of personal's too, by their ids there."""
        found = self._ask("What is pinned", "artifacts.find", type=QUERY, pinned=True, level="all")
        return {one["id"] for one in found.get("artifacts", ())}

    # -- who uses it -------------------------------------------------------------------------

    def _users(
        self, used: Mapping[str, Used], names: Mapping[str, str], ran: Report, piped: Report
    ) -> None:
        """Who uses each query: the pipelines and the presets that run it, the notebooks that did,
        and the documents, tasks and other artifacts that link to it. Each once: one that runs it
        says so, whether it links to it too or not."""
        for one in piped.get("run_by", ()):
            if (id_ := names.get(one["query"])) is not None:
                steps = one["steps"]
                how = f"its step{'s' if len(steps) > 1 else ''} {', '.join(steps)}"
                used[id_].by.append(_user("pipeline", one["name"], one["id"], how, steps=steps))
        if may := piped.get("may_run"):
            said = ", ".join(f"`{one['name']}`" for one in may[:NAMED])
            more = f" and {len(may) - NAMED} more" if len(may) > NAMED else ""
            self.warnings.append(
                Issue(
                    "USES_UNSURE",
                    f"these pipelines can't be read, so they may run any query: {said}{more}",
                    "See what is wrong: toft pipeline doctor",
                )
            )
        for one in ran.get("presets", ()):
            if (id_ := one["of"] if one["of"] in used else names.get(one["of"])) is not None:
                used[id_].by.append(_user("preset", one["name"], one["id"], "runs it"))
        self._notebooks(used, names, ran.get("ran", ()))
        self._linked(used)

    def _notebooks(
        self, used: Mapping[str, Used], names: Mapping[str, str], ran: Iterable[Report]
    ) -> None:
        """The notebooks that ran it, as far back as run history goes. A run knows the name of the
        notebook's file and none of the folders it is in, so one whose name two have has no id."""
        made: dict[str, Counter[str]] = {}
        for of in ran:  # twice for a query of which some runs are known by its name alone
            id_ = of["of"] if of["of"] in used else names.get(of["of"])
            if of["notebooks"] and id_ is not None:
                made.setdefault(id_, Counter()).update(of["notebooks"])
        if not made:
            return
        found = self._ask(
            "Which notebook ran a query", "artifacts.find", type="notebook", limit=10**6
        )
        called: dict[str, list[Report]] = {}
        for one in found.get("artifacts", ()):
            called.setdefault(one["name"].rpartition("/")[2], []).append(one)
        for id_, notebooks in made.items():
            for name, times in notebooks.items():
                its = called.get(name, ())
                one = its[0] if len(its) == 1 else {"name": name, "id": None}
                how = f"ran it {'once' if times == 1 else f'{times:,} times'}"
                used[id_].by.append(_user("notebook", one["name"], one["id"], how, times=times))

    def _linked(self, used: Mapping[str, Used]) -> None:
        links = self._ask(
            "What links to the queries", "artifacts.linked", ids=list(used), direction="in"
        ).get("links", ())
        links = [
            link for link in links if link["status"] == "active" and link["end_type"] != "query"
        ]
        tasks = self._tasks({link["id"] for link in links if link["end_type"] == "task"})
        there = {(id_, one["id"]) for id_, its in used.items() for one in its.by}
        for link in links:
            at, kind = (link["of"], link["id"]), link["end_type"]
            if at in there or (kind == "task" and tasks is not None and link["id"] not in tasks):
                continue
            there.add(at)
            said = (tasks or {}).get(link["id"], {})
            how = f"{link['type'].replace('_', ' ')} it"
            used[link["of"]].by.append(_user(kind, link["name"], link["id"], how, **said))

    def _tasks(self, ids: Collection[str]) -> dict[str, Report] | None:
        """How each of these tasks stands, of those that are left to do: one that is done uses
        nothing. None when nobody can tell."""
        if not ids:
            return {}
        told = self._ask("How the tasks stand", "work.list", ids=sorted(ids), limit=len(ids))
        if "tasks" not in told:
            return None
        return {one["id"]: {"status": one["status"], "due": one["due"]} for one in told["tasks"]}


def _run(run: Report, *, opened_by: str | None, opener: str | None, profile: Any) -> Report:
    """A run as the answers tell it. `opener`: the notebook's or the pipeline's name."""
    return {
        "started_at": run["started_at"],
        "status": run["status"],
        "rows": run["rows"],
        "seconds": run["seconds"],
        "code": run["code"],
        "opened_by": opened_by,
        "opener": opener,
        "run_id": run["run_id"],
        "profile": profile,
    }


def _user(kind: str, name: str, id_: str | None, how: str, **more: Any) -> Report:
    return {"kind": kind, "name": name, "how": how, **more, "id": id_}
