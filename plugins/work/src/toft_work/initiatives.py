"""An initiative as a call names it: by its id, by its name in any case, or with `personal:` before
either, from a tenant, for one of personal's (to read only).

A name names one initiative: no two active ones share it (INITIATIVE_EXISTS), and one that was put
away gives its name free. What an initiative has of its artifact is `toft_work.titled`'s; what
belongs to it is `toft_work.belonging`'s."""

from __future__ import annotations

from dataclasses import dataclass

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import PREFIX, own_part
from toft.core.titled import Words
from toft_work.catalog import InitiativeRow
from toft_work.initiative_params import INITIATIVE
from toft_work.titled import REPAIR, UPGRADE, Held, Titled

EXAMPLE = 'toft work initiative-create "Migrate billing" --goal "Every invoice comes from it"'
LIST = "toft work initiatives"


@dataclass(frozen=True)
class Initiative(Held[InitiativeRow]):
    """An initiative, by what its artifact says of it and its row."""

    words = Words(
        code="INITIATIVE",
        a="an initiative",
        many="initiatives",
        called="name",
        show="toft work initiative-show",
        every=LIST,
        others=" (--archived for those put away too).",
        find=f"{LIST} --name PART",
        example=EXAMPLE,
        repair=REPAIR,
        upgrade=UPGRADE,
    )


class Initiatives(Titled[Initiative]):
    """The initiatives a call reaches: its level's own and, from a tenant, personal's."""

    TYPE = INITIATIVE
    HELD = Initiative
    ROW = InitiativeRow
    NAMES = ("work.initiative_names", "initiatives")

    def refused(self, error: HandlerError) -> HandlerError:
        if error.code != "ARTIFACT_EXISTS":
            return super().refused(error)
        exists = self.words.error(
            ErrorCategory.CONFLICT,
            "EXISTS",
            "another initiative has that name already",
            f"Pick another name, or see the ones there are: {LIST}",
        )
        exists.param = self.words.called
        return exists

    def named(self, given: str) -> Initiative:
        return super().named(given.strip())

    def titled(self, title: str, *, personal: bool) -> str:
        """The id of the active initiative with this name, of which there is one at most, or of
        the only one that was put away."""
        with_name = self.find(personal, name=title, exact=True, status="all") if title else []
        ids = [own_part(one["id"]) for one in with_name if one["status"] == "active"]
        ids = ids or [own_part(one["id"]) for one in with_name]
        if not ids:
            raise self.not_found(title, personal=personal)
        if len(ids) > 1:
            raise self.words.ambiguous(
                f"{len(ids)} initiatives that were put away have that name",
                [(PREFIX if personal else "") + id_ for id_ in ids],
            )
        return ids[0]


def gone() -> HandlerError:
    """An initiative that was there when the call began: making it was undone meanwhile."""
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "INITIATIVE_NOT_FOUND",
        "the initiative is gone: making it was just undone",
        f"List what there is: {LIST}",
    )
