"""`runtimes explain`: what a call would do, planned without running it.

The shared handler (`toft.dispatch.explain`) plans the call as the executor would and names
what it would be granted; this one adds the runtime the call would use, worked out by
`ensure_runtime`'s rules (`foresee`). It changes nothing: no runtime is made, installed or
locked, no secret is fetched and no write is granted. It reports names only, never a value:
the operation's params and the answers main read for it stay out of its result and its run
history.

Ported from debox 1291f13: src/debox/runtimes/explain.py."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from toft.contracts import Issue
from toft.dispatch import Plan
from toft.dispatch.explain import Explain as _Explain
from toft.runtimes.ensure import Foreseen, foresee
from toft.runtimes.names import MODULE_NAME


class Explain(_Explain):
    """Show what a call would need and be allowed, by name, without running it.

    Names the features, the runtime it would use, what it would install, and the profiles,
    scopes and operations it would be granted. Never values; nothing is made or fetched."""

    name = "runtimes.explain"
    module = MODULE_NAME

    def runtime_of(self, plan: Plan) -> tuple[Mapping[str, Any], tuple[Issue, ...]]:
        with self.context.at_home() as home:  # whose runtime the call would use
            seen = foresee(
                home,
                plan.features,
                runtime=plan.runtime,
                made_for=plan.made_for,
                takes_over=plan.takes_over,
                exact=plan.exact,
            )
        report: dict[str, Any] = {
            "runtime": seen.runtime,
            "would": would(seen),
            "install": [*seen.create_with, *seen.install],
        }
        if seen.remove:
            report["remove"] = list(seen.remove)
        if seen.conflict is not None:  # what an ENV_CONFLICT in default would make instead
            report["on_conflict"] = seen.conflict
        warnings = (Issue.from_error(seen.refused),) if seen.refused is not None else ()
        return report, warnings


def would(seen: Foreseen) -> str:
    """What `ensure_runtime` would do, as one sentence: `create runtime default with toft
    only (first runtime call); then install db[oracle] into it`."""
    if seen.refused is not None:
        return f"stop: {seen.refused.code}: {seen.refused.message}"
    steps: list[str] = []
    if seen.create:
        made_with = f" with {', '.join(seen.create_with)}" if seen.create_with else ""
        steps.append(f"create runtime {seen.runtime} {seen.create}{made_with}")
    if seen.first is not None:
        verb, why = seen.first
        first = f"{verb} it" if steps else f"{verb} runtime {seen.runtime} first"
        steps.append(f"{first}, as {why}")
    gone = f"remove {', '.join(seen.remove)} from"
    if seen.remove and seen.apart:
        where = "it" if steps else f"runtime {seen.runtime}"
        steps.append(f"{gone} {where}, which this run can't have beside its own")
    if seen.install:
        into = "it" if steps else f"runtime {seen.runtime}"
        steps.append(f"install {', '.join(seen.install)} into {into}")
    if seen.remove and not seen.apart:
        where = "it" if steps else f"runtime {seen.runtime}"
        steps.append(f"{gone} {where}, once no other run uses it")
    return "; then ".join(steps) or f"use runtime {seen.runtime}"


HANDLERS = (Explain,)
