"""`artifacts.graph`: the nodes and links the console's graph draws. With a filter, the level's
artifacts and the links between them; with an artifact, its neighbours in both directions to
a depth. From a tenant, personal's artifacts and links are in it too, read-only, named
`personal:<id>`; from personal, no tenant is ever read.

A node is an artifact. A link to a run keeps `run:<run_id>` as its target, and no run
becomes a node; a link whose artifact is gone (doctor lists it) is left out."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.artifacts import fields
from toft.artifacts.base import ID, WARNINGS, Report
from toft.artifacts.catalog import Filter, LinkRow
from toft.artifacts.filters import FilterParams, Narrow, known_types
from toft.artifacts.levels import PREFIX, RUN, Found, Levels, as_seen
from toft.artifacts.reads import Read, edges
from toft.contracts import Issue
from toft.dispatch import Request

DEPTH_MAX = 5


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


def link(x: LinkRow, source: str, target: str) -> Report:
    """A link with its ends as the call's level names them; one that personal's catalog
    keeps, read from a tenant (its source named `personal:`), has `personal:` before its id
    too."""
    return {
        "id": f"{PREFIX}{x.id}" if source != x.source_id else x.id,
        "source": source,
        "type": x.type,
        "target": target,
        "written_by": x.written_by,
    }


class Graph(Read):
    """The nodes and links of the level for a filter, or of an artifact's neighbours to a
    depth; from a tenant, personal's too."""

    name = "artifacts.graph"
    params_cls = GraphParams

    def run(self, levels: Levels, p: GraphParams, r: Request) -> Report:
        if p.limit < 1:
            raise fields.invalid("`limit` is below 1", "Pass --limit 1 or more.")
        if p.id is None and p.depth != 1:
            raise fields.invalid(
                "a depth goes with an artifact, and none is given",
                "Pass the artifact whose neighbours to show: toft artifacts graph ID --depth 2",
            )
        if not 1 <= p.depth <= DEPTH_MAX:
            raise fields.invalid(f"`depth` is not 1-{DEPTH_MAX}", f"Pass --depth 1 to {DEPTH_MAX}.")
        narrow = Narrow.of(p, known_types(self.context.dispatcher))
        if p.id is None:
            nodes, links = self.level(levels, narrow)
        else:
            nodes, links = self.around(levels, levels.resolve(p.id), p.depth, narrow)
        warnings = list(levels.warnings)
        if len(nodes) > p.limit:
            warnings.append(
                Issue(
                    "GRAPH_CUT",
                    f"showing {p.limit} of {len(nodes)} artifacts, and the links between them",
                    "Narrow it (--type, --tags, --level, --since) or raise --limit.",
                )
            )
            nodes = nodes[: p.limit]
        drawn = {n["id"] for n in nodes}
        kept = [x for x in links if x["source"] in drawn and drawn_end(x["target"], drawn)]
        return {"nodes": nodes, "links": kept} | ({WARNINGS: warnings} if warnings else {})

    @staticmethod
    def level(levels: Levels, narrow: Narrow) -> tuple[list[Report], list[Report]]:
        """Every artifact of the level `narrow` keeps (the newest change first), and every
        link the level keeps."""
        nodes: list[Report] = []
        links: list[Report] = []
        for cat, personal in levels.readable(narrow.level):
            for row in cat.found(Filter(status=None)):
                found = Found(row, personal=personal)
                if narrow.keeps(levels, found):
                    nodes.append(node(levels, found))
            for x in cat.every_link():
                links.append(link(x, as_seen(x.source_id, personal), as_seen(x.target, personal)))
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
                for arrow, x, other in edges(levels, ref, "both"):
                    ends = (ref, other) if arrow == "->" else (other, ref)
                    if other not in reached and step == depth:
                        continue  # beyond the depth: only links between those reached
                    if not other.startswith(RUN) and other not in reached:
                        found = levels.find(other)
                        if found is None:
                            continue  # a broken link: nothing to draw it to
                        reached[other] = found
                        following.append(other)
                    shown = link(x, *ends)
                    links.setdefault(shown["id"], shown)
            frontier = following
        nodes = [
            node(levels, found)
            for ref, found in reached.items()
            if ref == start.ref or narrow.keeps(levels, found)
        ]
        return nodes, list(links.values())


def drawn_end(target: str, drawn: set[str]) -> bool:
    """Whether a link's target is drawn: a node, or a run (kept as the link's target)."""
    return target in drawn or target.startswith(RUN)


HANDLERS = (Graph,)
