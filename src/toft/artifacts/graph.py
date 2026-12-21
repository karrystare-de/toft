"""`artifacts.graph`: the nodes and links the console's graph draws. With a filter, the level's
artifacts and the links between them; with an artifact, its neighbours in both directions to
a depth. From a tenant, personal's artifacts and links are in it too, read-only, named
`personal:<id>`; from personal, no tenant is ever read.

A node is an artifact. A link to a run keeps `run:<run_id>` as its target, and no run
becomes a node; a link whose artifact is gone (doctor lists it) is left out."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from toft.artifacts import fields
from toft.artifacts.base import ID, WARNINGS, Report
from toft.artifacts.catalog import LinkRow
from toft.artifacts.filters import FilterParams, Narrow, known_types
from toft.artifacts.levels import Found, Levels, as_seen, is_run
from toft.artifacts.reads import DEPTH_MAX, Read, check_depth, link_ref, links_of
from toft.contracts import Issue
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
    limit: int = field(default=500, metadata={"help": "At most this many nodes (default 500)."})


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


class Graph(Read):
    """Give the nodes and links of the level, or of one artifact's neighbours to a depth."""

    name = "artifacts.graph"
    params_cls = GraphParams
    tables = {
        "nodes": dict.fromkeys(("id", "type", "kind", "name", "level", "stage", "status"), str),
        "links": dict.fromkeys(("id", "source", "type", "target", "written_by"), str),
    }

    def run(self, levels: Levels, p: GraphParams, r: Request) -> Report:
        check_limit(p.limit)
        if p.id is None and p.depth != 1:
            raise fields.invalid(
                "a depth goes with an artifact, and none is given",
                "Pass the artifact whose neighbours to show: toft artifacts graph ID --depth 2",
            )
        check_depth(p.depth)
        narrow = Narrow.of(p, known_types(self.context.dispatcher), levels.from_tenant)
        if p.id is None:
            nodes, links = self.level(levels, narrow)
        else:
            nodes, links = self.around(levels, levels.resolve(p.id), p.depth, narrow)
        report: Report = {}
        if len(nodes) > p.limit:
            cut = Issue(
                "GRAPH_CUT",
                f"showing {p.limit} of {len(nodes)} artifacts, and the links between them",
                "Narrow it (--type, --tags, --level, --since) or raise --limit.",
            )
            report[WARNINGS] = (cut,)
            nodes = nodes[: p.limit]
        drawn = {n["id"] for n in nodes}
        kept = [x for x in links if x["source"] in drawn and drawn_end(x["target"], drawn)]
        return {"nodes": nodes, "links": kept, **report}

    @staticmethod
    def level(levels: Levels, narrow: Narrow) -> tuple[list[Report], list[Report]]:
        """Every artifact of the level `narrow` keeps (the newest change first), and every
        link the level keeps."""
        nodes: list[Report] = []
        links: list[Report] = []
        for at in levels.readable(narrow.level):
            cat, mine = at.catalog, at.personal
            for row in cat.found(narrow.filter):
                found = Found(row, personal=mine)
                if narrow.keeps(levels, found):
                    nodes.append(node(levels, found))
            for link in cat.every_link():
                ends = as_seen(link.source_id, mine), as_seen(link.target, mine)
                links.append(link_report(link, mine, *ends))
        return nodes, links

    @staticmethod
    def around(
        levels: Levels, start: Found, depth: int, narrow: Narrow
    ) -> tuple[list[Report], list[Report]]:
        """`start` and the artifacts its links reach both ways within `depth` steps that
        `narrow` keeps (`start` always), the links walked, and the links between the
        artifacts reached last (a step further would reach no one new)."""
        reached: dict[str, Found] = {start.ref: start}
        links: dict[str, Report] = {}
        frontier = [start.ref]
        for step in range(depth + 1):
            following: list[str] = []
            for ref in frontier:
                for seen in links_of(levels, ref, "both"):
                    other = seen.other
                    ends = (ref, other) if seen.arrow == "->" else (other, ref)
                    if other not in reached and step == depth:
                        continue  # beyond the depth: only links between those reached
                    if not is_run(other) and other not in reached:
                        found = levels.find(other)
                        if found is None:
                            continue  # a broken link: nothing to draw it to
                        reached[other] = found
                        following.append(other)
                    shown = link_report(seen.link, seen.personal, *ends)
                    links.setdefault(shown["id"], shown)
            frontier = following
        kept = Graph.kept(levels, [f for ref, f in reached.items() if ref != start.ref], narrow)
        nodes = [node(levels, f) for f in reached.values() if f is start or f.ref in kept]
        return nodes, list(links.values())

    @staticmethod
    def kept(levels: Levels, found: list[Found], narrow: Narrow) -> set[str]:
        """The references of the artifacts in `found` that `narrow` keeps: its filter asked of
        each one's catalog, then the rest of it."""
        kept: set[str] = set()
        for personal in (False, True):
            mine = [f for f in found if f.personal is personal]
            at = levels.where(PREFIX if personal else "")
            if not mine or at.catalog is None:
                continue
            rows = at.catalog.found(replace(narrow.filter, ids=tuple(f.row.id for f in mine)))
            passed = (Found(row, personal=personal) for row in rows)
            kept |= {f.ref for f in passed if narrow.keeps(levels, f)}
        return kept


def drawn_end(target: str, drawn: set[str]) -> bool:
    """Whether a link's target is drawn: a node, or a run (kept as the link's target)."""
    return target in drawn or is_run(target)


HANDLERS = (Graph,)
