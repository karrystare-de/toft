"""An initiative as a call names it: by its id, by its name in any case, or with `personal:` before
either, from a tenant, for one of personal's (to read only).

A name names one initiative: no two active ones share it (INITIATIVE_EXISTS), and one that was put
away gives its name free. What an initiative has of its artifact is `toft_work.titled`'s; what
belongs to it is `toft_work.belonging`'s."""

from __future__ import annotations

from dataclasses import dataclass

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id
from toft.core.personal import PREFIX, own_part, personal_part
from toft.core.titles import checked_title, closest, of_title
from toft_work.catalog import InitiativeRow
from toft_work.initiative_params import INITIATIVE
from toft_work.titled import Held, Titled, Words

EXAMPLE = 'toft work initiative-create "Migrate billing" --goal "Every invoice comes from it"'
LIST = "toft work initiatives"


@dataclass(frozen=True)
class Initiative(Held[InitiativeRow]):
    """An initiative, by what its artifact says of it and its row."""

    words = Words(
        "INITIATIVE",
        "an initiative",
        "name",
        "toft work initiative-show",
        LIST,
        f"{LIST} --name PART",
    )


class Initiatives(Titled[InitiativeRow]):
    """The initiatives a call reaches: its level's own and, from a tenant, personal's."""

    TYPE = INITIATIVE
    HELD = Initiative
    ROW = InitiativeRow

    def new_name(self, name: str, operation: str) -> str:
        """`checked_title` of what `operation` was given, kept out of run history: from a tenant,
        `personal:NAME` is PERSONAL_READ_ONLY, as it is where an initiative is named."""
        self.refuse_personal(name, operation)
        name = checked_title(name, "name", EXAMPLE)
        self.unsaid(name)
        return name

    def refused_title(self, error: HandlerError) -> HandlerError:
        if error.code != "ARTIFACT_EXISTS":
            return of_title(error)
        return HandlerError(
            ErrorCategory.CONFLICT,
            "INITIATIVE_EXISTS",
            "another initiative has that name already",
            f"Pick another name, or see the ones there are: {LIST}",
        )

    def to_change(self, initiative: str, operation: str) -> Initiative:
        """The initiative `initiative` names, whole and not put away, for `operation` to change:
        PERSONAL_READ_ONLY for one of personal's, before anything is looked up."""
        self.refuse_personal(initiative, operation)
        return self.named(initiative).to_change

    def named(self, initiative: str) -> Initiative:
        """The initiative `initiative` names."""
        initiative = initiative.strip()
        personal, key = self.is_personal(initiative), own_part(initiative)
        if is_id(key) and (found := self.by_id(key, personal=personal)) is not None:
            return self.typed(found)
        self.unsaid(initiative, key)
        with_name = self.find(personal, name=key, exact=True, status="all") if key else []
        ids = [own_part(one["id"]) for one in with_name if one["status"] == "active"]
        ids = ids or [own_part(one["id"]) for one in with_name]
        if len(ids) > 1:
            listed = ", ".join((PREFIX if personal else "") + id_ for id_ in ids)
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INITIATIVE_AMBIGUOUS",
                f"{len(ids)} initiatives that were put away have that name",
                f"Pass the id of the one you mean: {listed}",
            )
        found = self.by_id(ids[0], personal=personal) if ids else None
        if found is None:
            raise self.not_found(key, personal=personal)
        return self.typed(found)

    @staticmethod
    def typed(found: Held[InitiativeRow]) -> Initiative:
        assert isinstance(found, Initiative)  # `HELD` makes one
        return found

    def not_found(self, name: str, *, personal: bool) -> HandlerError:
        """INITIATIVE_NOT_FOUND, with the closest name there is at that level."""
        listed = self.context.dispatch("work.initiative_names", check=False).report
        names = [one["name"] for one in listed.get("initiatives", ())]
        here = [n for n in names if (personal_part(n) is not None) == personal]
        near = closest(name, here)
        if not near and not personal:  # is it one of personal's?
            near = closest(name, [n for n in names if n not in here])
        return HandlerError(
            ErrorCategory.NOT_FOUND,
            "INITIATIVE_NOT_FOUND",
            "no initiative has that name or id",
            f"{near} List them: {LIST} (--archived for those put away too).".lstrip(),
        )


def gone() -> HandlerError:
    """An initiative that was there when the call began: making it was undone meanwhile."""
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "INITIATIVE_NOT_FOUND",
        "the initiative is gone: making it was just undone",
        f"List what there is: {LIST}",
    )
