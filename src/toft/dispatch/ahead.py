"""What is done for a job ahead of its run: whether its features can be installed together, its
runtime made ready, and what would refuse it. Hidden operations every executor module shares, as it
does `explain` (`toft.dispatch.explain`), for the module whose call it is: `pipeline.save` asks the
first (`runtimes.conflicts`), `pipeline.prepare` the second (`runtimes.ensure`) and
`pipeline.doctor` the third (`runtimes.refusals`).

Each plans the call for its features alone (`Planner.features_only`): it runs nothing, fetches no
secret, and goes on where a run would be refused.

**Conflicts.** uv finds a clash of features by locking them together, which takes seconds and the
index. What `[tool.uv] conflicts` in the checkout's `pyproject.toml` declares is known without it:
so a pipeline is refused as it is saved."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue
from toft.core import checkout as source
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch.calls import explain_plan
from toft.dispatch.dispatcher import refuse_unless_caller
from toft.dispatch.explain import Explain, ExplainParams
from toft.dispatch.handler import Handler, Outcome, Request
from toft.dispatch.planner import Plan

# what to do about it, also when only uv finds out
TWO_PIPELINES = (
    "Make two pipelines of it, each with the steps that need one of them: the first writes its "
    "rows to a lake table, and the second reads that."
)


def _declared() -> Sequence[source.Clash]:
    root = source.checkout()
    return () if root is None else source.declared_conflicts(root)


def clash_of(features: Iterable[str]) -> tuple[str, ...]:
    """Those of `features` that the checkout declares can't be installed together."""
    return source.conflicting(_declared(), features)


def refuse_conflict(features: Iterable[str]) -> None:
    """ENV_CONFLICT, naming them, when two or more of `features` can't be installed together."""
    clash = clash_of(features)
    if clash:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "ENV_CONFLICT",
            f"{' and '.join(clash)} can't be installed in one runtime, and a pipeline runs in one",
            f"The checkout's pyproject.toml declares it ([tool.uv] conflicts). {TWO_PIPELINES}",
        )


class Conflicts(Handler):
    """Refuse a job whose features can't be installed together (ENV_CONFLICT), before it runs.

    A checkout that declares no conflicts asks nothing. What refuses the call otherwise is the
    call's own to say, as it runs. A subclass gives the `name` and `module`."""

    params_cls = ExplainParams
    safety_tier = "S0"
    reads_only = True
    hidden = True
    child_only = True

    def on_handle(self, request: Request) -> Outcome:
        p, plan = request.params, None
        if _declared():
            try:
                _, plan = explain_plan(self.context, p.operation, p.params, features_only=True)
            except HandlerError:  # its run says it
                plan = None
        if plan is not None and plan.as_job:
            refuse_conflict(plan.features)
        return Outcome(report={"operation": p.operation})


class Refusals(Explain):
    """Tell what would refuse a call if it were made now, in the words the call would say it in.

    It goes on past what refuses one part, to tell all of them, and past what only a run is given (a
    variable without a value). It runs nothing, fetches no secret and asks no server, so what only
    those could say is not told. A subclass gives the `name` and `module`, and what the executor
    knows of the runtime (`runtime_of`)."""

    hidden = True
    child_only = True

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        try:
            _, plan = explain_plan(self.context, p.operation, p.params, features_only=True)
        except HandlerError as exc:  # nothing after it can be told
            return Outcome(report=_refused([Issue.from_error(exc)]))
        if plan is None:
            return Outcome(report=_refused([]))
        # in the call's own words, when it says them: which of its parts it is
        found = [*(plan.unsure or tuple(refused.error for refused in plan.refused))]
        if plan.as_job:
            found += self.runtime_of(plan)[1]
        return Outcome(report=_refused(found))


def _refused(found: Iterable[Issue]) -> dict[str, Any]:
    told = [{"code": one.code, "message": one.message, "hint": one.hint} for one in found]
    return {"refusals": told}


@dataclass(frozen=True, kw_only=True)
class EnsureParams(ExplainParams):
    dry_run: bool = field(
        default=False, metadata={"help": "Only say what would change; change nothing."}
    )
    made_for: str | None = field(
        default=None,
        metadata={"help": "Whose own runtime to look for (`pipeline:ID`): one unused is told."},
    )


class Ensure(Handler):
    """Make the runtime of a call ready, with what the call needs, without running the call.

    What would refuse a part of the call is a warning: what that part needs may be missing then,
    so nothing is taken away. With `made_for`, `unused` in the report is the runtime made for that
    pipeline alone which the call does not run in. A subclass gives the `name` and `module`, and
    knows the runtimes (`made_ready`, `own_runtime`)."""

    params_cls = EnsureParams
    safety_tier = "S1"
    hidden = True
    child_only = True
    history_keys = ("operation", "runs_in", "installed", "removed", "dry_run")

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        refuse_unless_caller(
            request,
            self.name,
            (p.operation.partition(".")[0],),  # the module whose operation it is
            "See what any call would do, with nothing made: toft runtimes explain OPERATION",
        )
        handler, plan = explain_plan(self.context, p.operation, p.params, features_only=True)
        own = None if p.made_for is None else self.own_runtime(p.made_for)
        report: dict[str, Any] = {"operation": p.operation, "dry_run": p.dry_run, "unused": own}
        if plan is None or (handler.planned_in_main and not plan.as_job):
            return Outcome(report={**report, "runs_in": "main"})
        # in the call's own words, when it says them: which of its parts it is
        unsure = plan.unsure or tuple(refused.error for refused in plan.refused)
        exact = plan.exact and not unsure
        made, warnings = self.made_ready(plan, exact=exact, dry_run=p.dry_run)
        report |= {"runs_in": "runtime", "features": sorted(plan.features), **made}
        if plan.made_for is not None:  # it runs in its own
            report["unused"] = None
        return Outcome(report=report, warnings=(*unsure, *warnings))

    def made_ready(
        self, plan: Plan, *, exact: bool, dry_run: bool
    ) -> tuple[Mapping[str, Any], tuple[Issue, ...]]:
        """What was done to the plan's runtime, or with `dry_run` would be, for the report, and
        any warnings. Nothing by default: an inline executor uses no runtime."""
        return {"runtime": None, "installed": [], "removed": []}, ()

    def own_runtime(self, made_for: str) -> str | None:
        """The name of the runtime made for `made_for` alone, if there is one."""
        return None
