"""`artifacts.graph`: the nodes and links the console's graph draws. With a filter, the level's
artifacts and the links between them; with an artifact, its neighbours in both directions to
a depth. From a tenant, personal's artifacts and links are in it too, read-only, named
`personal:<id>`; from personal, no tenant is ever read.

A node is an artifact. A link to a run keeps `run:<run_id>` as its target, and no run
becomes a node; a link whose artifact is gone (doctor lists it) is left out, and so is what is in
the trash, with its links."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field, replace
from typing import NamedTuple

from toft.artifacts import fields
from toft.artifacts.base import ID, WARNINGS, Report
from toft.artifacts.catalog import LINK_TYPES, Filter, NodeRow
from toft.artifacts.filters import FilterParams, Narrow, known_types
from toft.artifacts.levels import Found, Levels, Where, as_seen, is_run
from toft.artifacts.reads import (
    DEPTH_MAX,
    TAGS_MAX,
    NoParams,
    Read,
    above,
    check_depth,
    link_ref,
    most,
)
from toft.contracts import Issue
from toft.core.errors import did_you_mean
from toft.core.ids import is_id
from toft.core.personal import PREFIX
from toft.core.search import check_limit
from toft.dispatch import Level, Request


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
    unless_state: str | None = field(
        default=None,
        metadata={
            "help": "The state of the answer you have (empty: none yet): the nodes and links are "
            "left out while they would be the same (for a page or script that asks again)."
        },
    )


class Node(NamedTuple):
    """An artifact of a graph: its id and its name as the call's level says them (`personal:`
    before each of personal's from a tenant), its level, and its row."""

    ref: str
    name: str
    level: Level
    row: NodeRow

    @property
    def called(self) -> str:
        """What `--kinds` finds it by: its kind, or its type when it has none."""
        return self.row.kind or self.row.type

    def report(self) -> Report:
        row = self.row
        return {
            "id": self.ref,
            "type": row.type,
            "kind": row.kind,
            "name": self.name,
            "level": self.level,
            "stage": row.stage,
            "status": row.status,
            "tags": list(row.tags),
        }


class Ends(NamedTuple):
    """What a link says, with its ends as the call's level names them: enough to count it."""

    source: str
    type: str
    target: str


class Link(NamedTuple):
    """A link with its ends as the call's level names them; one that personal's catalog keeps,
    read from a tenant, has `personal:` before its id too."""

    id: str
    source: str
    type: str
    target: str
    written_by: str

    @property
    def made(self) -> str:
        """When it was made, to compare: its id says it, and `personal:` before that does not."""
        return self.id.removeprefix(PREFIX)


DRAWN = Filter(status=None, trash=False)  # what may be in a graph, and lead on to others


class Drawn:
    """What a graph reads: the nodes and the links of each catalog the call reads (of the level
    `only`, or of each)."""

    def __init__(self, levels: Levels, only: Level | None = None) -> None:
        self.levels = levels
        self.places = levels.readable(only)

    def nodes(self, f: Filter, refs: Collection[str] | None = None) -> list[Node]:
        """The artifacts `f` narrows to (of `refs`, when they are given), the newest change
        first."""
        found: list[Node] = []
        for at in self.places:
            mine = f if refs is None else replace(f, ids=tuple(_keys(at, refs)))
            found += [self.node(row, at.personal) for row in at.catalog.nodes(mine)]
        return sorted(found, key=lambda n: n.row.updated_at, reverse=True)

    def node(self, row: NodeRow, personal: bool) -> Node:
        prefix = PREFIX if personal else ""
        level: Level = "personal" if personal or not self.levels.from_tenant else "tenant"
        return Node(prefix + row.id, prefix + row.name, level, row)

    def ends(self) -> list[Ends]:
        """Every link, for its ends and its type."""
        found: list[Ends] = []
        for at in self.places:
            if at.personal:
                found += [
                    Ends(as_seen(source, True), type_, as_seen(target, True))
                    for source, type_, target in at.catalog.every_end()
                ]
            else:
                found += map(Ends._make, at.catalog.every_end())
        return found

    def links(self, refs: Collection[str], *, both: bool = False) -> list[Link]:
        """The links from these artifacts; `both`: and those to them, whichever level keeps them."""
        found: dict[str, Link] = {}
        for at in self.places:
            keys = _keys(at, refs)
            # a tenant's own catalog keeps its links to personal's by the name it has for them
            targets = () if not both else keys if at.personal else refs
            for x in at.catalog.links_at(keys, targets):
                link = Link(x.id, x.source_id, x.type, x.target, x.written_by)
                if at.personal:
                    link = link._replace(
                        id=link_ref(x, True),
                        source=as_seen(x.source_id, True),
                        target=as_seen(x.target, True),
                    )
                found[link.id] = link
        return list(found.values())

    def version(self) -> list[str]:
        """Another one after each change to what a graph may show."""
        return [at.catalog.version() for at in self.places]


def _keys(at: Where, refs: Iterable[str]) -> list[str]:
    """Those of `refs` that `at` holds, by their ids there."""
    if at.personal:
        return [ref.removeprefix(PREFIX) for ref in refs if ref.startswith(PREFIX)]
    return [ref for ref in refs if not ref.startswith(PREFIX)]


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

    def keeps(self, one: Node) -> bool:
        return self.kinds is None or fields.name_key(one.called) in self.kinds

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
        narrow = replace(narrow, filter=replace(narrow.filter, trash=DRAWN.trash))
        picked = Picked.of(p)
        asked = None if p.id is None else levels.resolve(p.id)
        # near one, and to count what the other level has, each level is read
        level = Drawn(levels, narrow.level if asked is None and not p.counted else None)
        state: Report = {}
        if p.unless_state is not None:
            # before anything else is read: a change meanwhile makes it an older one
            now = state_of(level, replace(p, unless_state=None), narrow.filter, asked)
            state = {"state": now, "unchanged": now == p.unless_state}
            if state["unchanged"]:
                return {"nodes": [], "links": [], **state}
        start: Node | None = None
        near: list[Link] | None = None
        types: Counter[str] | None = None
        links: Sequence[Ends | Link]
        if asked is None:
            found = level.nodes(narrow.filter)
            links = level.ends() if p.counted or p.linked else []
        else:
            row = NodeRow(*(getattr(asked.row, name) for name in NodeRow._fields))
            start = level.node(row, asked.personal)
            around, near = self.around(level, start, p.depth)
            links = near
            passing = {start.ref, *around}
            if narrow.filter != DRAWN:
                passing = {start.ref, *(n.ref for n in level.nodes(narrow.filter, around))}
            walk = Walk(start.ref, p.depth, between(near, around))
            found = [around[ref] for ref in walk.along(picked.link_types) if ref in passing]
            if p.counted:
                shows = {r for r in passing if picked.keeps(around[r])}
                shows = {r for r in shows if narrow.reads(around[r].level)}
                types = walk.leaves(picked.link_types, {start.ref, *shows})
        kept = [n for n in found if n is start or (picked.keeps(n) and narrow.reads(n.level))]
        report: Report = {}
        cuts: list[Issue] = []
        followed = [x for x in links if picked.follows(x.type)] if p.linked else []
        if p.linked:
            kept = joined(kept, followed, start)
        total = len(kept)
        if p.counted:
            shown = {n.ref for n in kept}
            report["counts"] = counts(found, links, narrow, picked, shown, start, types)
        if total > p.limit:
            kept = linked_first(kept, followed, start, p.limit) if p.linked else kept[: p.limit]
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
        drawn = {n.ref for n in kept}
        lines = [
            x for x in (level.links(drawn) if near is None else near) if picked.follows(x.type)
        ]
        # a run is in no picture: its links take no room from those that are
        joins, runs = told_apart(lines, drawn)
        joins, left = newest(joins, p.link_limit, one_each=p.linked)
        if left:
            which = "between these artifacts, the newest"
            which += ", and one of each artifact" if p.linked else ""
            cuts.append(links_cut("GRAPH_LINKS_CUT", len(joins), left, which))
        runs, left = newest(runs, p.link_limit)
        if left:
            cuts.append(links_cut("GRAPH_RUNS_CUT", len(runs), left, "to runs, the newest"))
        return {
            "nodes": [n.report() for n in kept],
            "links": [x._asdict() for x in joins + runs],
            **report,
            **state,
            WARNINGS: cuts,
        }

    @staticmethod
    def around(level: Drawn, start: Node, depth: int) -> tuple[dict[str, Node], list[Link]]:
        """`start` and the artifacts that links of any type lead to both ways within `depth`
        steps, by reference, and every link between them. Each step is one question to a catalog
        for its links and one for its artifacts, however many they are."""
        reached = {start.ref: start}
        links: dict[str, Link] = {}
        step: Collection[str] = [start.ref]
        for _ in range(depth):
            seen = level.links(step, both=True)
            links |= {x.id: x for x in seen}
            ends = {end for x in seen for end in (x.source, x.target)} - reached.keys()
            found = level.nodes(DRAWN, ends)  # none for a run or a broken link
            step = [n.ref for n in found]
            reached |= {n.ref: n for n in found}
        # the others were read with the end that is nearer
        links |= {x.id: x for x in level.links(step)}
        return reached, list(links.values())


def state_of(level: Drawn, p: GraphParams, f: Filter, asked: Found | None) -> str:
    """What an answer goes by: the question (`f` with its times, which an age moves), and the
    version of each catalog it reads."""
    what = (p, f, asked and asked.ref, level.version())
    return hashlib.sha256(repr(what).encode()).hexdigest()


class Walk:
    """Where the links between the artifacts near one, `start`, lead to from it."""

    def __init__(self, start: str, depth: int, links: list[Link]) -> None:
        self.start, self.depth, self.links = start, depth, links
        self.of: dict[str, list[tuple[str, str, str]]] = {}  # an artifact's: made, type, other end
        for x in links:
            for one, other in ((x.source, x.target), (x.target, x.source)):
                self.of.setdefault(one, []).append((x.made, x.type, other))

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
        for type_ in {x.type for x in self.links}:
            there = {ref for ref in self.along({type_, *(ticked or ())}) if ref in shows}
            found[type_] = sum(x.type == type_ for x in between(self.links, there))
        return found


def between[L: (Ends, Link)](links: Iterable[L], drawn: Collection[str]) -> list[L]:
    """The links with an artifact of `drawn` at both ends: none to a run."""
    return [x for x in links if x.source in drawn and x.target in drawn]


def told_apart[L: (Ends, Link)](
    links: Iterable[L], drawn: Collection[str]
) -> tuple[list[L], list[L]]:
    """The links `between` these artifacts, and those from one of them to a run, which stays the
    link's target."""
    joins: list[L] = []
    runs: list[L] = []
    for x in links:
        if x.source in drawn:
            if x.target in drawn:
                joins.append(x)
            elif is_run(x.target):
                runs.append(x)
    return joins, runs


def newest(links: list[Link], limit: int, *, one_each: bool = False) -> tuple[list[Link], int]:
    """At most `limit` of `links`, the newest first, and how many that leaves out. `one_each`:
    the newest one of each artifact goes before any other."""
    found = sorted(links, key=lambda x: x.made, reverse=True)
    left = max(len(found) - limit, 0)
    if left and one_each:
        seen: set[str] = set()
        rest: list[Link] = []
        first: list[Link] = []
        for x in found:
            ends = {x.source, x.target}
            (rest if ends <= seen or len(ends) == 1 else first).append(x)
            seen |= ends if len(ends) == 2 else set()
        found = sorted([*first, *rest][:limit], key=lambda x: x.made, reverse=True)
    return found[:limit], left


def links_cut(code: str, shown: int, left: int, which: str) -> Issue:
    return Issue(
        code,
        f"showing {shown} of {shown + left} links {which}",
        "Narrow it (--link-types, --kinds, --tags) or raise --link-limit.",
    )


def joins_of(links: Iterable[Ends], drawn: Collection[str]) -> dict[str, set[str]]:
    """Those of `drawn` that a link joins to another of them, each with who it is joined to."""
    found: dict[str, set[str]] = {}
    for x in between(links, drawn):
        if x.source != x.target:
            found.setdefault(x.source, set()).add(x.target)
            found.setdefault(x.target, set()).add(x.source)
    return found


def joined(found: list[Node], links: Iterable[Ends], start: Node | None) -> list[Node]:
    """Those of `found` that one of `links` joins to another of them, and `start`."""
    joins = joins_of(links, {f.ref for f in found})
    return [f for f in found if f is start or f.ref in joins]


def linked_first(
    found: list[Node], links: Iterable[Ends], start: Node | None, limit: int
) -> list[Node]:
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
    found: list[Node],
    links: Sequence[Ends],
    narrow: Narrow,
    picked: Picked,
    shown: Collection[str],
    start: Node | None,
    types: Counter[str] | None,
) -> list[Report]:
    """How many artifacts each level, kind, type (of those with no kind) and tag has, and how many
    links each type of link: of each filter, with every other one but `linked` as it is given, so
    what picking another of its values would show. The `total`, the `links` between them and their
    links to `runs` are of those `shown`: what all the filters keep, before a limit cuts. Near one
    artifact, picking a type of link changes who is there: `types` is what each leaves then."""
    by = {name: Counter[str]() for name in ("level", "kind", "type", "tag", "link_type")}
    kept = set() if start is None else {start.ref}  # it is there whatever the filters are
    for one in found:
        in_level, in_kind = narrow.reads(one.level), picked.keeps(one)
        if in_kind:
            by["level"][one.level] += 1
        if in_level:
            by["kind" if one.row.kind else "type"][one.called] += 1
        if in_level and in_kind:
            kept.add(one.ref)
            by["tag"].update({tag for each in one.row.tags for tag in above(each)})
    by["link_type"] = Counter(x.type for x in between(links, kept)) if types is None else types
    joins, runs = told_apart((x for x in links if picked.follows(x.type)), shown)
    return [
        {"filter": "total", "value": None, "count": len(shown)},
        {"filter": "links", "value": None, "count": len(joins)},
        {"filter": "runs", "value": None, "count": len(runs)},
        *(
            {"filter": name, "value": value, "count": n}
            for name, counted in by.items()
            for value, n in most(counted, TAGS_MAX if name == "tag" else None)
        ),
    ]


class GraphFilters(Read):
    """What `--kinds`, `--link-types` and `--tags` take, for completion: what each artifact the call
    reads is called, the types there are of a link, and each tag that somebody gave an artifact,
    with those it is nested in: none of toft's own (`lake-<id>`, `trash-<id>`)."""

    name = "artifacts.graph_filters"
    params_cls = NoParams
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: NoParams, r: Request) -> Report:
        kinds = {kind for at in levels.readable() for kind in at.catalog.kinds()}
        used = {
            part
            for at in levels.readable()
            for tags, _ in at.catalog.tagged(Filter(status=None))
            for tag in tags
            if not is_id(tag.rpartition("-")[2])
            for part in above(tag)
        }
        return {
            "kinds": [{"kind": one} for one in sorted(kinds)],
            "link_types": [{"type": one} for one in LINK_TYPES],
            "tags": [{"tag": one} for one in sorted(used)],
        }


HANDLERS = (Graph, GraphFilters)
