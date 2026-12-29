"""How the end of a run is told from outside its call, which is gone: that of a job that was
cancelled, or of a run that its process left behind."""

from __future__ import annotations

import functools
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from toft.contracts import Issue
from toft.core.interrupts import unbroken
from toft.dispatch import Handler
from toft.dispatch.dispatcher import told_whole, with_progress
from toft.dispatch.jobs import JobReport, left_log
from toft.dispatch.progress import read_progress
from toft.runs.catalog import LeftRun, RunHistory


@dataclass(frozen=True)
class Told:
    """What telling of a run's end warned of, and whether all of it was told."""

    warnings: Sequence[Issue] = ()
    whole: bool = True


class TellsEnds(Handler):
    """What ends the run of a call from outside it: an operation that keeps how its own runs end
    (`Handler.ends_with`) could not be told as it did, so it is told now."""

    def _tell(self, ended: Sequence[LeftRun]) -> Told:
        """Have the operation that each run's own ends with write that it was interrupted. What
        that warns of, or a problem doing so, as warnings. To be called with run history
        closed, as the operation is a call of its own."""
        told = [self._tell_of(run) for run in ended]
        return Told(tuple(w for one in told for w in one.warnings), all(one.whole for one in told))

    def _tell_of(self, run: LeftRun) -> Told:
        if run.dry_run:  # a dry run's end is never kept
            return Told()
        return self._tell_end(run.id, run.operation, "interrupted")

    def _tell_cancelled(self, job: JobReport, reason: str, left: Sequence[Issue] = ()) -> Told:
        """End the run of a job whose end was taken as cancelled, for `reason`: in run history,
        with where it ran, what its worker wrote and what it `left` in lake tables, and with the
        operation its own ends with, which is told how far it got. A main that lives tells of it
        too: whoever is first."""
        history = RunHistory.for_session(self.context.tenant, self.context.config)
        # the cancel took the job's end, so what its call recorded meanwhile (JOB_CANCELLED)
        # gives way; its log stays, and so does where it ran
        history.cancelled(
            job.run_id,
            reason,
            worker_log=left_log(job.temp_folder, history.max_log_bytes),
            report=job.placement.report(),
            warnings=left,
        )
        if job.at_end is None:
            return Told()
        progress = with_progress(None, read_progress(job.temp_folder))
        return self._tell_end(job.run_id, job.operation, "cancelled", job.at_end, progress)

    def _tell_end(
        self,
        run_id: str,
        operation: str,
        status: str,
        params: Mapping[str, Any] = MappingProxyType({}),
        value: Any = None,
    ) -> Told:
        """Have the operation that a run of `operation` ends with write that it ended so, with
        `params` (what its plan gave for it, where that is known) and `value`."""
        cls = self._operations.get(operation)  # none: its plugin is not installed now
        if cls is None or cls.ends_with is None:
            return Told()
        tenant = self.context.tenant
        if tenant.session_tenant is not tenant:  # the call would write in personal's catalog
            why = f"it ran in {tenant.session_tenant.name}, and this call reads {tenant.name}"
        else:
            told = {**params, "run": run_id, "status": status}
            # Ctrl-C waits for the calls it makes too: half an end is never told again
            done = unbroken(self.context.dispatch)(cls.ends_with, value, check=False, **told)
            if done.ok:
                return Told(done.warnings, told_whole(done))
            why = ", ".join(dict.fromkeys(e.code for e in done.errors))
        not_recorded = Issue(
            "END_NOT_RECORDED",
            f"{cls.ends_with} did not write that run {run_id} was {status} ({why})",
            f"Run history has it: toft runs show {run_id}. `toft doctor` looks at the "
            "tenant's catalogs.",
        )
        return Told((not_recorded,), whole=False)

    @functools.cached_property
    def _operations(self) -> dict[str, type[Handler]]:
        modules = self.context.dispatcher.modules()
        return {handler.name: handler for spec in modules for handler in spec.handlers}
