"""`pipeline.doctor`, which `toft doctor` runs: the saved pipelines that can't run any more.

It plans a run of each, as `pipeline.run` would, and runs none (`runtimes.refusals`): so it finds
what a run is refused for, in the same words, and can't say something else than the run does.

Light: no driver."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator, Sequence
from typing import Any

from toft.contracts import Issue
from toft.core.personal import from_tenant, personal_part
from toft.dispatch import Outcome, Request
from toft.dispatch.doctor import Finding, of_personal, report_of
from toft.dispatch.handler import without_child_run
from toft_pipeline.catalog import PipelineCatalog
from toft_pipeline.handlers import PipelineHandler
from toft_pipeline.own_runtime import RUN
from toft_pipeline.saved import UPGRADE, PipelineLine

MAY_COME = ("FILE_NOT_FOUND",)  # what is no fault of the pipeline, nor for the owner to mend


class Doctor(PipelineHandler):
    """List the saved pipelines whose latest revision can't run any more, and what is in the way.

    PIPELINE_CANT_RUN: a run would be refused before its first step. A step, a function, a table, a
    lake, a saved query, a lookup, a vault profile or the runtime it names is gone, a plugin that a
    step needs is not installed, or a newer toft saved it. PIPELINE_FIELDS_IGNORED: a newer toft
    saved it with something that this one leaves out. From a tenant, also why personal's pipelines
    can't be read. It runs none, and asks no database and no server: a column that is gone there, a
    password that is wrong and rows that a check refuses show only as one runs. A file that is not
    there is no finding, as it may come each day."""

    name = "pipeline.doctor"
    safety_tier = "S0"
    reads_only = True
    history_keys = ("found",)

    def on_handle(self, request: Request) -> Outcome:
        saved = self.saved
        lines = [one for one in saved.listing().pipelines if personal_part(one.id) is None]
        findings = [found for line in lines for found in self._of(line)]
        if from_tenant(saved.tenant):
            findings += of_personal(PipelineCatalog, UPGRADE, "pipelines")
        said = report_of(findings, repair=False)
        return dataclasses.replace(said, report={"pipelines": len(lines), **said.report})

    def _of(self, line: PipelineLine) -> Iterator[Finding]:
        if line.problem is not None:  # its revision can't be read, so nothing of it is planned
            yield _cant_run(line, [line.problem])
            return
        asked: dict[str, Any] = {"operation": RUN, "params": {"name": line.name}}
        told = self.context.read("runtimes.refusals", **asked).report["refusals"]
        why = [Issue(**one) for one in told if one["code"] not in MAY_COME]
        if why:
            yield _cant_run(line, why)
            return
        for one in self.saved.load(line.name).warnings:
            yield Finding(one.code, one.message, one.hint or "")


def _cant_run(line: PipelineLine, why: Sequence[Issue]) -> Finding:
    """One finding for a pipeline, whatever number of its steps the same thing stops."""
    first, *others = dict.fromkeys(one.message for one in why)
    more = f" (and {len(others)} more)" if others else ""
    fix = without_child_run(why[0].hint or "")
    if "toft " not in fix:  # such as the tables that a lake has: then the pipeline is to change
        fix = f"{fix} See the pipeline: toft pipeline show {line.name}".lstrip()
    return Finding("PIPELINE_CANT_RUN", f"the pipeline `{line.name}` can't run: {first}{more}", fix)
