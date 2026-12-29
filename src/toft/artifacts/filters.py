"""The filters `find`, `counts`, `search` and `graph` share: an artifact's type, kind, tags,
level, stage, and when it was created or last changed. `FilterParams` is what a call gives;
`Narrow` is the filter checked: what the catalog narrows on in SQL (`Narrow.filter`), and the
level (`Narrow.keeps` asks an artifact the call already has)."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any, Literal

from toft.artifacts import fields
from toft.artifacts.catalog import Filter, Stage
from toft.artifacts.levels import Found, Levels
from toft.core.ages import parse_moment, stamp
from toft.core.descriptions import checked_tags
from toft.core.errors import did_you_mean
from toft.core.params import Params
from toft.dispatch import Dispatcher, Level

DateField = Literal["updated", "created"]
TYPE: dict[str, Any] = {"complete": "artifact_type"}


@dataclass(frozen=True, kw_only=True)
class FilterParams(Params):
    type: str | None = field(
        default=None, metadata={"help": "Only this type (toft artifacts types).", **TYPE}
    )
    kind: str | None = field(
        default=None,
        metadata={"help": "Only this kind, in any case: what its module calls it (design)."},
    )
    without_kind: str | None = field(
        default=None,
        metadata={"help": "Every kind but this one, in any case (daily log)."},
    )
    tags: list[str] = field(
        default_factory=list,
        metadata={
            "help": "Has all these tags, in any case (oracle also finds oracle/performance).",
            "complete": "tag",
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
    date: DateField | None = field(
        default=None,
        metadata={"help": "The date --since and --before compare: updated (default) or created."},
    )
    unsorted: bool | None = field(
        default=None, metadata={"help": "Only those in the inbox (--unsorted), or the sorted ones."}
    )


def known_types(dispatcher: Dispatcher) -> list[str]:
    """Every artifact type a registered module declares."""
    return sorted({t for m in dispatcher.modules() for t in m.artifact_types})


def checked_type(type_: str, types: Collection[str]) -> str:
    """`type_`, which a module declares: INVALID_PARAMS, with the closest, when none does."""
    if type_ in types:
        return type_
    raise fields.invalid(
        f"no module registers the artifact type {fields.shown(type_)}",
        f"{did_you_mean(type_, types)} The types: {', '.join(types)} "
        "(toft artifacts types).".lstrip(),
    )


@dataclass(frozen=True)
class Narrow:
    """A filter, checked: `filter` what the catalog narrows on (every status), its kind in any
    case and a nested tag counting for its parent, and `level` which catalogs are read (None:
    each one the call reads)."""

    filter: Filter = Filter(status=None)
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
        if p.type is not None:
            checked_type(p.type, types)
        return cls(
            filter=Filter(
                type=p.type,
                status=None,
                stage=p.stage,
                unsorted=p.unsorted,
                since=_moment(p.since, "since"),
                before=_moment(p.before, "before"),
                date=p.date or "updated",
                kind=_kind(p.kind),
                without_kind=_kind(p.without_kind),
                tags=tuple(checked_tags(p.tags)) if p.tags else (),
            ),  # fmt: skip
            level=p.level,
        )

    def reads(self, level: Level) -> bool:
        """Whether an artifact of `level` can pass."""
        return self.level is None or self.level == level

    def keeps(self, levels: Levels, found: Found) -> bool:
        """Whether `found`, which `filter` keeps, is of the level asked for."""
        return self.reads(levels.level_of(found))


def _kind(given: str | None) -> str | None:
    kind = fields.kind(given)
    return None if kind is None else kind.casefold()


def _moment(text: str | None, name: str) -> str | None:
    return None if text is None else stamp(parse_moment(text, name))
