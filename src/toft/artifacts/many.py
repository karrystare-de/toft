"""One change to many artifacts at once: tags put on or taken off, and many of them archived.

It is one run and one undo (`toft.artifacts.undo`), whatever became of each artifact, and one
transaction: a call that is stopped halfway changed none. Two rules say what that is, as for many
tasks (`toft_work.several`):

- **Named by hand**, all of them change or none: one that can't be named or changed refuses the
  call, which says which one it is.
- **Picked from a list**, the caller says with `seen` how it saw each (its `mark` there). One that
  changed since, or is gone, is left as it is and told, and the rest goes through. Its `updated_at`
  does too, for a page that was open before lists had a mark, and a script of then: that one says
  nothing of a change in the same millisecond.

One that is so already is `unchanged`, which is no refusal: of twenty that get a tag, three may have
it. A tag is taken off by its whole name: `oracle` finds `oracle/performance` too, and leaves it.

A document's kind is its module's to change: `docs.set_kind_many`."""

from __future__ import annotations

from abc import abstractmethod
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, ClassVar

from toft.artifacts import fields
from toft.artifacts.base import WARNINGS, Report, change, move, writer
from toft.artifacts.catalog import ArtifactCatalog, ArtifactRow
from toft.artifacts.changes import Change
from toft.artifacts.known_tags import spelled
from toft.artifacts.levels import Levels
from toft.contracts import Issue
from toft.core.descriptions import checked_tags
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Request

AT_ONCE = 200  # artifacts that one call changes: as many as a list shows, and one undo holds
CHANGED, GONE = "changed meanwhile", "gone"

IDS = {
    "help": f"The artifacts to change, up to {AT_ONCE}: each its id, its first characters, its "
    "unique name or @last.",
    "positional": True,
    "complete": "artifact",
}
SEEN = {
    "help": "How you saw each: its id, and its `mark` in the list (toft --json artifacts find "
    "--wide). One that changed since is left as it is and told, and the rest goes through.",
    "unrecorded": True,  # a key may be a name by mistake; and 200 of them are 12 kB in each run
}
DRY_RUN = {"help": "Say what would change, and change nothing."}


@dataclass(frozen=True, kw_only=True)
class ManyParams(Params):
    ids: list[str] = field(metadata=IDS)
    seen: Mapping[str, str] = field(default_factory=dict, metadata=SEEN)
    dry_run: bool = field(default=False, metadata=DRY_RUN)


@dataclass(frozen=True, kw_only=True)
class TagManyParams(ManyParams):
    tags: list[str] = field(
        metadata={
            "help": "Tags: several words, or comma-separated text (a,b); a nested one whole "
            "(oracle/performance), in any case: it is saved as the level spells it already.",
            "complete": "tag",
            "unrecorded": True,
        }
    )


@dataclass(frozen=True, kw_only=True)
class UntagManyParams(TagManyParams):
    tags: list[str] = field(
        metadata={
            "help": "The tags to take off, in any case: several words, or comma-separated (a,b).",
            "complete": "tag",
            "unrecorded": True,
        }
    )


@dataclass(frozen=True)
class Left:
    """One that is left as it is, and why. `row`: as it is now, None when it is gone."""

    id: str
    why: str
    row: ArtifactRow | None = None


class Many[P: ManyParams](Change):
    """Base of a change to many artifacts. An operation says what of each it changes (`WHAT`, a
    column), what that becomes (`becomes`), and how it is written (`write`)."""

    history_keys = ("changed", "unchanged", "left", "dry_run")
    WHAT: ClassVar[str]

    @abstractmethod
    def becomes(self, p: P, row: ArtifactRow) -> Any:
        """The column's value after the change; the one it has when nothing changes."""

    @abstractmethod
    def write(self, cat: ArtifactCatalog, row: ArtifactRow, value: Any, r: Request) -> None: ...

    def run(self, levels: Levels, p: P, r: Request) -> Report:
        cat, lines, left = self.catalog(levels), dict[str, Report](), list[Left]()
        changed = 0
        for row in self.named(levels, p):
            if isinstance(row, Left):
                left.append(row)
                lines[row.id] = self.line(row.id, row.row, None, row.why)
                continue
            value = self.becomes(p, row)
            does = value != getattr(row, self.WHAT)
            changed += does
            lines[row.id] = self.line(row.id, row, value) | {"changes": does}
            if does and not p.dry_run:
                self.write(cat, row, value, r)
        return {
            "changed": changed,
            "unchanged": len(lines) - changed - len(left),
            "left": len(left),
            "dry_run": p.dry_run,
            "artifacts": list(lines.values()),
            WARNINGS: told(left),
        }

    def touched(self, report: Report) -> tuple[str, ...]:
        """What the run touched: those it changed. A dry run touches none."""
        if report["dry_run"]:
            return ()
        return tuple(line["id"] for line in report["artifacts"] if line["changes"])

    def line(self, id_: str, row: ArtifactRow | None, value: Any, why: str | None = None) -> Report:
        """What is said of one: what it had, and what it has after the change."""
        was = None if row is None else getattr(row, self.WHAT)
        return {
            "id": id_,
            "type": None if row is None else row.type,
            "name": None if row is None else row.name,
            "was": said(was),
            self.WHAT: said(was if why else value),
            "changes": False,
            "why": why,
        }

    def named(self, levels: Levels, p: P) -> list[ArtifactRow | Left]:
        """Each that `ids` names, once, in their order."""
        if not 0 < len(p.ids) <= AT_ONCE:
            raise fields.invalid(
                f"`ids` takes 1 to {AT_ONCE} artifacts", "Pass the id of each: toft artifacts find"
            )
        found: dict[str, ArtifactRow | Left] = {}
        for at, ref in enumerate(p.ids, 1):
            try:
                row = self.changeable(levels, ref).row
            except HandlerError as exc:
                if ref in p.seen and exc.code == "ARTIFACT_NOT_FOUND":
                    found.setdefault(ref, Left(ref, GONE))
                    continue
                if len(p.ids) > 1:
                    exc.message = f"artifact {at} of {len(p.ids)}: {exc.message}"
                raise
            same = p.seen.get(row.id, row.mark) in (row.mark, row.updated_at)
            found.setdefault(row.id, row if same else Left(row.id, CHANGED, row))
        if p.seen.keys() - found.keys():
            raise fields.invalid(
                "`seen` has a key that is the id of none of `ids`",
                "Give it the `id` and the `mark` that the list has: toft --json artifacts find "
                "--wide",
            )
        return list(found.values())


def said(value: Any) -> str | None:
    return ", ".join(value) if isinstance(value, tuple | list) else value


def told(left: Sequence[Left]) -> tuple[Issue, ...]:
    """That some were left as they are, and why; not which, as a name may be the owner's words."""
    if not left:
        return ()
    whys = Counter(one.why for one in left)
    why = ", ".join(f"{n} {why}" for why, n in whys.items()) if len(whys) > 1 else left[0].why
    many = "1 artifact was left as it is"
    if len(left) > 1:
        many = f"{len(left)} artifacts were left as they are"
    hint = "See them as they are now: toft artifacts find --status all"
    return (Issue("ARTIFACTS_LEFT", f"{many}: {why}", hint, ErrorCategory.CONFLICT),)


def _columns(what: str) -> dict[str, dict[str, type]]:
    return {
        "artifacts": {
            "id": str, "type": str, "name": str, "was": str, what: str, "changes": bool, "why": str,
        }
    }  # fmt: skip


class SetTags(Many[TagManyParams]):
    WHAT = "tags"
    tables = _columns("tags")

    def looked_up(self, levels: Levels, r: Request) -> TagManyParams:
        """With the tags as the level spells them, looked for before the catalog is locked."""
        p: TagManyParams = r.params
        return replace(p, tags=spelled(self.catalog(levels), checked_tags(p.tags)))

    def run(self, levels: Levels, p: TagManyParams, r: Request) -> Report:
        return {"tags": p.tags} | super().run(levels, p, r)

    def write(self, cat: ArtifactCatalog, row: ArtifactRow, value: Any, r: Request) -> None:
        change(cat, row, tags=value)


class TagMany(SetTags):
    """Add tags to many artifacts, in one change that one undo takes back.

    One that has a tag already keeps it as it is spelled there. --dry-run says what would change."""

    name = "artifacts.tag_many"
    params_cls = TagManyParams

    def becomes(self, p: TagManyParams, row: ArtifactRow) -> tuple[str, ...]:
        have = fields.name_keys(row.tags)
        return (*row.tags, *(tag for tag in p.tags if fields.name_key(tag) not in have))


class UntagMany(SetTags):
    """Remove tags from many artifacts (any case), in one change that one undo takes back.

    A tag goes by its whole name: those nested below it stay. --dry-run says what would change."""

    name = "artifacts.untag_many"
    params_cls = UntagManyParams

    def becomes(self, p: TagManyParams, row: ArtifactRow) -> tuple[str, ...]:
        drop = fields.name_keys(p.tags)
        return tuple(tag for tag in row.tags if fields.name_key(tag) not in drop)


class ArchiveMany(Many[ManyParams]):
    """Archive many artifacts, in one change that one undo takes back; each one's stage goes too.

    Archived is hidden from lists, and nothing is deleted: artifacts set_status brings one back.
    --dry-run says what would change."""

    name = "artifacts.archive_many"
    params_cls = ManyParams
    WHAT = "status"
    tables = _columns("status")

    def becomes(self, p: ManyParams, row: ArtifactRow) -> str:
        return "archived"

    def write(self, cat: ArtifactCatalog, row: ArtifactRow, value: Any, r: Request) -> None:
        move(cat, row, writer(r), status=value)


HANDLERS = (TagMany, UntagMany, ArchiveMany)
