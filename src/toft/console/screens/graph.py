"""Screen 13, the knowledge graph, and the graph of its neighbours on each artifact's page: both ask
`artifacts.graph`, with how many of each kind, tag, level and type of link there are."""

from __future__ import annotations

from toft.console.screens.base import Asked, Report, Route, limit_of

NODES = 500  # artifacts in one picture: what the page places and draws without a wait
LINKS = 4000  # links between them in one picture
CUT = ("GRAPH_CUT", "GRAPH_LINKS_CUT", "GRAPH_RUNS_CUT")


def graph(asked: Asked) -> Report:
    """At most `limit` artifacts and the newest links between them: of the level, or `id` and what
    is near it. The page says itself what was cut: its counts have how many there are, and
    `more_links` is whether two of the artifacts have a link that is left out. A page asks again
    and again: with `unless_state`, the `state` of what it has, it gets none of it while that is
    `unchanged`."""
    fixed = {"counted": True, "limit": min(limit_of(asked), NODES), "link_limit": LINKS}
    said = asked.read("artifacts.graph", **{"unless_state": "", **asked.given, **fixed})
    more_links = any(w.code == "GRAPH_LINKS_CUT" for w in asked.warnings)
    asked.warnings = [w for w in asked.warnings if w.code not in CUT]
    return {**said, "more_links": more_links}


FILTERS = ("kinds", "tags", "level", "link_types", "linked")
ROUTES = (Route("GET", "graph", graph, takes=(*FILTERS, "id", "depth", "limit", "unless_state")),)
