"""`pipeline.ran_queries`: which pipelines run each saved query, how often they did in the last
days, and how it went in its last runs. For the query module, which shows that of each query: a
pipeline takes the SQL of a saved query and runs it as a step of its own, so run history has no run
of that query's, and the run index alone knows its rows and its seconds.

**A query is told by its name and by the text that ran** (`sha256`). A pipeline runs the revision it
was saved with, also once the query was renamed or another one took its name: whose text it is, the
query module knows.

A step has a record once it is done or failed. So a run that ended before the step, or is at that
step now, is no run of its query. Trial runs are not in the index.

**Which pipelines run it** (`run_by`) goes by the latest revision of each active one, as
`pipeline.uses` does, which is asked about one query before it changes. One that can't be read may
run any (`may_run`).

It reads the call's own level: personal's pipelines run in personal alone (light: no driver)."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import timedelta
from typing import Any

from toft.core import ages
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Handler, Outcome, Request
from toft.dispatch.named import NamedArtifact
from toft_pipeline.catalog import PipelineCatalog, RunRow
from toft_pipeline.saved import SavedPipelines
from toft_pipeline.touches import can_be_read, touched

SAVED_QUERY = "saved_query"  # the argument of a source that names one
DAYS = 30
DAYS_MAX = 36_500


@dataclass(frozen=True, kw_only=True)
class RanQueriesParams(Params):
    names: list[str] | None = field(
        default=None, metadata={"help": "Only the queries of these names (default: every one)."}
    )
    texts: list[str] = field(
        default_factory=list,
        metadata={
            "help": "With `names`, the runs of these texts too, each by its sha256: a query may "
            "have been called otherwise when they ran."
        },
    )
    last: int = field(default=1, metadata={"help": "Tell this many runs of each, the newest."})
    days: int = field(
        default=DAYS, metadata={"help": f"Count the runs of so many days (default {DAYS})."}
    )


@dataclass(frozen=True, kw_only=True)
class QueryRun:
    """A step of a pipeline's run that ran the query, and when that run began. `pipeline` is its
    name, None once it was removed, and `profile` what the step ran on, None over the lakes."""

    run_id: str
    pipeline: str | None
    step: str
    status: str
    started_at: str
    seconds: float | None
    rows: int | None
    code: str | None
    profile: str | None


@dataclass(frozen=True)
class QueryStep:
    """A step that runs a saved query, in a revision of a pipeline that ran."""

    name: str
    sha256: str | None
    step: str
    pipeline_id: str
    rev: int
    profile: str | None

    @property
    def record(self) -> str:
        """How its record begins in a run's `steps`, as `PipelineCatalog` writes them."""
        return f'{{"id":{json.dumps(self.step, ensure_ascii=False)},"op":'


class RanQueries(Handler):
    """Tell which pipelines run each saved query, how often they did, and how its last runs went."""

    name = "pipeline.ran_queries"
    module = "pipeline"
    params_cls = RanQueriesParams
    safety_tier = "S0"
    reads_only = True
    hidden = True

    def on_handle(self, request: Request[RanQueriesParams]) -> Outcome:
        p = request.params
        _check(p)
        saved = SavedPipelines(self.context)
        catalog = PipelineCatalog.existing(saved.tenant)
        if catalog is None:
            return Outcome(report={"queries": [], "run_by": [], "may_run": []})
        pipelines = saved.named.every(personal=False, status="all")[0]
        names = {one.id: one.name.name for one in pipelines}
        since = ages.stamp(ages.now() - timedelta(days=p.days))
        times: dict[tuple[str, str | None], int] = {}
        runs: dict[tuple[str, str | None], list[tuple[int, QueryRun]]] = {}
        with catalog:
            run_by, may_run = _run_by(catalog, p, pipelines)
            for one in _steps(catalog, p):
                of = (one.name, one.sha256)
                count, newest = catalog.runs_with(
                    one.pipeline_id, one.rev, one.record, since=since, limit=p.last
                )
                times[of] = times.get(of, 0) + count
                told = ((came, _told(row, one, names)) for came, row in newest)
                runs.setdefault(of, []).extend((came, run) for came, run in told if run is not None)
        found = []
        for (name, sha256), its in runs.items():
            its.sort(key=lambda pair: pair[0], reverse=True)
            if its:
                line = {"name": name, "sha256": sha256, "times": times[name, sha256]}
                last = [asdict(run) for _, run in its[: p.last]]
                found.append((its[0][0], {**line, "runs": last}))
        found.sort(key=lambda pair: pair[0], reverse=True)
        queries = [line for _, line in found]
        return Outcome(report={"queries": queries, "run_by": run_by, "may_run": may_run})


def _check(p: RanQueriesParams) -> None:
    if p.last < 1:
        raise _invalid("`last` is below 1", "Give how many runs to tell of each, e.g. 5.")
    if not 0 < p.days <= DAYS_MAX:
        raise _invalid(f"`days` is not 1 to {DAYS_MAX:,}", "Give how many days to count, e.g. 30.")


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)


def _run_by(
    catalog: PipelineCatalog, p: RanQueriesParams, pipelines: Sequence[NamedArtifact]
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Each active pipeline that runs a query in its latest revision, with the steps that do; and
    those of which nobody can tell."""
    latest = catalog.every_latest()
    run_by: list[dict[str, Any]] = []
    may_run: list[dict[str, str]] = []
    for one in sorted(pipelines, key=lambda one: one.name.name):
        if one.status != "active":
            continue
        of = {"id": one.id, "name": one.name.name}
        steps = catalog.steps(latest.get(one.id, (None, None))[1])
        if steps is None or any(not can_be_read(s) and s.says(SAVED_QUERY) for s in steps):
            may_run.append(of)
        ids: dict[str, list[str]] = {}
        for step in steps or ():
            if (query := touched(step).query) is not None:
                ids.setdefault(query, []).append(step.id or "")
        run_by += [
            {"query": query, **of, "steps": its}
            for query, its in ids.items()
            if p.names is None or query in p.names
        ]
    return run_by, may_run


def _steps(catalog: PipelineCatalog, p: RanQueriesParams) -> Iterator[QueryStep]:
    """The steps that run a saved query that is asked about, in every revision that ever ran and
    can be read."""
    for row in catalog.revisions_run(SAVED_QUERY):
        for step in catalog.steps(row) or ():
            name = touched(step).query if SAVED_QUERY in step.args else None
            sha256, profile = (_text(step.args.get(arg)) for arg in ("sha256", "profile"))
            asked = p.names is None or name in p.names or sha256 in p.texts
            if name is not None and step.id is not None and asked:
                yield QueryStep(name, sha256, step.id, row.pipeline_id, row.rev, profile)


def _text(arg: Any) -> str | None:
    return arg if isinstance(arg, str) else None


def _told(row: RunRow, of: QueryStep, names: Mapping[str, str]) -> QueryRun | None:
    """What the run's record of the step says; None when it has none."""
    step: Mapping[str, Any] | None = next((s for s in row.steps if s.get("id") == of.step), None)
    if step is None:
        return None
    error = step.get("error")
    return QueryRun(
        run_id=row.run_id,
        pipeline=names.get(row.pipeline_id),
        step=of.step,
        status="success" if error is None else "failed",
        started_at=row.started_at,
        seconds=step.get("seconds"),
        rows=step.get("rows"),
        code=None if error is None else error.get("code"),
        profile=of.profile,
    )
