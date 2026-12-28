"""What is done for a job ahead of its run, in the runtimes module: the shared operations
(`toft.dispatch.ahead`) with what only this module knows, the runtime. `runtimes.ensure` does what
the executor would before it runs the call (`ensure_runtime`), so the next run waits for no
download and no build; a dry run says what that is."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from toft.contracts import Issue
from toft.dispatch import Plan, ahead
from toft.runtimes.catalog import RuntimeCatalog
from toft.runtimes.ensure import ensure_runtime, foresee
from toft.runtimes.explain import Explain, would
from toft.runtimes.names import MODULE_NAME


class Conflicts(ahead.Conflicts):
    """Refuse a job whose features can't be installed together, before it runs."""

    name = "runtimes.conflicts"
    module = MODULE_NAME


class Refusals(ahead.Refusals, Explain):
    """Tell what would refuse a call if it were made now, its runtime too."""

    name = "runtimes.refusals"
    module = MODULE_NAME


class Ensure(ahead.Ensure):
    """Make the runtime of a call ready, with what the call needs, without running the call."""

    name = "runtimes.ensure"
    module = MODULE_NAME

    def made_ready(
        self, plan: Plan, *, exact: bool, dry_run: bool
    ) -> tuple[Mapping[str, Any], tuple[Issue, ...]]:
        keys = ("runtime", "made_for", "takes_over")
        where: dict[str, Any] = {key: getattr(plan, key) for key in keys}
        with self.context.at_home() as home:  # whose runtime the call would use
            if dry_run:
                seen = foresee(home, plan.features, **where, exact=exact)
                if seen.refused is not None:
                    raise seen.refused
                said = {
                    "runtime": seen.runtime,
                    "installed": [*seen.create_with, *seen.install],
                    "removed": list(seen.remove),
                    "would": would(seen),
                }
                return said, ()
            # nothing waits for it, so it may wait for the runs that use the runtime
            ready = ensure_runtime(home, plan.features, **where, exact=exact, waits=True)
        ready.lock.release()
        said = {
            "runtime": ready.row.name,
            "installed": list(ready.installed),
            "removed": list(ready.removed),
        }
        return said, ready.warnings

    def own_runtime(self, made_for: str) -> str | None:
        with self.context.at_home() as home:
            assert home.tenant is not None  # its operations all need one
            there = RuntimeCatalog.existing(home.tenant)
            if there is None:
                return None
            with there as catalog:
                return next((row.name for row in catalog.all() if row.made_for == made_for), None)


HANDLERS = (Conflicts, Refusals, Ensure)
