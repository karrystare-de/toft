"""The operations that read: `get`, `find` and its `counts`, `recent`, `related`, the lists the
shell completes from (`names`, `types`), and what a run's artifacts are called (`named`). A read
opens the level's catalog only if it exists, so it makes nothing, and touches no artifact
(`@last` never moves on a read)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from toft.artifacts import fields
from toft.artifacts.base import ID, ArtifactsHandler, Report, lister
from toft.artifacts.catalog import (
    SHOWN,
    ArtifactRow,
    ArtifactStatus,
    Filter,
    Line,
    LinkRow,
    Sort,
    read_tags,
)
from toft.artifacts.filters import TYPE, FilterParams, Narrow, checked_type, known_types
from toft.artifacts.levels import (
    RUN,
    UNREAD,
    Found,
    Levels,
    Where,
    ambiguous,
    as_seen,
    is_run,
)
from toft.core.errors import ErrorCategory, did_you_mean
from toft.core.params import Params
from toft.core.personal import PREFIX, own_part, personal_part
from toft.core.search import check_limit, folded_words
from toft.dispatch import Level, Request

RECENT_RUNS = 500  # `recent` reads this many of the latest runs
NAMED_MAX = 1000  # `named` takes at most this many ids
DEPTH_MAX = 5  # `related` and `graph` follow links at most this many steps
TAGS_MAX = 100  # `counts` gives at most this many tags, the most used


@dataclass(frozen=True, kw_only=True)
class GetParams(Params):
    id: str | None = field(default=None, metadata=ID)
    type: str | None = field(default=None, metadata={"help": "With --name: its type.", **TYPE})
    name: str | None = field(default=None, metadata={"help": "Its whole name, with --type."})


@dataclass(frozen=True, kw_only=True)
class FindFilters(FilterParams):
    """What `find` and `counts` keep artifacts by, and what a saved view may hold."""

    level: Level | Literal["all"] | None = field(
        default=None,
        metadata={
            "help": "tenant, personal (read-only from a tenant) or all of what is read here "
            "(default: the level the command runs at)."
        },
    )
    name: str | None = field(
        default=None,
        metadata={
            "help": "Words of the name, or parts of them, in any order and case, with or without "
            "their marks (--exact: the whole name); personal:NAME looks in personal from a tenant."
        },
    )
    exact: bool = field(default=False, metadata={"help": "Match --name whole, in any case."})
    text: str | None = field(
        default=None,
        metadata={
            "help": "Words in the name, description or tags, in any order and case, with or "
            "without their marks."
        },
    )
    status: ArtifactStatus | Literal["all"] = field(
        default="active", metadata={"help": "Only this status (default active), or all."}
    )
    broken: bool = field(
        default=False, metadata={"help": "Only those with a link to an artifact that is gone."}
    )


@dataclass(frozen=True, kw_only=True)
class CountParams(FindFilters):
    trash: bool = field(
        default=True,
        metadata={"help": "--no-trash leaves out what is in the trash, as a graph does."},
    )


@dataclass(frozen=True, kw_only=True)
class FindParams(FindFilters):
    sort: str | None = field(
        default=None,
        metadata={
            "help": "The column to sort by, and -COLUMN for the last first (default "
            "-updated_at): name, type, stage, updated_at, ..."
        },
    )
    wide: bool = field(
        default=False,
        metadata={
            "help": "More columns: kind, level, classification, its links, and whether one is "
            "broken."
        },
    )
    limit: int = field(default=100, metadata={"help": "At most this many (default 100)."})
    ids: list[str] | None = field(
        default=None,
        metadata={
            "help": "Only these, each as its own level names it: those a module's catalog names.",
            "internal": True,
        },
    )
    pinned: bool = field(
        default=False,
        metadata={
            "help": "Only what is pinned in the level that asks, also of personal's (--level all).",
            "internal": True,
        },
    )


@dataclass(frozen=True, kw_only=True)
class RecentParams(Params):
    type: str | None = field(
        default=None, metadata={"help": "Only these types (comma-separated).", **TYPE}
    )
    of: str | None = field(
        default=None,
        metadata={
            "help": "Only the types a field that completes this takes (scope: scope, project "
            "or lake; project: project): what @last reads."
        },
    )
    limit: int = field(default=10, metadata={"help": "At most this many (default 10)."})


@dataclass(frozen=True, kw_only=True)
class RelatedParams(Params):
    id: str = field(metadata=ID)
    direction: Literal["both", "out", "in"] = field(
        default="both", metadata={"help": "out: its links, in: links to it, or both."}
    )
    depth: int = field(
        default=1, metadata={"help": f"Follow links this many steps (1-{DEPTH_MAX})."}
    )


@dataclass(frozen=True, kw_only=True)
class NamedParams(Params):
    ids: list[str] = field(metadata={"help": "Artifact ids, as a run lists them."})


@dataclass(frozen=True, kw_only=True)
class NoParams(Params):
    pass


class Read(ArtifactsHandler):
    """A read of artifacts: it opens the catalogs there are, and runs SELECTs on them. One
    that also changes something when asked (`doctor --repair`) is no `Read`."""

    safety_tier = "S0"
    reads_only = True
    touches = False


def line(found: Found) -> Report:
    """An artifact as a list shows it."""
    return _line(found.row, found.row.tags, found.personal)


def _line(row: ArtifactRow | Line, tags: Sequence[str], personal: bool) -> Report:
    before = PREFIX if personal else ""
    return {
        "id": before + row.id,
        "type": row.type,
        "name": before + row.name,
        "status": row.status,
        "stage": row.stage,
        "tags": ", ".join(tags),
        "description": row.description,
        "updated": row.updated_at[:19].replace("T", " "),
    }


class Get(Read):
    """Show one artifact: by id, first part of an id or name, or by --type and --name."""

    name = "artifacts.get"
    params_cls = GetParams

    def run(self, levels: Levels, p: GetParams, r: Request) -> Report:
        if p.id:
            found = levels.resolve(p.id)
        elif p.name:
            if p.type is not None:
                checked_type(p.type, known_types(self.context.dispatcher))
            found = self.by_name(levels, p.type, p.name)
        else:
            raise fields.invalid(
                "which artifact?", "Pass an id (or @last), or --type TYPE --name NAME."
            )
        at = levels.where(found.ref)
        assert at.catalog is not None  # it was found there
        into = len(at.catalog.links_to(found.row.id))
        if found.personal and levels.own is not None:  # the tenant's links to it too
            into += len(levels.own.links_to(found.ref))
        return found.report() | {
            "made_in": levels.made_in(found),
            "links_out": len(at.catalog.links_from(found.row.id)),
            "links_in": into,
        }

    @staticmethod
    def by_name(levels: Levels, type_: str | None, name: str) -> Found:
        at = levels.where(name)
        levels.stop_if_left_out(at)
        rows = at.catalog.named(fields.name_key(at.key), type_) if at.catalog else []
        if not rows:
            near = did_you_mean(at.key, at.catalog.names()) if at.catalog else ""
            raise fields.Naming(
                ErrorCategory.NOT_FOUND,
                "ARTIFACT_NOT_FOUND",
                f"no {type_ or 'artifact'} named {fields.shown(name)}",
                f"{near} Find them: toft artifacts find --name PART".lstrip(),
            ).of(near)
        active = [r for r in rows if r.status == "active"]
        if len(active) > 1 and any(r.shared_name for r in active):  # the newest is a guess
            raise ambiguous(active, name, level=PREFIX if at.personal else "")
        return Found(rows[0], personal=at.personal)


def refuse_unknown_column(column: str, known: tuple[str, ...] = SHOWN) -> None:
    if column not in known:
        raise fields.invalid(
            f"an artifact has no column {fields.shown(column)}",
            f"{did_you_mean(column, known)} Its columns: {', '.join(known)}.".lstrip(),
        )


class Finding(Read):
    """What `find` and `counts` share: which catalogs the filters look in, and for what."""

    def looked_in(self, levels: Levels, p: FindFilters) -> list[tuple[Where, Filter]]:
        if p.exact and p.name is None:
            raise fields.invalid(
                "--exact matches --name whole, and no name is given",
                "Pass --name NAME with --exact, or leave out --exact.",
            )
        level = None if p.level == "all" else p.level
        asked: FilterParams = replace(p, level=level)
        narrow = Narrow.of(asked, known_types(self.context.dispatcher), levels.from_tenant)
        at = levels.where(p.name or "")
        name = fields.name_key(at.key) if p.name else ""  # `personal:` alone: every one
        if p.level is None or at.personal:
            places = [at] if at.catalog is not None and narrow.reads(self.level(levels, at)) else []
        else:
            places = levels.readable(level)
        wanted = replace(
            narrow.filter,
            name_key=name if p.exact else None,
            name_words=tuple(folded_words(at.key)) if name and not p.exact else (),
            words=tuple(folded_words(p.text or "")),
            status=None if p.status == "all" else p.status,
        )
        if not p.broken:
            return [(at, wanted) for at in places]
        return [(at, replace(wanted, ids=with_broken_link(levels, at))) for at in places]

    @staticmethod
    def level(levels: Levels, at: Where) -> Level:
        return "personal" if at.personal or not levels.from_tenant else "tenant"


class Find(Finding):
    """Find artifacts by type, name, tags, text, status or stage, the newest change first."""

    name = "artifacts.find"
    params_cls = FindParams

    def run(self, levels: Levels, p: FindParams, r: Request) -> Report:
        check_limit(p.limit)
        sort = Sort() if p.sort is None else Sort.of(p.sort)
        refuse_unknown_column(sort.column)
        places = self.looked_in(levels, p)
        if p.ids is not None:
            places = [(at, among(narrowed, p.ids)) for at, narrowed in places]
        if p.pinned:
            pins = pinned(levels)
            places = [
                (at, among(narrowed, [own_part(ref) for ref in pins if is_of(ref, at)]))
                for at, narrowed in places
            ]
        if p.wide:
            rows = [
                (Found(one.row, personal=at.personal), one.by, one.row.id)
                for at, narrowed in places
                if at.catalog is not None
                for one in at.catalog.listed(narrowed, sort, p.limit)
            ]
            found = [one for one, *_ in _in_order(sort, rows, len(places))[: p.limit]]
            return {"artifacts": [line(f) | wide(levels, f) for f in found]}
        lines = [
            (_line(one, read_tags(one.tags), at.personal), one.sorted_by, one.id)
            for at, narrowed in places
            if at.catalog is not None
            for one in at.catalog.lines(narrowed, sort, p.limit)
        ]
        return {"artifacts": [one for one, *_ in _in_order(sort, lines, len(places))[: p.limit]]}


def _in_order[T](
    sort: Sort, rows: list[tuple[T, Any, str]], levels: int
) -> list[tuple[T, Any, str]]:
    """The rows of `levels` levels as one list: each with what it is sorted by, and its id."""
    return sort.merged(rows, key=lambda one: one[1:]) if levels > 1 else rows


def pinned(levels: Levels) -> list[str]:
    """What is pinned in the call's level, by the ids that it knows them by."""
    pins = levels.own.pages("pin") if levels.own is not None else []
    return [row.artifact for row in pins if row.artifact is not None]


def is_of(ref: str, at: Where) -> bool:
    return (personal_part(ref) is not None) == at.personal


def among(narrowed: Filter, ids: list[str]) -> Filter:
    """`narrowed`, and only those of `ids`."""
    return replace(narrowed, ids=tuple(i for i in ids if narrowed.ids is None or i in narrowed.ids))


def wide(levels: Levels, found: Found) -> Report:
    """What a wide list adds to an artifact's line."""
    at = levels.where(found.ref)
    assert at.catalog is not None  # its row was read from it
    away = at.catalog.links_away(at.key)  # a document may link to a thousand that are here
    return {
        "kind": found.row.kind,
        "level": levels.level_of(found),
        "read_only": found.personal,
        "classification": found.row.classification,
        "module": found.row.module,
        "links": link_count(levels, found.ref),
        "broken": any(is_broken(levels, as_seen(k.target, at.personal)) for k in away),
        "unsorted": found.row.unsorted,
        "created_at": found.row.created_at,
        "updated_at": found.row.updated_at,
        "mark": found.row.mark,
    }


def is_broken(levels: Levels, target: str) -> bool:
    """Whether a link's target is an artifact that is gone. A run's is not asked for here: run
    history says it (`related`)."""
    return not (is_run(target) or levels.unread(target) or levels.find(target) is not None)


def with_broken_link(levels: Levels, at: Where) -> tuple[str, ...]:
    """The ids, in the catalog of `at`, of the artifacts with a link to one that is gone."""
    assert at.catalog is not None
    away = at.catalog.links_away()
    return tuple({k.source_id for k in away if is_broken(levels, as_seen(k.target, at.personal))})


# The filters `counts` counts, each by the column `Catalog.told_apart` gives.
TOLD_APART = ("type", "kind", "stage", "status")


class Counts(Finding):
    """Count the artifacts each filter of artifacts find would leave, by its values.

    Each filter's counts take every other filter given, so they say what picking another of
    its values would show. A tag counts the artifacts with one nested under it too."""

    name = "artifacts.counts"
    params_cls = CountParams

    def run(self, levels: Levels, p: CountParams, r: Request) -> Report:
        total, by = 0, {name: Counter[str]() for name in (*TOLD_APART, "level", "tag")}
        # the filters that are counted are left out here, and asked of each group below
        wanted = {
            "type": p.type,
            "kind": fields.name_key(p.kind) if p.kind is not None else None,
            "stage": p.stage,
            "status": None if p.status == "all" else p.status,
            "level": None if p.level in (None, "all") else p.level,
        }
        without = None if p.without_kind is None else fields.name_key(p.without_kind)
        every = p if p.level is None else replace(p, level="all")
        for at, narrowed in self.looked_in(levels, every):
            assert at.catalog is not None  # only those there are
            narrowed = replace(narrowed, trash=p.trash)
            apart = replace(
                narrowed, type=None, kind=None, without_kind=None, stage=None, status=None
            )
            level = self.level(levels, at)
            for group in at.catalog.told_apart(apart):
                has = {**group, "level": level}
                missed = [n for n, want in wanted.items() if want not in (None, folded(n, has[n]))]
                if without is not None and folded("kind", has["kind"]) == without:
                    missed = [*(n for n in missed if n != "kind"), "kind"]
                if not missed:
                    total += group["artifacts"]
                # what a filter's other value shows: all that only this filter leaves out too
                for name in missed or wanted:
                    if len(missed) <= 1 and has[name] is not None:
                        by[name][has[name]] += group["artifacts"]
            if wanted["level"] in (None, level):
                for tags, artifacts in at.catalog.tagged(narrowed):
                    for tag in {one for each in tags for one in above(each)}:
                        by["tag"][tag] += artifacts
        return {
            "counts": [
                {"filter": "total", "value": None, "artifacts": total},
                *(
                    {"filter": name, "value": value, "artifacts": n}
                    for name, counted in by.items()
                    for value, n in most(counted, TAGS_MAX if name == "tag" else None)
                ),
            ]
        }


def most(counted: Counter[str], limit: int | None) -> list[tuple[str, int]]:
    """The highest counts first, and equal ones by their value: the same each time."""
    return sorted(counted.items(), key=lambda one: (-one[1], one[0]))[:limit]


def folded(name: str, value: str | None) -> str | None:
    """What a filter compares: a kind in any case, any other as it is."""
    return fields.name_key(value) if name == "kind" and value is not None else value


def above(tag: str) -> list[str]:
    """A tag, and each it is nested under: `a/b/c`, `a/b`, `a`."""
    parts = tag.split("/")
    return ["/".join(parts[:n]) for n in range(len(parts), 0, -1)]


class Recent(Read):
    """List the artifacts the latest runs touched, the newest first: what @last names.

    Archived ones are listed too."""

    name = "artifacts.recent"
    params_cls = RecentParams
    recorded = False  # resolving @last must never become the last run itself

    def run(self, levels: Levels, p: RecentParams, r: Request) -> Report:
        check_limit(p.limit)
        types = self.types(p)
        seen: dict[str, str] = {}  # artifact id -> the newest run that touched it
        for run in self.latest_runs():
            for aid in run["artifacts"]:
                seen.setdefault(str(aid), str(run["run_id"]))
        out = []
        for aid, run_id in seen.items():
            found = levels.touched(aid)
            if found is not None and (types is None or found.row.type in types):
                out.append({**line(found), "run_id": run_id})
                if len(out) == p.limit:
                    break
        return {"artifacts": out}

    def types(self, p: RecentParams) -> set[str] | None:
        """The types asked for: --type's, or those a field of kind --of takes: the artifact
        types of the module that lists its names, or the one type whose names alone that
        module lists there (`project` of storage's, `work_task` of the work plugin's: its
        `NameSource.where` says so); None for any (an `artifact` field)."""
        if p.type:
            known = known_types(self.context.dispatcher)
            asked = [t.strip() for t in p.type.split(",") if t.strip()]
            return {checked_type(t, known) for t in asked or [p.type]}
        if p.of is None:
            return None
        holder = lister(self.context.dispatcher, p.of)
        if holder is None:
            raise fields.invalid(
                f"no module lists the names of a {fields.shown(p.of)} field",
                "Pass a field type @last fills: artifact or scope.",
            )
        if holder.name == self.module:
            return None
        where = holder.names[p.of].where
        one = where.get("type", p.of) if where else None
        return {one} if one in holder.artifact_types else set(holder.artifact_types)

    def latest_runs(self) -> list[dict[str, Any]]:
        """The latest runs of the level's history; none when nothing is recorded yet."""
        result = self.context.dispatch("runs.recent", limit=RECENT_RUNS, check=False)
        if not result.ok and result.errors[0].code == "NO_RUNS":
            return []
        return list(result.raise_for_error().report["runs"])


class Related(Read):
    """What an artifact links to and what links to it, as a small tree."""

    name = "artifacts.related"
    params_cls = RelatedParams

    def run(self, levels: Levels, p: RelatedParams, r: Request) -> Report:
        check_depth(p.depth)
        start = levels.resolve(p.id)
        lines: list[Report] = []
        visited = {start.ref}

        def walk(ref: str, depth: int) -> None:
            for seen in links_of(levels, ref, p.direction):
                link, other = seen.link, seen.other
                end_type, kind, name, status = self.end(levels, other)
                lines.append(
                    {
                        "link": "  " * (depth - 1) + f"{seen.arrow} {link.type}",
                        "direction": seen.arrow,
                        "type": link.type,
                        "id": other,
                        "end_type": end_type,
                        "kind": kind,
                        "name": name,
                        "status": status,
                        "link_id": seen.ref,
                        "written_by": link.written_by,
                        "created_at": link.created_at,
                        "revision": link.revision or None,
                    }
                )
                if depth < p.depth and other not in visited and end_type not in ("run", "-"):
                    visited.add(other)
                    walk(other, depth + 1)

        walk(start.ref, 1)
        return {"artifact": start.label, "links": lines}

    def end(self, levels: Levels, target: str) -> tuple[str, str | None, str, str]:
        """The type, kind, name and status of a link's other end: an artifact's, `run`, or `-`
        when it is gone (`missing`). Personal's run, from a tenant, is `run` and `unread`: the
        tenant's run history does not hold it."""
        if is_run(target) and not target.startswith(RUN):
            return "run", None, "", UNREAD
        if target.startswith(RUN):
            result = self.context.dispatch("runs.show", run_id=target[len(RUN) :], check=False)
            if not result.ok:
                return "run", None, "", "missing"
            report = result.report
            return "run", None, str(report["operation"]), str(report["status"])
        if levels.unread(target):
            return "-", None, "", UNREAD
        found = levels.find(target)
        if found is None:
            return "-", None, "", "missing"
        return found.row.type, found.row.kind, found.name, found.row.status


def check_depth(depth: int) -> None:
    """INVALID_PARAMS for a depth outside 1 to `DEPTH_MAX`."""
    if not 1 <= depth <= DEPTH_MAX:
        raise fields.invalid(f"`depth` is not 1-{DEPTH_MAX}", f"Pass --depth 1 to {DEPTH_MAX}.")


@dataclass(frozen=True)
class Seen:
    """A link as a call sees it from one of its ends: the arrow (`->` from that end, `<-` to
    it), the link, its other end as the call's level names it, and whether personal's catalog
    keeps it, read from a tenant."""

    arrow: str
    link: LinkRow
    other: str
    personal: bool = False

    @property
    def ref(self) -> str:
        """The link's id as the call's level names it: `personal:<id>` for one of personal's
        from a tenant (read-only there), so what a report shows can be passed back."""
        return link_ref(self.link, self.personal)


def link_ref(link: LinkRow, personal: bool) -> str:
    return f"{PREFIX}{link.id}" if personal else link.id


def links_of(levels: Levels, ref: str, direction: str) -> list[Seen]:
    """Each link of artifact `ref` (an id, or `personal:<id>` from a tenant), as seen from
    it."""
    at = levels.where(ref)
    if at.catalog is None:
        return []
    cat, mine = at.catalog, at.personal
    found: list[Seen] = []
    if direction in ("out", "both"):
        found += [Seen("->", x, as_seen(x.target, mine), mine) for x in cat.links_from(at.key)]
    if direction in ("in", "both"):
        found += [Seen("<-", x, as_seen(x.source_id, mine), mine) for x in cat.links_to(at.key)]
        if mine and levels.own is not None:  # the tenant's own links to it
            found += [Seen("<-", x, x.source_id) for x in levels.own.links_to(ref)]
    return found


def link_count(levels: Levels, ref: str) -> int:
    """How many `links_of` gives in both directions, with none of them read."""
    at = levels.where(ref)
    assert at.catalog is not None  # the artifact was read from it
    theirs = levels.own.link_count(ref) if at.personal and levels.own is not None else 0
    return at.catalog.link_count(at.key) + theirs


class Names(Read):
    """The active artifacts' names, for completion; from a tenant, personal's as
    personal:NAME too."""

    name = "artifacts.names"
    params_cls = NoParams
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: NoParams, r: Request) -> Report:
        found = [
            Found(row, personal=at.personal)
            for at in levels.readable()
            for row in at.catalog.active()
        ]
        once = dict.fromkeys((f.name, f.row.type) for f in found)  # some types share names
        return {"artifacts": [{"name": name, "type": type_} for name, type_ in once]}


class Named(Read):
    """What each artifact of a run is called, by its id as run history keeps it: a screen
    shows names and opens them, and history has the ids only. One that is gone keeps its id
    alone; from a tenant, personal's is `read_only`."""

    name = "artifacts.named"
    params_cls = NamedParams
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: NamedParams, r: Request) -> Report:
        if len(p.ids) > NAMED_MAX:
            raise fields.invalid(
                f"`ids` holds {len(p.ids):,} ids", f"Pass at most {NAMED_MAX:,} at once."
            )
        return {"artifacts": [self.named(levels, aid) for aid in p.ids]}

    @staticmethod
    def named(levels: Levels, artifact_id: str) -> Report:
        found = levels.touched(artifact_id)
        if found is None:
            none = dict.fromkeys(("type", "name", "kind", "read_only"))
            return {"id": artifact_id, "status": "missing", **none}
        return {**found.shown(), "read_only": found.personal}


class Types(Read):
    """List the artifact types each module registers."""

    name = "artifacts.types"
    params_cls = NoParams
    recorded = False

    def run(self, levels: Levels, p: NoParams, r: Request) -> Report:
        return {
            "types": [
                {"type": t, "module": m.name}
                for m in self.context.dispatcher.modules()
                for t in m.artifact_types
            ]
        }


HANDLERS = (Get, Find, Counts, Recent, Related, Names, Named, Types)
