"""Where a pipeline runs, told before it runs: in main, or as one job in a runtime.

**Main or job** (`needs_runtime`). It is a job when a step of it needs a runtime (a `file` or `api`
step, or a `source` with a profile), or when its document names one. A dry run goes where a run
goes.

**Which runtime** (`plan_runtime`). The one the document names, which must be there with every
feature; else the pipeline's own, which the runtimes module makes and fills for it alone. Whose one
that is, its id says and not its name, so a rename keeps it. A pipeline that was never saved has no
id: a dry run of it has one of its name, which the pipeline takes over once it is saved. What the
latest revision does not need goes from it as that one runs, when no other run uses the runtime
then; a dry run and an earlier revision take nothing away.

Light: no driver."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from toft.core.names import slug
from toft.dispatch import HandlerContext, Planner
from toft_pipeline.document import PipelineDocument
from toft_pipeline.ops import OPS

if TYPE_CHECKING:
    from toft_pipeline.plan import Asked

ARTIFACT_TYPE = "pipeline"
RUN = "pipeline.run"


def needs_runtime(document: PipelineDocument) -> bool:
    """Whether a run of the document is one job in a runtime. An op this toft does not have says
    nothing of it."""
    steps = ((OPS.get(step.op), step.args) for step in document.steps)
    return document.runtime is not None or any(
        op is not None and op.needs_runtime(args) for op, args in steps
    )


def runs_in(document: PipelineDocument) -> str:
    """`main` or `runtime`, as an operation says where it runs."""
    return "runtime" if needs_runtime(document) else "main"


def runtime_name(pipeline: str) -> str:
    """What the own runtime of a pipeline is called, unless another runtime is: `pipeline-NAME`. A
    runtime's name has at most 100 characters and no dot at its end, so of a pipeline's that has
    more than 91, or ends in one, it has what is before that."""
    return slug(f"pipeline-{pipeline}")


def made_for(pipeline: str) -> str:
    """Whose a pipeline's own runtime is, as the runtimes module keeps it: `pipeline` is its id."""
    return f"{ARTIFACT_TYPE}:{pipeline}"


def of_draft(name: str) -> str:
    """Whose it is while the pipeline was never saved: by the whole of its name, which the
    runtime's own may lack the end of."""
    return f"draft:{name}"


def plan_runtime(run: Asked, planner: Planner) -> None:
    """Say which runtime the job runs in."""
    named, name = run.document.runtime, run.document.name
    if named is not None:
        planner.use_runtime(named)
        return
    pipeline = run.id or _saved_as(name, planner)
    if pipeline is None:
        planner.use_runtime(runtime_name(name), made_for=of_draft(name))
        return
    own, tried = made_for(pipeline), of_draft(name)
    exact = run.is_latest and not run.dry_run
    planner.use_runtime(runtime_name(name), made_for=own, takes_over=tried, exact=exact)


def _saved_as(name: str, planner: Planner) -> str | None:
    """The id of the pipeline of this level that has the name, for a document that says no id: a
    dry run of one with changes that were not saved."""
    found = planner.ask("artifacts.find", type=ARTIFACT_TYPE, name=name, exact=True, limit=1)
    return next((str(line["id"]) for line in found["artifacts"]), None)


def refuse_conflict(document: PipelineDocument, context: HandlerContext) -> None:
    """ENV_CONFLICT when the checkout declares that what the document needs can't be installed in
    one runtime (`runtimes.conflicts`)."""
    if needs_runtime(document):
        params: dict[str, Any] = {"document": document.to_dict(), "dry_run": True}
        context.dispatch("runtimes.conflicts", operation=RUN, params=params)
