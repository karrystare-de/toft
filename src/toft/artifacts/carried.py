"""What a parcel has of an artifact beside what its module keeps of it, and its way back in:
`artifacts.carried` and `artifacts.take_in`. They are hidden: a module's own operations ask them, as
it writes its things into a parcel and takes them in (`toft.dispatch.carried`).

An artifact that is taken in keeps its id and its times, so the two of one thing are known as one on
every computer that has it. It is made as any other is, under the same rules for its name, its tags
and its description, by the module whose type it is."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from toft.artifacts.base import Report, settled
from toft.artifacts.catalog import ArtifactRow, Stage
from toft.artifacts.levels import Levels
from toft.artifacts.owners import IdsParams, Register, RegisterParams
from toft.artifacts.reads import Read
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id
from toft.dispatch import ModuleSpec, Request

# what a parcel has of it, beside its type. Where it was made is no part of it: that is an id of its
# own computer's
CARRIED = (
    "name", "kind", "description", "tags", "classification", "archived", "stage", "prior_stage",
    "unsorted", "created_at", "updated_at",
)  # fmt: skip


class CarriedRead(Read):
    """Say what a parcel has of each artifact: its name, what was said of it and when (modules
    only). One that is not there is not in the answer.

    One that another took the place of is `archived`, as its parcel may not have the other: the
    `supersedes` link between two that both come says the rest."""

    name = "artifacts.carried"
    params_cls = IdsParams
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: IdsParams, r: Request) -> Report:
        found = {}
        for ref in dict.fromkeys(p.ids):
            one = levels.find(ref)
            if one is not None:
                found[ref] = of_row(one.row)
        return {"artifacts": found}


def of_row(row: ArtifactRow) -> dict[str, Any]:
    if row.status == "superseded":
        row = replace(row, **settled(row, status="archived"))
    values = {name: getattr(row, name) for name in CARRIED if name != "archived"}
    archived = row.status == "archived"
    return {"type": row.type, **values, "tags": list(row.tags), "archived": archived}


@dataclass(frozen=True, kw_only=True)
class TakeInParams(RegisterParams):
    """Those of `artifacts.register`, and what the thing had where it comes from."""

    archived: bool = field(default=False, metadata={"help": "It was put away there."})
    prior_stage: Stage | None = field(
        default=None, metadata={"help": "The stage it had before it was archived."}
    )
    created_at: str = field(metadata={"help": "When it was made there, in UTC."})
    updated_at: str = field(metadata={"help": "When it was changed last there, in UTC."})


class TakeIn(Register):
    """Register an artifact that came in a parcel under the id it has (modules only)."""

    name = "artifacts.take_in"
    params_cls = TakeInParams
    may_give_ids = None

    def row(self, p: TakeInParams, module: str, spec: ModuleSpec) -> ArtifactRow:  # type: ignore[override]
        if p.id is None or not is_id(p.id):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "`id` is no id that toft gives",
                "Take in a thing under the id that it has; artifacts.register makes a new one.",
            )
        made = super().row(p, module, spec)
        put_away = p.archived or made.status == "archived"
        return replace(
            made,
            status="archived" if put_away else "active",
            archived_because="chosen" if put_away else None,
            prior_stage=p.prior_stage if put_away else None,
            created_at=p.created_at,
            updated_at=p.updated_at,
        )

    def already(self, there: ArtifactRow) -> Report:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "ARTIFACT_HERE",
            "an artifact with that id is here already",
            f"See it: toft artifacts get {there.id}",
        )


HANDLERS = (CarriedRead, TakeIn)
