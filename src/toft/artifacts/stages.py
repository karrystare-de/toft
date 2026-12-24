"""What has a stage, and what is still open of one before it is moved ahead. Both are for the
module of the artifact to say (`ModuleSpec.stages`): an idea, a design and a project have one, and
of a design its open questions and its review checklist are asked for."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import NamedTuple

from toft.artifacts.base import ID, ArtifactsHandler, Report
from toft.artifacts.catalog import STAGES, ArtifactRow
from toft.artifacts.levels import Found, Levels
from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import HandlerContext, ModuleSpec, Request, Staged


class Open(NamedTuple):
    """Something still open of an artifact: the warning that says so, and the owner's words in
    it."""

    warning: Issue
    names: tuple[str, ...] = ()


def staged(modules: Iterable[ModuleSpec], row: ArtifactRow) -> Staged | None:
    """What its module says of its stages; None when it has none. One whose module is not here
    has a stage when it was given one."""
    spec = next((m for m in modules if m.name == row.module), None)
    if spec is None:
        return None if row.stage is None else Staged()
    said = spec.stages.get(row.type)
    return None if said is None or (said.kinds and row.kind not in said.kinds) else said


def refuse_no_stage(modules: Iterable[ModuleSpec], row: ArtifactRow) -> None:
    modules = list(modules)
    if staged(modules, row) is not None:
        return
    of = row.type if row.kind is None else f"{row.type} of kind {row.kind}"
    have = [
        f"{type_} ({', '.join(said.kinds)})" if said.kinds else type_
        for m in modules
        for type_, said in m.stages.items()
    ]
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "NO_STAGE",
        f"a {of} has no stage",
        (f"These have one: {', '.join(sorted(have))}. " if have else "")
        + f"To put it away: toft artifacts set-status {row.id} archived",
    )


def is_ahead(row: ArtifactRow, stage: str) -> bool:
    """Whether `stage` is a later one than the artifact's, or than it had before it was archived.
    One that was given none stands at the first. To archive it is no step ahead."""
    was = row.prior_stage if row.stage == "archived" else row.stage
    return stage != "archived" and STAGES.index(stage) > STAGES.index(was or STAGES[0])


def still_open(context: HandlerContext, found: Found) -> tuple[Open, ...]:
    """What is still open of an artifact, for the warnings of a move ahead. The owner's words in
    them are kept out of run history. That its module can't say is one too."""
    said = staged(context.dispatcher.modules(), found.row)
    if said is None or said.unfinished is None:
        return ()
    result = context.dispatch(said.unfinished, id=found.ref, check=False)
    if not result.ok:
        error = result.errors[0]
        why = f"what is still open of it can't be told: {error.message}"
        return (Open(Issue(error.code, why, error.hint, error.category)),)
    found_open = []
    for line in result.report["unfinished"]:
        for name in line["names"]:
            context.mark_secret(name)
        warning = Issue(line["code"], line["message"], line["hint"], ErrorCategory.CONFLICT)
        found_open.append(Open(warning, tuple(line["names"])))
    return tuple(found_open)


@dataclass(frozen=True, kw_only=True)
class UnfinishedParams(Params):
    id: str = field(metadata=ID)


class Unfinished(ArtifactsHandler):
    """What is still open of an artifact: what a move to a later stage warns of."""

    name = "artifacts.unfinished"
    params_cls = UnfinishedParams
    safety_tier = "S0"
    hidden = True
    reads_only = True
    touches = False
    tables = {"unfinished": {"code": str, "message": str, "hint": str}}

    def run(self, levels: Levels, p: UnfinishedParams, r: Request) -> Report:
        found = levels.resolve(p.id)
        return {
            "id": found.ref,
            "unfinished": [
                {"code": one.code, "message": one.message, "hint": one.hint}
                for one, _ in still_open(self.context, found)
            ],
        }


HANDLERS = (Unfinished,)
