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
has nothing to tell of it but whether it is pinned there, and what links to it."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from toft.contracts import Issue
from toft.core import ages
from toft.core.sql_text import LAKES
from toft.dispatch import HandlerContext
from toft.dispatch.fetch import fetches_of
from toft_query.catalog import QueryCatalog
from toft_query.listing import Listed
from toft_query.params import QUERY
from toft_query.users import Users

type Report = dict[str, Any]

FETCHES = fetches_of(QUERY)
PIPELINES = "pipeline"  # the plugin, which may not be there, and what opened a run of its
LAST_RUNS = 5  # the runs of a query that its page shows
THE_LAKES = "the lakes"  # what such a query runs on, which has no profile: no profile is called so
OF_THE_LEVEL = ("pinned", "used_by")  # of one of personal's, what is the tenant's that reads it
# a query as list gives it, beside what it says of itself: the columns and their types
COLUMNS = {
    "runs_on": str,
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
NEEDED = ("last_status", "last_run_at", "last_rows", "runs_30d", "runs_on", "pinned", "tags")


@dataclass
class Used:
    """How one query is used. `runs`: its last ones, the newest first. `here` is not so of one of
    personal's that a tenant reads: it runs in personal alone, and nothing of that is told in the
    tenant but what is the tenant's, whether it is pinned there and what links to it."""

    here: bool = True
    lakes: bool = False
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
                "runs_on": THE_LAKES if self.lakes else self.profile,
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
        return {k: v if self.here or k in OF_THE_LEVEL else None for k, v in told.items()}


@dataclass
class Asked:
    """The queries of one level that are asked about, with what is known of each so far; `alone`:
    the level has others, of which nothing is read."""

    catalog: QueryCatalog | None
    queries: Sequence[Listed]
    alone: bool = False

    def __post_init__(self) -> None:
        self.used = {
            q.artifact.id: Used(
                here=not q.artifact.name.personal,
                lakes=q.query is not None and q.query.engine == LAKES,
            )
            for q in self.queries
        }
        self.names = {q.artifact.name.name: q.artifact.id for q in self.queries}

    @property
    def run_here(self) -> bool:
        """Whether they run at the level that asks: not so of personal's in a tenant."""
        return bool(self.queries) and not self.queries[0].artifact.name.personal

    def id_of(self, ref: str) -> str | None:
        """The query that another module calls so, by its id or its name; None when it is none of
        these."""
        return ref if ref in self.used else self.names.get(ref)

    def of(self, ref: str) -> Used | None:
        """What is known of that one."""
        return self.used.get(self.id_of(ref) or "")


class Usage:
    """Asks the other modules for it; what one can't tell is in `warnings`."""

    def __init__(self, context: HandlerContext, warnings: list[Issue]) -> None:
        self.context = context
        self.warnings = warnings

    def lines(self, catalog: QueryCatalog | None, queries: Sequence[Listed]) -> dict[str, Used]:
        """How each of a level's queries is used, by its id, with its newest run alone: what a list
        shows of it."""
        asked = Asked(catalog, queries)
        self._pins(asked)
        if asked.run_here:
            self._ran(asked, 1)
        return asked.used

    def whole(
        self,
        catalog: QueryCatalog | None,
        queries: Sequence[Listed],
        *,
        last: int = LAST_RUNS,
        alone: bool = False,
    ) -> dict[str, Used]:
        """The same with its `last` runs and with who uses it: what its page shows. `alone`: they
        are not all that the level has."""
        asked = Asked(catalog, queries, alone)
        self._pins(asked)
        ran, piped = self._ran(asked, last, notebooks=True) if asked.run_here else ({}, {})
        Users(self.ask, asked, self.warnings).add(ran, piped)
        return asked.used

    def ask(self, what: str, operation: str, **params: Any) -> Report:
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

    def _ran(self, asked: Asked, last: int, **more: bool) -> tuple[Report, Report]:
        """Add the runs of each query and what it runs on; give what run history and the pipelines
        said, which know who uses it as well."""
        these, texts = {}, {}
        if asked.alone and asked.catalog is not None:
            these = {"of": [*asked.used, *asked.names]}
            # a pipeline may have called it otherwise when it ran
            texts = {"names": list(asked.names), "texts": asked.catalog.digests_of(asked.used)}
        ran = self.ask(
            "How the queries ran", "runs.ran", operations=list(FETCHES), after=asked.names,
            last=last, days=ages.LATELY, tell=["profile"], **these, **more,
        )  # fmt: skip
        piped = {}
        if PIPELINES in {module.name for module in self.context.dispatcher.modules()}:
            piped = self.ask(
                "How the pipelines ran the queries", "pipeline.ran_queries",
                last=last, days=ages.LATELY, **texts,
            )  # fmt: skip
        self._own_runs(asked, ran.get("ran", ()))
        self._steps(asked, piped.get("queries", ()))
        for one in asked.used.values():
            one.runs.sort(key=lambda run: (run["started_at"], run["run_id"]), reverse=True)
        self._where(asked)
        for one in asked.used.values():
            del one.runs[last:]
            for run in one.runs:
                del run["profile"]  # it says what the query runs on, and run history has it
        return ran, piped

    def _own_runs(self, asked: Asked, ran: Iterable[Report]) -> None:
        """What run history has of each query, by its id and by its name."""
        for of in ran:
            if (used := asked.of(of["of"])) is None:
                continue
            used.times += of["times"]
            used.runs += (
                _run(
                    run,
                    opened_by=run["opened_by"],
                    opener=run["notebook"],
                    profile=run["params"].get("profile"),
                )
                for run in of["runs"]
            )

    def _steps(self, asked: Asked, ran: Sequence[Report]) -> None:
        """What the pipelines have of each query, by the text that ran."""
        texts = {one["sha256"] for one in ran if one["sha256"] is not None}
        holding = asked.catalog.holding_any(texts) if asked.catalog is not None and texts else {}
        for one in ran:
            named = asked.names.get(one["name"])
            ids = holding.get(one["sha256"], set()) if one["sha256"] is not None else {named}
            id_ = named if named in ids else next(iter(ids)) if len(ids) == 1 else None
            if id_ is None or (used := asked.used.get(id_)) is None:
                continue
            used.times += one["times"]
            used.runs += (
                _run(run, opened_by=PIPELINES, opener=run["pipeline"], profile=run["profile"])
                for run in one["runs"]
            )

    # -- what it runs on, and whether it is pinned -------------------------------------------

    def _where(self, asked: Asked) -> None:
        """The profile that its page was given last, else the one that its last run had, in a
        pipeline too; and that one's environment, None when there is no such profile any more. A
        query over the lakes runs on none."""
        given = asked.catalog.profiles_given() if asked.catalog is not None else {}
        for id_, one in asked.used.items():
            if not one.lakes:
                one.profile = given.get(id_) or (one.runs[0]["profile"] if one.runs else None)
        if not any(one.profile for one in asked.used.values()):
            return
        profiles = self.ask("The environment of the profiles", "vault.list").get("profiles", ())
        environments = {row["name"]: row["environment"] for row in profiles}
        for one in asked.used.values():
            one.environment = environments.get(one.profile or "")

    def _pins(self, asked: Asked) -> None:
        for query in asked.queries:
            asked.used[query.artifact.id].pinned = query.artifact.shown_id in self._pinned

    @cached_property
    def _pinned(self) -> set[str]:
        """The queries that are pinned at the level, of personal's too, by their ids there."""
        found = self.ask("What is pinned", "artifacts.find", type=QUERY, pinned=True, level="all")
        return {one["id"] for one in found.get("artifacts", ())}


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
