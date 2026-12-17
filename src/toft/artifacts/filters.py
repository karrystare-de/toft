"""The filters `search` and `graph` share: an artifact's type, kind, tags, level, stage, and
when it was created or last changed. `FilterParams` is what a call gives; `Narrow` is the
filter checked, which keeps or drops each artifact."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Literal

from toft.artifacts import fields
from toft.artifacts.catalog import ArtifactRow, Stage, stamp
from toft.artifacts.levels import Found, Levels
from toft.core.ages import parse_moment
from toft.core.errors import did_you_mean
from toft.core.params import Params
from toft.dispatch import Dispatcher, Level

DateField = Literal["updated", "created"]


@dataclass(frozen=True, kw_only=True)
class FilterParams(Params):
    type: str | None = field(
        default=None,
        metadata={"help": "Only this type (toft artifacts types).", "complete": "artifact_type"},
    )
    kind: str | None = field(
        default=None,
        metadata={"help": "Only this kind, in any case: what its module calls it (design)."},
    )
    tags: list[str] = field(
        default_factory=list,
        metadata={
            "help": "Has all these tags, in any case (oracle also finds oracle/performance).",
            "unrecorded": True,
        },
    )
    level: Level | None = field(
        default=None,
        metadata={"help": "Only this level: tenant, or personal (read-only from a tenant)."},
    )
    stage: Stage | None = field(default=None, metadata={"help": "Only this stage."})
    since: str | None = field(
        default=None,
        metadata={"help": "Only those changed (--date created: made) since an age (2d) or a time."},
    )
    before: str | None = field(
        default=None,
        metadata={"help": "Only those changed (--date created: made) before an age or a time."},
    )
    date: DateField = field(
        default="updated",
        metadata={"help": "The date --since and --before compare: updated (default) or created."},
    )


def known_types(dispatcher: Dispatcher) -> list[str]:
    """Every artifact type a registered module declares."""
    return sorted({t for m in dispatcher.modules() for t in m.artifact_types})


@dataclass(frozen=True)
class Narrow:
    """A filter, checked: each part None (or empty) takes every artifact. `kind` is
    casefolded; `since` and `before` are UTC times as a row keeps them."""

    type: str | None = None
    kind: str | None = None
    tags: tuple[str, ...] = ()
    level: Level | None = None
    stage: str | None = None
    since: str | None = None
    before: str | None = None
    date: DateField = "updated"

    @classmethod
    def of(cls, p: FilterParams, types: Collection[str]) -> Narrow:
        """`p` checked: INVALID_PARAMS for a type no module declares (with the closest), a
        tag off its rules, or a date that is neither an age nor a time."""
        if p.type is not None and p.type not in types:
            raise fields.invalid(
                f"no module registers the artifact type {fields.shown(p.type)}",
                f"{did_you_mean(p.type, types)} The types: {', '.join(types)} "
                "(toft artifacts types).".lstrip(),
            )
        return cls(
            type=p.type,
            kind=fields.kind(p.kind).casefold() if p.kind is not None else None,
            tags=tuple(fields.tags(p.tags)) if p.tags else (),
            level=p.level,
            stage=p.stage,
            since=_moment(p.since, "since"),
            before=_moment(p.before, "before"),
            date=p.date,
        )

    def reads(self, level: Level) -> bool:
        """Whether an artifact of `level` can pass."""
        return self.level is None or self.level == level

    def keeps(self, levels: Levels, found: Found) -> bool:
        """Whether `found` passes every part."""
        row = found.row
        return (
            self.reads(levels.level_of(found))
            and (self.type is None or row.type == self.type)
            and (self.kind is None or (row.kind or "").casefold() == self.kind)
            and all(any(fields.tag_matches(w, t) for t in row.tags) for w in self.tags)
            and (self.stage is None or row.stage == self.stage)
            and self._in_time(row)
        )

    def _in_time(self, row: ArtifactRow) -> bool:
        at = row.created_at if self.date == "created" else row.updated_at
        return (self.since is None or at >= self.since) and (
            self.before is None or at < self.before
        )


def _moment(text: str | None, name: str) -> str | None:
    return None if text is None else stamp(parse_moment(text, name))
