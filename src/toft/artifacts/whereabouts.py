"""Where the thing is that an artifact stands for: there, in its module's trash, or gone. The module
says it (`ModuleSpec.whereabouts`), as only it knows its trash, and for many things in one call, as
the console's menu asks for all it shows each time it is drawn; one that says nothing of a type
still told why it archived an artifact (`archived_because`). While the thing is not there only its
module makes the artifact active, as it brings the thing back: whoever else asks hears how."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from toft.artifacts.base import ID, WARNINGS, Report
from toft.artifacts.catalog import ArtifactRow
from toft.artifacts.levels import Found, Levels
from toft.artifacts.reads import Read
from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.personal import PERSONAL
from toft.dispatch import HandlerContext, Request, Where, Whereabouts


class Asked:
    """Where each of some things is: their modules are asked as it is made, each once for all of its
    own, however many they are. `things` have an artifact; `named` have none, each by its type and
    its name (`WhereaboutsParams.names`)."""

    def __init__(
        self,
        context: HandlerContext,
        things: Iterable[Found] = (),
        named: Iterable[tuple[str, str]] = (),
    ) -> None:
        self._reads = {
            t: read for m in context.dispatcher.modules() for t, read in m.whereabouts.items()
        }
        asks: dict[tuple[str, bool], tuple[list[str], list[str]]] = {}
        for found in things:
            if read := self._reads.get(found.row.type):
                asks.setdefault((read, found.personal), ([], []))[0].append(found.row.id)
        for type_, name in named:
            if read := self._reads.get(type_):
                asks.setdefault((read, False), ([], []))[1].append(name)
        self._said: dict[tuple[str, bool], Mapping[str, Any] | HandlerError] = {}
        for (read, personal), (ids, names) in asks.items():
            try:
                said = context.dispatch(read, ids=ids, names=names, personal=personal).report
            except HandlerError as exc:  # the others' are known all the same
                self._said[read, personal] = exc
            else:
                self._said[read, personal] = said

    def of(self, found: Found) -> Whereabouts:
        """Where its thing is: by its row when its module says nothing of its type. What the module
        refused the call with, when it could not say."""
        read = self._reads.get(found.row.type)
        if read is None:
            return by_its_row(found.row)
        at = self._at(read, found.personal, "ids", found.row.id)
        if at.restore is None or not found.personal:
            return at
        return replace(at, restore=at.restore.replace("toft ", f"toft --tenant {PERSONAL} ", 1))

    def told(self, found: Found) -> tuple[Whereabouts, HandlerError | None]:
        """Where its thing is, by its row when its module could not say; and then why not."""
        try:
            return self.of(found), None
        except HandlerError as exc:
            return by_its_row(found.row), exc

    def named(self, type_: str, name: str) -> Whereabouts | None:
        """Where what has no artifact is; None when its module says nothing of its type."""
        read = self._reads.get(type_)
        return None if read is None else self._at(read, False, "names", name)

    def _at(self, read: str, personal: bool, of: str, one: str) -> Whereabouts:
        said = self._said[read, personal]
        if isinstance(said, HandlerError):
            raise said
        at = said[of][one]
        return Whereabouts(Where(at["state"]), at["until"], at["restore"])


def whereabouts(context: HandlerContext, found: Found) -> Whereabouts:
    """Where the thing of one artifact is."""
    return Asked(context, [found]).of(found)


def by_its_row(row: ArtifactRow) -> Whereabouts:
    return Whereabouts(Where.AWAY if row.archived_because == "gone" else Where.THERE)


def refuse_away(context: HandlerContext, found: Found, caller: str | None) -> None:
    """ARTIFACT_TRASHED or ARTIFACT_GONE when anyone but its module (`caller`) would make an
    artifact active, or superseded in place of archived, whose thing is not there. Ask before the
    catalog is locked: a module asks artifacts in its turn."""
    if caller != found.row.module and found.row.status != "active":
        refuse_not_there(found, whereabouts(context, found))


def refuse_not_there(found: Found, at: Whereabouts) -> None:
    """ARTIFACT_TRASHED or ARTIFACT_GONE for a thing that is not there, with what brings it back."""
    one = found.row.type.replace("_", " ")
    if at.state is Where.THERE:
        return
    code, stays = "ARTIFACT_GONE", "It stays archived, for what links to it and for its runs."
    hint = f"Nothing brings it back. {stays}"
    if at.state is Where.TRASH:
        code, what = "ARTIFACT_TRASHED", f"that {one} is in the trash"
        if at.restore is not None:
            hint = f"Bring it back first: {at.restore}"
        else:
            hint = f"No command brings it back any more. {stays}"
    elif at.state is Where.GONE:
        what = f"that {one} is gone for good"
    else:
        what = f"that {one} is not there, so the {found.row.module} module archived it"
        hint = f"Once it is back, the {found.row.module} module makes it active again."
    raise HandlerError(ErrorCategory.CONFLICT, code, what, hint)


@dataclass(frozen=True, kw_only=True)
class WhereParams(Params):
    id: str = field(metadata=ID)


class WhereIs(Read):
    """Where the thing is that an artifact stands for: `there`, in the `trash`, `gone` for good, or
    `away`, when its module says no more. Of one in the trash also until when it is kept, and what
    restores it."""

    name = "artifacts.whereabouts"
    params_cls = WhereParams
    hidden = True

    def run(self, levels: Levels, p: WhereParams, r: Request) -> Report:
        found = levels.resolve(p.id)
        at, exc = Asked(self.context, [found]).told(found)
        warnings: tuple[Issue, ...] = ()
        if exc is not None:  # a page shows the rest of it all the same
            why = f"whether it is in the trash can't be told: {exc.message}"
            warnings = (Issue(exc.code, why, exc.hint, exc.category),)
        return {"id": found.ref, **at.report(), WARNINGS: warnings}


HANDLERS = (WhereIs,)
