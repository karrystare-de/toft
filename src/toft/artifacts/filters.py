"""The filters `search` and `graph` share: an artifact's type, kind, tags, level, stage, and
when it was created or last changed. `FilterParams` is what a call gives; `Narrow` is the
filter checked: the part the catalog narrows on in SQL (`Narrow.filter`), and the part it
keeps or drops each artifact by (`Narrow.keeps`: a kind in any case, nested tags, a level)."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Literal

from toft.artifacts import fields
from toft.artifacts.catalog import Filter, Stage
from toft.artifacts.levels import Found, Levels
from toft.artifacts.reads import stage_filter, tags_filter, type_filter
from toft.core.ages import parse_moment, stamp
from toft.core.errors import did_you_mean
from toft.core.params import Params
from toft.dispatch import Dispatcher, Level

DateField = Literal["updated", "created"]


@dataclass(frozen=True, kw_only=True)
class FilterParams(Params):
    type: str | None = type_filter()
    kind: str | None = field(
        default=None,
        metadata={"help": "Only this kind, in any case: what its module calls it (design)."},
    )
    tags: list[str] = tags_filter()
    level: Level | None = field(
        default=None,
        metadata={"help": "Only this level: tenant, or personal (read-only from a tenant)."},
    )
    stage: Stage | None = stage_filter()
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
    """A filter, checked: `filter` what the catalog narrows on (every status), and what it
    can't: `kind` (casefolded), `tags` (a nested one counts for its parent) and `level`;
    each None (or empty) takes every artifact."""

    filter: Filter = Filter(status=None)
    kind: str | None = None
    tags: tuple[str, ...] = ()
    level: Level | None = None

    @classmethod
    def of(cls, p: FilterParams, types: Collection[str], from_tenant: bool) -> Narrow:
        """`p` checked: INVALID_PARAMS for a type no module declares (with the closest), a
        tag off its rules, a date that is neither an age nor a time, or the tenant level
        asked in a personal session (`from_tenant` False), which has none."""
        if p.level == "tenant" and not from_tenant:
            raise fields.invalid(
                "a personal session has no tenant level: it reads only personal's artifacts",
                "Leave out --level, or pass --level personal; a tenant's artifacts are read "
                "in its own session (toft --tenant NAME ...).",
            )
        if p.type is not None and p.type not in types:
            raise fields.invalid(
                f"no module registers the artifact type {fields.shown(p.type)}",
                f"{did_you_mean(p.type, types)} The types: {', '.join(types)} "
                "(toft artifacts types).".lstrip(),
            )
        return cls(
            filter=Filter(
                type=p.type,
                status=None,
                stage=p.stage,
                since=_moment(p.since, "since"),
                before=_moment(p.before, "before"),
                date=p.date,
            ),  # fmt: skip
            kind=fields.kind(p.kind).casefold() if p.kind is not None else None,
            tags=tuple(fields.tags(p.tags)) if p.tags else (),
            level=p.level,
        )

    def reads(self, level: Level) -> bool:
        """Whether an artifact of `level` can pass."""
        return self.level is None or self.level == level

    def keeps(self, levels: Levels, found: Found) -> bool:
        """Whether `found`, which `filter` keeps, passes the rest."""
        row = found.row
        return (
            self.reads(levels.level_of(found))
            and (self.kind is None or (row.kind or "").casefold() == self.kind)
            and fields.has_tags(row.tags, self.tags)
        )


def _moment(text: str | None, name: str) -> str | None:
    return None if text is None else stamp(parse_moment(text, name))
