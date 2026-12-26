"""Where the thing is that an artifact stands for: there, in its module's trash, or gone. The module
says it (`ModuleSpec.whereabouts`), as only it knows its trash; one that says nothing of a type
still told why it archived an artifact (`archived_because`). While the thing is not there only its
module makes the artifact active, as it brings the thing back: whoever else asks hears how."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.artifacts.base import ID, WARNINGS, ArtifactsHandler, Report
from toft.artifacts.catalog import ArtifactRow
from toft.artifacts.levels import Found, Levels
from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import HandlerContext, Request, Where, Whereabouts


def whereabouts(context: HandlerContext, found: Found) -> Whereabouts:
    """Where the thing of an artifact is. One of personal's, read from a tenant, is what its own row
    says: its trash is no tenant's to read."""
    row = found.row
    spec = next((m for m in context.dispatcher.modules() if m.name == row.module), None)
    read = None if spec is None or found.personal else spec.whereabouts.get(row.type)
    if read is None:
        return by_its_row(row)
    said = context.dispatch(read, id=row.id).report
    return Whereabouts(Where(said["state"]), said["until"], said["restore"])


def by_its_row(row: ArtifactRow) -> Whereabouts:
    return Whereabouts(Where.AWAY if row.archived_because == "gone" else Where.THERE)


def refuse_away(context: HandlerContext, found: Found, caller: str | None) -> None:
    """ARTIFACT_TRASHED or ARTIFACT_GONE when anyone but its module (`caller`) would make an
    artifact active, or superseded in place of archived, whose thing is not there. Ask before the
    catalog is locked: a module asks artifacts in its turn."""
    if caller == found.row.module or found.row.status == "active":
        return
    at, one = whereabouts(context, found), found.row.type.replace("_", " ")
    if at.state is Where.THERE:
        return
    code, hint = "ARTIFACT_GONE", "It stays archived, for what links to it and for its runs."
    if at.state is Where.TRASH:
        code, what = "ARTIFACT_TRASHED", f"that {one} is in the trash"
        if at.restore is not None:
            hint = f"Bring it back first: {at.restore}"
        else:
            hint = f"No command brings it back any more. {hint}"
    elif at.state is Where.GONE:
        what = f"that {one} is gone for good"
    else:
        what = f"that {one} is not there, so the {found.row.module} module archived it"
        hint = f"Once it is back, the {found.row.module} module makes it active again."
    raise HandlerError(ErrorCategory.CONFLICT, code, what, hint)


@dataclass(frozen=True, kw_only=True)
class WhereParams(Params):
    id: str = field(metadata=ID)


class WhereIs(ArtifactsHandler):
    """Where the thing is that an artifact stands for: `there`, in the `trash`, `gone` for good, or
    `away`, when its module says no more. Of one in the trash also until when it is kept, and what
    restores it."""

    name = "artifacts.whereabouts"
    params_cls = WhereParams
    safety_tier = "S0"
    hidden = True
    reads_only = True
    touches = False

    def run(self, levels: Levels, p: WhereParams, r: Request) -> Report:
        found = levels.resolve(p.id)
        warnings: tuple[Issue, ...] = ()
        try:
            at = whereabouts(self.context, found)
        except HandlerError as exc:  # a page shows the rest of it all the same
            at = by_its_row(found.row)
            why = f"whether it is in the trash can't be told: {exc.message}"
            warnings = (Issue(exc.code, why, exc.hint, exc.category),)
        return {"id": found.ref, **at.report(), WARNINGS: warnings}


HANDLERS = (WhereIs,)
