"""The changes open to anyone at the level: tags, a description, status and stage, the inbox,
and links. An artifact's free text (its description and tags) is kept in run history as its
length only: it is the owner's text. Each runs in one transaction, and can be undone
(`toft.artifacts.undo`)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from toft.artifacts import fields
from toft.artifacts.base import (
    OWN_ID,
    WARNINGS,
    ArtifactsHandler,
    Report,
    change,
    move,
    writer,
)
from toft.artifacts.catalog import (
    OWNER,
    ArchivedBecause,
    ArtifactCatalog,
    ArtifactRow,
    ArtifactStatus,
    LinkRow,
    LinkType,
    Stage,
    now,
)
from toft.artifacts.known_tags import spelled
from toft.artifacts.levels import RUN, Found, Levels
from toft.artifacts.stages import Open, is_ahead, refuse_no_stage, still_open
from toft.artifacts.whereabouts import refuse_away
from toft.core.descriptions import checked_tags, description
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.params import Params
from toft.core.personal import PERSONAL, personal_part, personal_read_only
from toft.dispatch import Request

TAGS = {
    "help": "Tags: several words, or comma-separated text (a,b); nest one with / "
    "(oracle/performance). Kept in any case, each once.",
    "complete": "tag",
    "positional": True,
    "unrecorded": True,
}


@dataclass(frozen=True, kw_only=True)
class IdParams(Params):
    id: str = field(metadata=OWN_ID)


@dataclass(frozen=True, kw_only=True)
class TagParams(Params):
    id: str = field(metadata=OWN_ID)
    tags: list[str] = field(metadata=TAGS)


@dataclass(frozen=True, kw_only=True)
class FewerTagsParams(TagParams):
    tags: list[str] = field(
        metadata=TAGS
        | {"help": "The tags to take off, in any case: several words, or comma-separated (a,b)."}
    )


@dataclass(frozen=True, kw_only=True)
class MoreTagsParams(TagParams):
    as_known: bool = field(
        default=False,
        metadata={
            "help": "Save a tag that the level has in another case as it is spelled there, as the "
            "console and artifacts tag_many do (Oracle as oracle)."
        },
    )


@dataclass(frozen=True, kw_only=True)
class DescribeParams(Params):
    id: str = field(metadata=OWN_ID)
    text: str = field(
        metadata={"help": "The description ('' clears it).", "positional": True, "unrecorded": True}
    )
    was: str | None = field(
        default=None,
        metadata={
            "help": 'The description you replace, as you read it ("" for none): when there is '
            "another by now, nothing changes (DESCRIPTION_CHANGED).",
            "unrecorded": True,
        },
    )


@dataclass(frozen=True, kw_only=True)
class StatusParams(Params):
    id: str = field(metadata=OWN_ID)
    status: ArtifactStatus = field(
        metadata={
            "help": "active, archived or superseded (with --superseded-by). Anything but "
            "superseded drops the supersedes link to it; archived moves a stage to archived, "
            "and leaving it returns the stage it had.",
            "positional": True,
        }
    )
    superseded_by: str | None = field(
        default=None,
        metadata={"help": "The artifact replacing it (for superseded).", "complete": "artifact"},
    )
    because: ArchivedBecause = field(
        default="chosen",
        metadata={
            "help": "Why it is archived: chosen, or gone (its module's thing went: doctor makes "
            "it active again when that is back).",
            "internal": True,
        },
    )


@dataclass(frozen=True, kw_only=True)
class StageParams(Params):
    id: str = field(metadata=OWN_ID)
    stage: Stage = field(
        metadata={
            "help": "captured, researching, designed, building, validated, reusable, in_use or "
            "archived, in any order; archived archives it, and another stage makes an "
            "archived one active.",
            "positional": True,
        }
    )


@dataclass(frozen=True, kw_only=True)
class StageLookedUp(StageParams):
    unfinished: tuple[Open, ...] = ()  # what it is moved ahead with


@dataclass(frozen=True, kw_only=True)
class LinkParams(Params):
    source: str = field(metadata=OWN_ID)
    type: LinkType = field(metadata={"help": "How source relates to target.", "positional": True})
    target: str = field(
        metadata={
            "help": "An artifact (id, first part or name), run:RUN_ID, or, from a tenant, "
            "personal:NAME.",
            "positional": True,
            "complete": "artifact",
        }
    )
    source_type: str | None = field(
        default=None,
        metadata={
            "help": "The type of the source, when two types have an artifact of its name.",
            "complete": "artifact_type",
        },
    )
    revision: str = field(
        default="", metadata={"help": "Which revision of the target is meant.", "internal": True}
    )


@dataclass(frozen=True, kw_only=True)
class UnlinkParams(Params):
    link_id: str = field(
        metadata={
            "help": "The link's id or its first characters (toft artifacts related ID).",
            "positional": True,
        }
    )


def self_link(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "SELF_LINK", message, hint)


class Change(ArtifactsHandler):
    undoable = True


class Tag(Change):
    """Add tags to an artifact."""

    name = "artifacts.tag"
    params_cls = MoreTagsParams

    def looked_up(self, levels: Levels, r: Request) -> MoreTagsParams:
        p: MoreTagsParams = r.params
        given = checked_tags(p.tags)
        return replace(p, tags=spelled(self.catalog(levels), given) if p.as_known else given)

    def run(self, levels: Levels, p: MoreTagsParams, r: Request) -> Report:
        row = self.changeable(levels, p.id).row
        tags = list(row.tags)
        have = fields.name_keys(tags) if p.as_known else {t.casefold() for t in tags}
        key = fields.name_key if p.as_known else str.casefold
        tags += [t for t in p.tags if key(t) not in have]
        change(self.catalog(levels), row, tags=tags)
        return {"id": row.id, "tags": tags}


class Untag(Change):
    """Remove tags from an artifact (any case)."""

    name = "artifacts.untag"
    params_cls = FewerTagsParams

    def run(self, levels: Levels, p: TagParams, r: Request) -> Report:
        row = self.changeable(levels, p.id).row
        drop = {t.casefold() for t in checked_tags(p.tags)}
        tags = [t for t in row.tags if t.casefold() not in drop]
        if len(tags) == len(row.tags):
            note = "it has none of these tags; nothing changed"
            return {"id": row.id, "tags": tags, "note": note}
        change(self.catalog(levels), row, tags=tags)
        return {"id": row.id, "tags": tags}


class Describe(Change):
    """Set an artifact's description ('' clears it)."""

    name = "artifacts.describe"
    params_cls = DescribeParams

    def run(self, levels: Levels, p: DescribeParams, r: Request) -> Report:
        row = self.changeable(levels, p.id).row
        text = description(p.text)
        if p.was is not None and p.was != (row.description or ""):
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "DESCRIPTION_CHANGED",
                "it has another description by now than the one you read: nothing was changed",
                f"Read it again (toft artifacts get {row.id}), then change what is there now.",
            )
        change(self.catalog(levels), row, description=text)
        return {"id": row.id, "description": text}


class SetStatus(Change):
    """Archive, supersede or reactivate an artifact; its stage moves with it."""

    name = "artifacts.set_status"
    params_cls = StatusParams

    def looked_up(self, levels: Levels, r: Request) -> StatusParams:
        """ARTIFACT_TRASHED or ARTIFACT_GONE for one whose thing is not there, unless it stays
        archived."""
        p: StatusParams = r.params
        if p.status != "archived":
            refuse_away(self.context, self.changeable(levels, p.id), r.caller)
        return p

    def run(self, levels: Levels, p: StatusParams, r: Request) -> Report:
        row = self.changeable(levels, p.id).row
        by = None
        if p.status == "superseded":
            if not p.superseded_by:
                raise fields.invalid(
                    "superseded needs the artifact that replaces it",
                    f"Pass --superseded-by: toft artifacts set_status {row.id} superseded "
                    "--superseded-by NEW",
                )
            by = self.changeable(levels, p.superseded_by).row.id
            if by == row.id:
                raise self_link(
                    "an artifact can't supersede itself",
                    "Pass the newer artifact with --superseded-by.",
                )
        elif p.superseded_by:
            raise fields.invalid(
                f"--superseded-by goes with superseded, not {p.status}",
                "Leave out --superseded-by.",
            )
        cat = self.catalog(levels)
        move(cat, row, writer(r), status=p.status, by=by, because=p.because)
        moved = cat.artifact(row.id)
        assert moved is not None  # it was just changed
        return {"id": row.id, "status": moved.status, "stage": moved.stage, "superseded_by": by}


class SetStage(Change):
    """Move an idea, a design or a project to a stage, in any order; its status moves with it.

    It is never refused for what is still open: a design moved ahead warns of its open questions
    and of what its review checklist still has."""

    name = "artifacts.set_stage"
    params_cls = StageParams
    history_keys = ("id", "stage", "changed")
    tables = {"unfinished": {"code": str, "name": str}}

    def looked_up(self, levels: Levels, r: Request) -> StageLookedUp:
        """With what is still open of one that is moved ahead; NO_STAGE for what has none, and as
        `set_status` for one whose thing is not there."""
        params: StageParams = r.params
        found = self.changeable(levels, params.id)
        refuse_no_stage(self.context.dispatcher.modules(), found.row)
        if params.stage != "archived" and found.row.status == "archived":
            refuse_away(self.context, found, r.caller)
        ahead = is_ahead(found.row, params.stage)
        open_ = still_open(self.context, found) if ahead else ()
        return StageLookedUp(id=params.id, stage=params.stage, unfinished=open_)

    def run(self, levels: Levels, p: StageLookedUp, r: Request) -> Report:
        row = self.changeable(levels, p.id).row
        cat = self.catalog(levels)
        move(cat, row, writer(r), stage=p.stage)
        moved = cat.artifact(row.id)
        assert moved is not None  # it was just changed
        return {
            "id": row.id,
            "stage": moved.stage,
            "status": moved.status,
            "changed": moved.stage != row.stage,
            # what the warnings name: whoever passes them on keeps it out of its run history too
            "unfinished": [
                {"code": one.warning.code, "name": name}
                for one in p.unfinished
                for name in one.names
            ],
            WARNINGS: tuple(one.warning for one in p.unfinished),
        }


class Sort(Change):
    """Take an artifact out of the inbox: it is sorted."""

    name = "artifacts.sort"
    params_cls = IdParams

    def run(self, levels: Levels, p: IdParams, r: Request) -> Report:
        row = self.changeable(levels, p.id).row
        if not row.unsorted:
            return {"id": row.id, "unsorted": False, "note": "already sorted; nothing changed"}
        change(self.catalog(levels), row, unsorted=False)
        return {"id": row.id, "unsorted": False}


class Link(Change):
    """Link an artifact to another one, to a run (run:RUN_ID) or to a personal artifact.

    A personal artifact is named personal:NAME, from a tenant."""

    name = "artifacts.link"
    params_cls = LinkParams
    history_keys = ("id", "link_id")

    def looked_up(self, levels: Levels, r: Request) -> LinkParams:
        """A run's whole id, from run history; RUN_NOT_FOUND. One that goes before the link is
        written leaves it broken, as one that goes later does. Of one to be superseded, whether
        its thing is there: as `set_status`."""
        params: LinkParams = r.params
        runs, supersedes = params.target.startswith(RUN), params.type == "supersedes"
        if runs == supersedes:
            return params
        # the source is refused before the target is
        self.changeable(levels, params.source, params.source_type)
        if supersedes:
            self.target(levels, params)  # it refuses personal's
            refuse_away(self.context, levels.resolve(params.target), r.caller)
            return params
        run = self.context.dispatch("runs.show", run_id=params.target[len(RUN) :])
        return replace(params, target=RUN + str(run.report["run_id"]))

    def run(self, levels: Levels, p: LinkParams, r: Request) -> Report:
        source = self.changeable(levels, p.source, p.source_type)
        target = self.target(levels, p)
        if target == source.ref:
            raise self_link(
                "an artifact can't link to itself", "Pick another target: toft artifacts find"
            )
        report: Report = {"id": source.ref, "type": p.type, "target": target}
        cat = self.catalog(levels)
        same = cat.link_between(source.row.id, p.type, target)
        if same is not None and (same.written_by == OWNER or r.caller is not None):
            return {**report, "link_id": same.id, "note": "already linked; nothing changed"}
        if same is not None:  # its module would drop it one day; the owner's own, nobody does
            cat.drop_link(same.id)
            cat.add_link(replace(same, written_by=OWNER))
            note = f"already linked by {same.written_by}; it is yours now, and stays"
            return {**report, "link_id": same.id, "note": note}
        if p.type == "supersedes":  # the link and the target's status go together
            old = levels.resolve(target).row
            link = move(cat, old, writer(r), status="superseded", by=source.row.id)
        else:
            link = new_id()
            row = LinkRow(link, source.row.id, p.type, target, now(), writer(r), p.revision)
            cat.add_link(row)
        return {**report, "link_id": link}

    def target(self, levels: Levels, p: LinkParams) -> str:
        """The target as the link keeps it: an artifact's id, run:<id> or personal:<id>."""
        if p.target.startswith(RUN):
            if p.type == "supersedes":
                raise fields.invalid(
                    "a run can't be superseded", "Link supersedes to an artifact instead."
                )
            return p.target  # its whole id: `looked_up`
        found = levels.resolve(p.target)
        if p.type == "supersedes":
            found.refuse_change(f"{self.name} supersedes")  # it would change personal's status
        return found.ref


class Unlink(Change):
    """Remove one link, by its id (toft artifacts related ID).

    Removing a supersedes link makes the artifact it superseded active again."""

    name = "artifacts.unlink"
    params_cls = UnlinkParams
    history_keys = ("id", "link_id")

    def looked_up(self, levels: Levels, r: Request) -> UnlinkParams:
        """As `set_status`, for one that would be active again and whose thing is not there."""
        p: UnlinkParams = r.params
        row = self.superseded(self.catalog(levels), self.link(levels, p))
        if row is not None:
            refuse_away(self.context, Found(row), r.caller)
        return p

    def run(self, levels: Levels, p: UnlinkParams, r: Request) -> Report:
        cat, link = self.catalog(levels), self.link(levels, p)
        cat.drop_link(link.id)
        row = self.superseded(cat, link)
        if row is not None:
            move(cat, row, writer(r), status="active")
        return {"id": link.source_id, "link_id": link.id}

    def link(self, levels: Levels, p: UnlinkParams) -> LinkRow:
        given = p.link_id.strip()
        part = personal_part(given)
        if part is not None and levels.from_tenant:  # one of personal's links
            raise personal_read_only(PERSONAL, self.name)
        return self.find(self.catalog(levels), given if part is None else part)

    @staticmethod
    def superseded(cat: ArtifactCatalog, link: LinkRow) -> ArtifactRow | None:
        """The artifact that is superseded by this link, and no longer without it."""
        row = cat.artifact(link.target) if link.type == "supersedes" else None
        return row if row is not None and row.superseded_by == link.source_id else None

    @staticmethod
    def find(cat: ArtifactCatalog, ref: str) -> LinkRow:
        key = ref.strip().upper()
        rows = cat.links_starting(key) if key else []
        if len(rows) == 1:
            return rows[0]
        if rows:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "LINK_ID_AMBIGUOUS",
                f"several links start with {fields.shown(ref)}",
                f"Type more of the id; it matches {', '.join(x.id for x in rows[:5])}.",
            )
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "LINK_NOT_FOUND",
            f"no link {fields.shown(ref)} here",
            "See an artifact's links and their ids: toft artifacts related ID",
        )


HANDLERS = (Tag, Untag, Describe, SetStatus, SetStage, Sort, Link, Unlink)
