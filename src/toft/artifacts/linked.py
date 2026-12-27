"""The links of many artifacts at once, for a module that gathers things by them (the work
plugin's initiatives): `artifacts.linked` reads them, `artifacts.relink` changes them, and
`artifacts.copies` tells which of a tenant's things came from personal. They are hidden: a person
has `artifacts.related`, `link` and `unlink`.

What `relink` writes is the owner's own link (`written_by`), as they asked the module for it, so
nothing but another call of theirs takes it away. It makes all of the change or none of it, and
its report holds what it replaced, which is what a second `relink` takes to put it back: the
module's own undo is that (`artifacts.undo` takes back what the owner asked artifacts for)."""

from __future__ import annotations

from collections.abc import Collection, Iterator
from contextlib import suppress
from dataclasses import asdict, dataclass, field, replace
from typing import Any, Literal, get_args

from toft.artifacts import fields
from toft.artifacts.base import ArtifactsHandler, Report, change
from toft.artifacts.catalog import OWNER, ArtifactCatalog, LinkRow, LinkType, now
from toft.artifacts.changes import self_link
from toft.artifacts.levels import RUN, UNREAD, Levels, as_seen, is_run
from toft.artifacts.reads import Read, link_ref
from toft.core.descriptions import checked_tags
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.params import Params
from toft.core.personal import is_original, personal_part
from toft.core.search import check_limit
from toft.core.undo_store import changed_since
from toft.dispatch import Request

LINKED = tuple(kind for kind in get_args(LinkType) if kind != "supersedes")
ENDS = {"source", "type", "target"}


@dataclass(frozen=True, kw_only=True)
class LinkedParams(Params):
    ids: list[str] = field(metadata={"help": "The artifacts, each by its whole id."})
    direction: Literal["out", "in", "both"] = field(
        default="both", metadata={"help": "The links from them, to them, or both."}
    )
    type: LinkType | None = field(default=None, metadata={"help": "Only links of this type."})


class Linked(Read):
    """The links of several artifacts, each with what its other end is (modules only)."""

    name = "artifacts.linked"
    params_cls = LinkedParams
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: LinkedParams, r: Request) -> Report:
        lines = [
            line
            for line in links_at(levels, p.ids, p.direction)
            if p.type is None or line["type"] == p.type
        ]
        ends = ends_of(levels, {line["id"] for line in lines})
        return {"links": [line | ends[line["id"]] for line in lines]}


@dataclass(frozen=True, kw_only=True)
class CopiesParams(Params):
    limit: int = field(default=100, metadata={"help": "At most this many; `total` counts all."})


class Copies(Read):
    """The active artifacts of a tenant that are its copies of personal's (`tenant.use_here`), the
    last one that was taken first, each with the id of its original (modules only). Personal is
    not read for it."""

    name = "artifacts.copies"
    params_cls = CopiesParams
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: CopiesParams, r: Request) -> Report:
        check_limit(p.limit)
        if levels.own is None:
            return {"copies": [], "total": 0}
        originals: dict[str, str] = {}  # by copy, each once, however often it was linked
        for link in reversed(levels.own.links_away_of("derived_from")):
            if is_original({"id": link.target, "revision": link.revision}):
                originals.setdefault(link.source_id, link.target)
        ends = levels.own.ends(originals)
        there = (ends.get(id_) for id_ in originals)
        found = [one for one in there if one is not None and one["status"] == "active"]
        copies = [
            {**{key: one[key] for key in ("id", "type", "name")}, "of": originals[str(one["id"])]}
            for one in found[: p.limit]
        ]
        return {"copies": copies, "total": len(found)}


def links_at(levels: Levels, ids: Collection[str], direction: str) -> Iterator[dict[str, Any]]:
    """Each link of the artifacts `ids`, as seen from each of them, the first made first."""
    own: dict[str, str] = {}  # the id in its catalog, and as it was given
    personal: dict[str, str] = {}
    for ref in ids:
        at = levels.where(ref)
        levels.stop_if_left_out(at)
        (personal if at.personal else own)[at.key] = ref
    # the call's own level also keeps its links to personal's
    seen_here = own | {ref: ref for ref in personal.values()}
    for cat, keys, targets, mine in (
        (levels.own, own, seen_here, False),
        (levels.personal() if personal else None, personal, personal, True),
    ):
        if cat is None:
            continue
        if direction != "in":
            for link in cat.links_at(keys):
                yield said(link, "->", keys[link.source_id], link.target, mine)
        if direction != "out":
            for link in cat.links_at((), targets):
                yield said(link, "<-", targets[link.target], link.source_id, mine)


def is_away(end: str) -> bool:
    """Whether an end of a link is no artifact of its level: a run, or one of personal's."""
    return is_run(end) or personal_part(end) is not None


def said(link: LinkRow, arrow: str, of: str, other: str, personal: bool) -> dict[str, Any]:
    return {
        "of": of,
        "direction": arrow,
        "type": link.type,
        "id": as_seen(other, personal),
        "revision": link.revision or None,
        "link_id": link_ref(link, personal),
        "written_by": link.written_by,
        "created_at": link.created_at,
    }


def ends_of(levels: Levels, refs: Collection[str]) -> dict[str, dict[str, Any]]:
    """What each end of a link is. A run has its type alone: `runs.named` says the rest."""
    keys: dict[bool, dict[str, str]] = {False: {}, True: {}}
    found: dict[str, dict[str, Any]] = {}
    for ref in refs:
        found[ref] = {"end_type": "-", "kind": None, "name": "", "stage": None, "status": "missing"}
        if is_run(ref):
            found[ref] |= {"end_type": "run", "status": None}
        elif levels.unread(ref):
            found[ref]["status"] = UNREAD
        else:
            at = levels.where(ref)
            keys[at.personal][at.key] = ref
    for personal, wanted in keys.items():
        cat = (levels.personal() if personal else levels.own) if wanted else None
        for id_, row in ({} if cat is None else cat.ends(wanted)).items():
            found[wanted[id_]] = {
                "end_type": row["type"],
                "kind": row["kind"],
                "name": as_seen(row["name"], personal),
                "stage": row["stage"],
                "status": row["status"],
            }
    return found


@dataclass(frozen=True, kw_only=True)
class RelinkParams(Params):
    add: list[dict[str, str]] = field(
        default_factory=list,
        metadata={"help": "Links to make: the source, the type and the target of each."},
    )
    drop: list[str] = field(
        default_factory=list, metadata={"help": "Links to take away, each by its whole id."}
    )
    restore: list[dict[str, str]] = field(
        default_factory=list,
        metadata={"help": "Links to make again as they were: `dropped` of an earlier report."},
    )
    sort: list[str] = field(
        default_factory=list, metadata={"help": "Artifacts to take out of the inbox."}
    )
    unsort: list[str] = field(
        default_factory=list, metadata={"help": "Artifacts to put back into it."}
    )
    tags: dict[str, dict[str, list[str]]] = field(
        default_factory=dict,
        metadata={
            "help": "Per artifact the tags that it has, and those to have in their place (`was` "
            "and `now`): refused when it has others by now."
        },
    )
    takes_back: dict[str, list[str]] = field(
        default_factory=dict,
        metadata={
            "help": "Per artifact when it was last changed before the change that is taken back "
            "now, and after it: when nothing changed it since, it was last changed before that."
        },
    )
    look: bool = field(
        default=False,
        metadata={"help": "Refuse what would be refused, and change nothing."},
    )


class _Looked(Exception):
    """All of a change could be made, and none of it was to be."""


class Relink(ArtifactsHandler):
    """Make and take away several links in one change, all or none (modules only)."""

    name = "artifacts.relink"
    params_cls = RelinkParams
    hidden = True
    touches = False
    history_keys = ("links_added", "links_dropped")

    def run(self, levels: Levels, p: RelinkParams, r: Request) -> Report:
        if r.caller is None:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "NOT_OWNER",
                "several links at once are for a module's operation to change",
                "Make one with toft artifacts link SOURCE TYPE TARGET, and take one away with "
                "toft artifacts unlink LINK_ID.",
            )
        cat, moment = self.catalog(levels), now()
        added: list[LinkRow] = []
        dropped: list[LinkRow] = []
        sorted_: list[str] = []
        with suppress(_Looked), cat.transaction():
            took = {id_: cat.artifact(id_) for id_ in p.takes_back}
            for id_ in p.drop:
                link = cat.link(id_)
                if link is None:
                    raise HandlerError(
                        ErrorCategory.CONFLICT,
                        "LINK_GONE",
                        "a link to take away is gone already: another change took it meanwhile",
                        "Do it again if it is still wanted: nothing was changed.",
                    )
                cat.drop_link(id_)
                dropped.append(link)
            for given in p.add:
                link = self.wanted(levels, given, moment)
                same = cat.link_between(link.source_id, link.type, link.target)
                if same is not None and same.written_by == OWNER:
                    continue
                if same is not None:  # its module would drop it one day; the owner's nobody does
                    cat.drop_link(same.id)
                    dropped.append(same)
                    link = replace(same, written_by=OWNER)
                cat.add_link(link)
                added.append(link)
            for given in p.restore:
                old = LinkRow(**given)
                if cat.link_between(old.source_id, old.type, old.target) is not None:
                    continue
                ends = [end for end in (old.source_id, old.target) if not is_away(end)]
                if any(cat.artifact(end) is None for end in ends):
                    raise changed_since("what a link of it was to is gone")
                cat.add_link(old)
            sorted_ += [id_ for id_ in p.sort if self.in_inbox(cat, levels, id_, False)]
            for id_ in p.unsort:
                self.in_inbox(cat, levels, id_, True)
            for id_, tags in p.tags.items():
                self.retag(cat, levels, id_, tags)
            for id_, (before, after) in p.takes_back.items():
                if (row := took[id_]) is not None and row.updated_at == after:
                    cat.changed_at(id_, before)
            if p.look:
                raise _Looked  # nothing of it is kept
        return {
            "links_added": len(added),
            "links_dropped": len(dropped),
            "added": [asdict(link) for link in added],
            "dropped": [asdict(link) for link in dropped],
            "sorted": sorted_,
        }

    def wanted(self, levels: Levels, given: dict[str, str], moment: str) -> LinkRow:
        if set(given) != ENDS or given["type"] not in LINKED:
            raise fields.invalid(
                "`add` holds no link: each is a source, a type and a target",
                f"The type is one of {', '.join(LINKED)}.",
            )
        source = self.changeable(levels, given["source"]).ref
        target = given["target"]
        if not target.startswith(RUN):  # its caller looked the run up
            target = levels.resolve(target).ref
        if source == target:
            raise self_link("an artifact can't link to itself", "Pick another target.")
        return LinkRow(new_id(), source, given["type"], target, moment, OWNER)

    def retag(
        self, cat: ArtifactCatalog, levels: Levels, id_: str, tags: dict[str, list[str]]
    ) -> None:
        row = self.changeable(levels, id_).row
        if list(row.tags) != tags["was"]:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "TAGS_CHANGED",
                "it has other tags by now",
                f"See them: toft artifacts get {row.id}. Nothing was changed.",
            )
        change(cat, row, tags=checked_tags(tags["now"]) if tags["now"] else [])

    def in_inbox(self, cat: ArtifactCatalog, levels: Levels, id_: str, wanted: bool) -> bool:
        """Put the artifact into the inbox or take it out; whether it was the other way."""
        row = self.changeable(levels, id_).row
        if row.unsorted == wanted:
            return False
        change(cat, row, unsorted=wanted)
        return True


HANDLERS = (Linked, Copies, Relink)
