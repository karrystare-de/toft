"""`artifacts.graph`: the nodes and links the console's graph draws. With a filter, the level's
artifacts and the links between them; with an artifact, its neighbours in both directions to
a depth. From a tenant, personal's artifacts and links are in it too, read-only, named
`personal:<id>`; from personal, no tenant is ever read.

A node is an artifact. A link to a run keeps `run:<run_id>` as its target, and no run
becomes a node; a link whose artifact is gone (doctor lists it) is left out, and so is what is in
the trash, with its links."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field, replace

from toft.artifacts import fields
from toft.artifacts.base import ID, WARNINGS, Report
from toft.artifacts.catalog import LINK_TYPES, ArtifactRow, LinkRow
from toft.artifacts.filters import FilterParams, Narrow, known_types
from toft.artifacts.levels import Found, Levels, as_seen, is_run
from toft.artifacts.reads import (
    DEPTH_MAX,
    TAGS_MAX,
    NoParams,
    Read,
    above,
    check_depth,
    link_ref,
    links_of,
    most,
)
from toft.contracts import Issue
from toft.core.errors import did_you_mean
from toft.core.personal import PREFIX
from toft.core.search import check_limit
from toft.dispatch import Request


@dataclass(frozen=True, kw_only=True)
class GraphParams(FilterParams):
    id: str | None = field(
        default=None,
        metadata={
            **ID,
            "help": "An artifact: its neighbours instead of the whole level (its id, first "
            "characters, name, personal:NAME or @last).",
        },
    )
    depth: int = field(
        default=1,
        metadata={"help": f"With an artifact: follow links this many steps (1-{DEPTH_MAX})."},
    )
    kinds: list[str] = field(
        default_factory=list,
        metadata={
            "help": "Only these, in any case: a document's kind (design), or the type of an "
            "artifact that has no kind (scope).",
            "complete": "artifact_kind",
        },
    )
    link_types: list[str] = field(
        default_factory=list,
        metadata={
            "help": "Only links of these types (explains), and with an artifact, only the "
            "neighbours they lead to.",
            "complete": "link_type",
        },
    )
    linked: bool = field(
        default=False, metadata={"help": "Only artifacts that a link shown joins to another."}
    )
    counted: bool = field(
        default=False,
        metadata={"help": "How many artifacts and links there are of each filter's values too."},
    )
    limit: int = field(default=500, metadata={"help": "At most this many nodes (default 500)."})
    link_limit: int = field(
        default=4000,
        metadata={
            "help": "At most this many links between them, the newest (default 4000), and as many "
            "to runs."
        },
    )


def node(levels: Levels, found: Found) -> Report:
    row = found.row
    return {
        "id": found.ref,
        "type": row.type,
        "kind": row.kind,
        "name": found.name,
        "level": levels.level_of(found),
        "stage": row.stage,
        "status": row.status,
        "tags": list(row.tags),
    }


def link_report(link: LinkRow, personal: bool, source: str, target: str) -> Report:
    """A link with its ends as the call's level names them; one that personal's catalog
    keeps, read from a tenant (`personal`), has `personal:` before its id too."""
    return {
        "id": link_ref(link, personal),
        "source": source,
        "type": link.type,
        "target": target,
        "written_by": link.written_by,
    }


def called(row: ArtifactRow) -> str:
    """What `--kinds` finds an artifact by: its kind, or its type when it has none."""
    return row.kind or row.type


def in_trash(row: ArtifactRow) -> bool:
    """Archived because what it stands for went to the trash (`Filter.trash`)."""
    return row.archived_because == "gone"


@dataclass(frozen=True)
class Picked:
    """What the graph narrows on besides `Narrow`, checked: the kinds, and the types of link
    (each None: any)."""

    kinds: frozenset[str] | None
    link_types: frozenset[str] | None

    @classmethod
    def of(cls, p: GraphParams) -> Picked:
        """INVALID_PARAMS for a kind off its rules, or a type no link has (with the closest)."""
        kinds = {
            fields.name_key(fields.one_line(one, "kinds", fields.KIND_MAX))
            for one in _split(p.kinds, "--kinds", "design,scope")
        }
        types = _split(p.link_types, "--link-types", "explains,part_of")
        for one in types:
            if one not in LINK_TYPES:
                raise fields.invalid(
                    f"no link has the type {fields.shown(one)}",
                    f"{did_you_mean(one, LINK_TYPES)} Pass --link-types with one or more of: "
                    f"{', '.join(LINK_TYPES)}.".lstrip(),
                )
        return cls(frozenset(kinds) or None, frozenset(types) or None)

    def keeps(self, found: Found) -> bool:
        return self.kinds is None or fields.name_key(called(found.row)) in self.kinds

    def follows(self, link_type: str) -> bool:
        return self.link_types is None or link_type in self.link_types


def _split(given: Iterable[str], flag: str, example: str) -> list[str]:
    """Each value given may hold several, split by commas, as `--tags` takes them; INVALID_PARAMS
    for an empty one."""
    parts = [part.strip() for one in given for part in one.split(",")]
    if not all(parts):
        raise fields.invalid(
            f"a value of {flag} is empty",
            f"Pass {flag} with one or more, split by commas and with none at the end: "
            f"{flag} {example}. Leave it out for any.",
        )
    return parts


class Graph(Read):
    """Give the nodes and links of the level, or of one artifact's neighbours to a depth."""

    name = "artifacts.graph"
    params_cls = GraphParams
    tables = {
        "nodes": dict.fromkeys(("id", "type", "kind", "name", "level", "stage", "status"), str)
        | {"tags": list},
        "links": dict.fromkeys(("id", "source", "type", "target", "written_by"), str),
        "counts": {"filter": str, "value": str, "count": int},
    }

    def run(self, levels: Levels, p: GraphParams, r: Request) -> Report:
        check_limit(p.limit)
        if p.link_limit < 1:
            raise fields.invalid("`link_limit` is below 1", "Pass --link-limit 1 or more.")
        if p.id is None and p.depth != 1:
            raise fields.invalid(
                "a depth goes with an artifact, and none is given",
                "Pass the artifact whose neighbours to show: toft artifacts graph ID --depth 2",
            )
        check_depth(p.depth)
        narrow = Narrow.of(p, known_types(self.context.dispatcher), levels.from_tenant)
        narrow = replace(narrow, filter=replace(narrow.filter, trash=False))
        picked = Picked.of(p)
        start: Found | None = None
        types: Counter[str] | None = None
        if p.id is None:
            # a count of the other level reads it too
            found, links = self.level(levels, narrow, None if p.counted else narrow.level)
        else:
            start = levels.resolve(p.id)
            around, links = self.around(levels, start, p.depth)
            passing = {start.ref, *self.kept(levels, around.values(), narrow)}
            walk = Walk(start.ref, p.depth, between(links, around))
            found = [around[ref] for ref in walk.along(picked.link_types) if ref in passing]
            if p.counted:
                shows = {r for r in passing if picked.keeps(around[r])}
                shows = {r for r in shows if narrow.keeps(levels, around[r])}
                types = walk.leaves(picked.link_types, {start.ref, *shows})
        kept = [f for f in found if f is start or (picked.keeps(f) and narrow.keeps(levels, f))]
        shown = [x for x in links if picked.follows(x["type"])]
        report: Report = {}
        cuts: list[Issue] = []
        if p.linked:
            kept = joined(kept, shown, start)
        total = len(kept)
        if p.counted:
            report["counts"] = counts(levels, found, links, narrow, picked, total, start, types)
        if total > p.limit:
            kept = linked_first(kept, shown, start, p.limit) if p.linked else kept[: p.limit]
            which = "changed last" if start is None else "nearest"
            which += ", each with one it is linked to" if p.linked else ""
            cuts.append(
                Issue(
                    "GRAPH_CUT",
                    f"showing {len(kept)} of {total} artifacts, those {which}, and the links "
                    "between them",
                    "Narrow it (--kinds, --tags, --link-types, --level, --since) or raise --limit.",
                )
            )
        drawn = {f.ref for f in kept}
        # a run is in no picture: its links take no room from those that are
        joins, left = newest(between(shown, drawn), p.link_limit, one_each=p.linked)
        if left:
            which = "between these artifacts, the newest"
            which += ", and one of each artifact" if p.linked else ""
            cuts.append(links_cut("GRAPH_LINKS_CUT", len(joins), left, which))
        runs, left = newest(to_runs(shown, drawn), p.link_limit)
        if left:
            cuts.append(links_cut("GRAPH_RUNS_CUT", len(runs), left, "to runs, the newest"))
        return {
            "nodes": [node(levels, f) for f in kept],
            "links": joins + runs,
            **report,
            WARNINGS: cuts,
        }

    @staticmethod
    def level(levels: Levels, narrow: Narrow, read: str | None) -> tuple[list[Found], list[Report]]:
        """Every artifact `narrow.filter` keeps of the level `read` (None: of each one the call
        reads), the newest change first, and every link they keep."""
        found: list[Found] = []
        links: list[Report] = []
        for at in levels.readable(read):
            cat, mine = at.catalog, at.personal
            found += [Found(row, personal=mine) for row in cat.found(narrow.filter)]
            for link in cat.every_link():
                ends = as_seen(link.source_id, mine), as_seen(link.target, mine)
                links.append(link_report(link, mine, *ends))
        return sorted(found, key=lambda f: f.row.updated_at, reverse=True), links

    @staticmethod
    def around(levels: Levels, start: Found, depth: int) -> tuple[dict[str, Found], list[Report]]:
        """`start` and the artifacts that links of any type lead to both ways within `depth`
        steps, by reference, and every link of each."""
        reached: dict[str, Found] = {start.ref: start}
        links: dict[str, Report] = {}
        frontier = [start.ref]
        for step in range(depth + 1):  # the last step reads only the links between them
            following: list[str] = []
            for ref in frontier:
                for seen in links_of(levels, ref, "both"):
                    other = seen.other
                    ends = (ref, other) if seen.arrow == "->" else (other, ref)
                    links.setdefault(seen.ref, link_report(seen.link, seen.personal, *ends))
                    if step == depth or is_run(other) or other in reached:
                        continue
                    found = levels.find(other)
                    if found is None or in_trash(found.row):
                        continue  # a broken link, or no way through the trash
                    reached[other] = found
                    following.append(other)
            frontier = following
        return reached, list(links.values())

    @staticmethod
    def kept(levels: Levels, found: Collection[Found], narrow: Narrow) -> set[str]:
        """The references of the artifacts in `found` that `narrow.filter`, asked of each one's
        catalog, keeps."""
        kept: set[str] = set()
        for personal in (False, True):
            mine = [f for f in found if f.personal is personal]
            at = levels.where(PREFIX if personal else "")
            if not mine or at.catalog is None:
                continue
            rows = at.catalog.found(replace(narrow.filter, ids=tuple(f.row.id for f in mine)))
            kept |= {Found(row, personal=personal).ref for row in rows}
        return kept


class Walk:
    """Where the links between the artifacts near one, `start`, lead to from it."""

    def __init__(self, start: str, depth: int, links: list[Report]) -> None:
        self.start, self.depth, self.links = start, depth, links
        self.of: dict[str, list[tuple[str, str, str]]] = {}  # an artifact's: made, type, other end
        for x in links:
            for one, other in ((x["source"], x["target"]), (x["target"], x["source"])):
                self.of.setdefault(one, []).append((made(x), x["type"], other))

    def along(self, types: Collection[str] | None) -> list[str]:
        """The artifacts that links of `types` (None: of any) lead to both ways, `start` first:
        the nearest first, and of those as near the ones linked last."""
        there = {self.start: None}
        step = [self.start]
        for _ in range(self.depth):
            last: dict[str, str] = {}
            for ref in step:
                for when, type_, other in self.of.get(ref, ()):
                    if other not in there and (types is None or type_ in types):
                        last[other] = max(when, last.get(other, ""))
            step = sorted(last, key=lambda ref: (last[ref], ref), reverse=True)
            there |= dict.fromkeys(step)
        return list(there)

    def leaves(self, ticked: Collection[str] | None, shows: Collection[str]) -> Counter[str]:
        """How many links of each type there would be with that one picked beside those `ticked`,
        between artifacts of `shows`: 0 for one that leads nowhere from `start`."""
        found = Counter[str]()
        for type_ in {x["type"] for x in self.links}:
            there = {ref for ref in self.along({type_, *(ticked or ())}) if ref in shows}
            found[type_] = sum(x["type"] == type_ for x in between(self.links, there))
        return found


def made(link: Report) -> str:
    """When a link was made, to compare: its id says it, and `personal:` before that does not."""
    return str(link["id"]).removeprefix(PREFIX)


def between(links: Iterable[Report], drawn: Collection[str]) -> list[Report]:
    """The links with an artifact of `drawn` at both ends: none to a run."""
    return [x for x in links if x["source"] in drawn and x["target"] in drawn]


def to_runs(links: Iterable[Report], drawn: Collection[str]) -> list[Report]:
    """The links from an artifact of `drawn` to a run, which stays the link's target."""
    return [x for x in links if x["source"] in drawn and is_run(x["target"])]


def newest(links: list[Report], limit: int, *, one_each: bool = False) -> tuple[list[Report], int]:
    """At most `limit` of `links`, the newest first, and how many that leaves out. `one_each`:
    the newest one of each artifact goes before any other."""
    found = sorted(links, key=made, reverse=True)
    left = max(len(found) - limit, 0)
    if left and one_each:
        seen: set[str] = set()
        rest: list[Report] = []
        first: list[Report] = []
        for x in found:
            ends = {x["source"], x["target"]}
            (rest if ends <= seen or len(ends) == 1 else first).append(x)
            seen |= ends if len(ends) == 2 else set()
        found = sorted([*first, *rest][:limit], key=made, reverse=True)
    return found[:limit], left


def links_cut(code: str, shown: int, left: int, which: str) -> Issue:
    return Issue(
        code,
        f"showing {shown} of {shown + left} links {which}",
        "Narrow it (--link-types, --kinds, --tags) or raise --link-limit.",
    )


def joins_of(links: Iterable[Report], drawn: Collection[str]) -> dict[str, set[str]]:
    """Those of `drawn` that a link joins to another of them, each with who it is joined to."""
    found: dict[str, set[str]] = {}
    for x in between(links, drawn):
        if x["source"] != x["target"]:
            found.setdefault(x["source"], set()).add(x["target"])
            found.setdefault(x["target"], set()).add(x["source"])
    return found


def joined(found: list[Found], links: Iterable[Report], start: Found | None) -> list[Found]:
    """Those of `found` that one of `links` joins to another of them, and `start`."""
    joins = joins_of(links, {f.ref for f in found})
    return [f for f in found if f is start or f.ref in joins]


def linked_first(
    found: list[Found], links: Iterable[Report], start: Found | None, limit: int
) -> list[Found]:
    """At most `limit` of `found` (what `joined` gives), each linked to another of them. In their
    order: one goes in when it is linked to one that is in, or else together with the first of
    those it is linked to, while there is room for two."""
    place = {f.ref: n for n, f in enumerate(found)}
    joins = joins_of(links, place)
    taken = set() if start is None else {start.ref}
    for ref in place:
        if len(taken) >= limit:
            break
        if ref in taken:
            continue
        if not taken.isdisjoint(joins[ref]):
            taken.add(ref)
        elif len(taken) + 2 <= limit:
            taken |= {ref, min(joins[ref], key=place.__getitem__)}
    return [f for f in found if f.ref in taken]


def counts(
    levels: Levels,
    found: list[Found],
    links: list[Report],
    narrow: Narrow,
    picked: Picked,
    total: int,
    start: Found | None,
    types: Counter[str] | None,
) -> list[Report]:
    """How many artifacts each level, kind, type (of those with no kind) and tag has, and how many
    links each type of link: of each filter, with every other one but `linked` as it is given, so
    what picking another of its values would show. `total` artifacts, `links` between them and
    links to `runs` are what all the filters keep, before a limit cuts. Near one artifact, picking a
    type of link changes who is there: `types` is what each leaves then."""
    by = {name: Counter[str]() for name in ("level", "kind", "type", "tag", "link_type")}
    kept = set() if start is None else {start.ref}  # it is there whatever the filters are
    for one in found:
        in_level, in_kind = narrow.keeps(levels, one), picked.keeps(one)
        if in_kind:
            by["level"][levels.level_of(one)] += 1
        if in_level:
            by["kind" if one.row.kind else "type"][called(one.row)] += 1
        if in_level and in_kind:
            kept.add(one.ref)
            by["tag"].update({tag for each in one.row.tags for tag in above(each)})
    joins = between(links, kept)
    by["link_type"] = Counter(x["type"] for x in joins) if types is None else types

    def followed(these: list[Report]) -> int:
        return sum(picked.follows(x["type"]) for x in these)

    return [
        {"filter": "total", "value": None, "count": total},
        {"filter": "links", "value": None, "count": followed(joins)},
        {"filter": "runs", "value": None, "count": followed(to_runs(links, kept))},
        *(
            {"filter": name, "value": value, "count": n}
            for name, counted in by.items()
            for value, n in most(counted, TAGS_MAX if name == "tag" else None)
        ),
    ]


class GraphFilters(Read):
    """What `--kinds` and `--link-types` take, for completion: what each artifact the call reads is
    called, and the types there are of a link."""

    name = "artifacts.graph_filters"
    params_cls = NoParams
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: NoParams, r: Request) -> Report:
        kinds = {kind for at in levels.readable() for kind in at.catalog.kinds()}
        return {
            "kinds": [{"kind": one} for one in sorted(kinds)],
            "link_types": [{"type": one} for one in LINK_TYPES],
        }


HANDLERS = (Graph, GraphFilters)
