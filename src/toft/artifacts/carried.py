"""What a parcel has of an artifact beside what its module keeps of it, and its way back in:
`artifacts.carried`, `artifacts.take_in` and `artifacts.take_links`. They are hidden: a module's own
operations ask the first two, as it writes its things into a parcel and takes them in
(`toft.dispatch.carried`), and the parcel plugin the third, once all things are there.

An artifact that is taken in keeps its id and its times, so the two of one thing are known as one on
every computer that has it. It is made as any other is, under the same rules for its name, its tags
and its description, by the module whose type it is."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from toft.artifacts.base import ArtifactsHandler, Report, change, refuse_cycle, settled
from toft.artifacts.catalog import LINK_TYPES, ArtifactCatalog, ArtifactRow, LinkRow, Stage
from toft.artifacts.levels import Found, Levels
from toft.artifacts.owners import IdsParams, Register, RegisterParams
from toft.artifacts.reads import Read
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id, new_id
from toft.core.params import Params
from toft.core.personal import own_part
from toft.dispatch import ModuleSpec, Request
from toft.dispatch.carried import Fields, not_as_it_should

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
        made = super().row(replace(p, tags=p.tags or None), module, spec)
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


@dataclass(frozen=True, kw_only=True)
class TakeLinksParams(Params):
    links: list[dict[str, Any]] = field(
        metadata={
            "help": "Each with what a link has: its source, type, target, revision, created_at "
            "and written_by.",
            "unrecorded": True,
        }
    )
    came: list[str] | None = field(
        default=None,
        metadata={
            "help": "The things that came and were not here before, in the trash neither, by id. "
            "No link is made between two others, and no other one loses its place. Left out: all "
            "of them."
        },
    )


class TakeLinks(ArtifactsHandler):
    """Link what came in a parcel as it was where it comes from (modules only).

    One that its module made already, as it took the thing in, gets the time it had; one that the
    owner made here stays as it is. One is left out when neither end of it came (`came`), as the
    owner may have taken it away here, when an end of it is not here, or when toft knows no such
    link.

    Of two things that came, the one whose place the other took is superseded here too. One that was
    here before never is: no undo would put it back. That link is left out then, as one whose target
    isn't superseded says what is not so."""

    name = "artifacts.take_links"
    params_cls = TakeLinksParams
    hidden = True
    child_only = True
    touches = False
    history_keys = ("made", "left_out")

    def run(self, levels: Levels, p: TakeLinksParams, r: Request) -> Report:
        cat, made, left_out = self.catalog(levels), 0, 0
        came = None if p.came is None else {*p.came}
        with cat.transaction():
            for given in p.links:
                link = self.read(levels, given)
                if link is None or (came is not None and not came & {link.source_id, link.target}):
                    left_out += 1
                    continue
                same = cat.link_between(link.source_id, link.type, link.target)
                if same is not None and same.written_by != link.written_by:
                    continue
                if same is None and link.type == "supersedes":
                    may = came is None or link.target in came
                    if not (may and self.superseded(cat, link)):
                        left_out += 1
                        continue
                if same is not None:
                    cat.drop_link(same.id)
                    link = replace(link, id=same.id)
                cat.add_link(link)
                made += same is None
        return {"made": made, "left_out": left_out}

    def read(self, levels: Levels, given: dict[str, Any]) -> LinkRow | None:
        said = Fields(given)
        type_, revision = said.text("type", most=50), said.maybe_text("revision", most=100) or ""
        at, by = said.moment("created_at"), said.text("written_by", most=50)
        source = self.end(levels, said.text("source", most=100))
        target = self.end(levels, said.text("target", most=100))
        if source is None or target is None or source.ref == target.ref or source.personal:
            return None  # a link of personal's is personal's to keep
        if type_ not in LINK_TYPES or (type_ == "supersedes" and target.personal):
            return None  # one that a newer toft knows
        if not by.isidentifier():
            raise not_as_it_should("`written_by` is no module")
        return LinkRow(new_id(), source.ref, type_, target.ref, at, by, revision)

    @staticmethod
    def end(levels: Levels, ref: str) -> Found | None:
        """What was personal's there, and came along with what names it, is the level's own here."""
        return levels.find(own_part(ref)) or levels.find(ref)

    @staticmethod
    def superseded(cat: ArtifactCatalog, link: LinkRow) -> bool:
        """Whether its target is superseded by its source now. It came as one that was put away
        (`CarriedRead`), and that is why; one that came active never lost its place."""
        old = cat.artifact(link.target)
        if old is None or old.status != "archived":
            return False
        refuse_cycle(cat, old.id, link.source_id)
        fields = settled(old, status="superseded")
        change(cat, old, **fields, superseded_by=link.source_id, archived_because=None)
        cat.set_mark(old.id, old.mark)  # it was so before it came: nothing changed it now
        return True


HANDLERS = (CarriedRead, TakeIn, TakeLinks)
