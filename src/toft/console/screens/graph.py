"""Screen 13, the knowledge graph, and the graph of its neighbours on each artifact's page: both ask
`artifacts.graph`, with how many of each kind, tag, level and type of link there are."""

from __future__ import annotations

from toft.console.screens.base import Asked, Report, Route, limit_of

NODES = 500  # artifacts in one picture: what the page places and draws without a wait
LINKS = 4000  # links in one picture


def graph(asked: Asked) -> Report:
    """At most `limit` artifacts and the links between them: of the level, or `id` and what is near
    it. The page says itself what was cut: its counts have the total, and `more_links`."""
    limit = min(limit_of(asked), NODES)
    said = asked.read("artifacts.graph", **{**asked.given, "counted": True, "limit": limit})
    asked.warnings = [w for w in asked.warnings if w.code != "GRAPH_CUT"]
    return {**said, "links": said["links"][:LINKS], "more_links": len(said["links"]) > LINKS}


FILTERS = ("kinds", "tags", "level", "link_types", "linked")
ROUTES = (Route("GET", "graph", graph, takes=(*FILTERS, "id", "depth", "limit")),)
