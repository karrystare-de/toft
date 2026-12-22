# 54: The knowledge graph

**What to build:** The owner sees how their work connects. The Knowledge graph (screen 13)
draws every artifact of the level and its links, with documents as circles and other
artifacts as squares, and filters, zoom, highlighting and a view of one artifact's neighbours.
Inside a tenant, personal's artifacts appear too, read-only. Every artifact page also shows a
small local graph of its neighbours. The data comes from `artifacts.graph`, drawn with
Cytoscape.js.

**Blocked by:** 14 Artifact search and the graph operation, 51 Documents, 111 The Knowledge home
and the document page

**Status:** ready-for-agent

**Design:** "The graph", "Personal, tenant and global", "Artifacts (module `artifacts`)",
"Screens", "What it is" (what is recorded)

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [ ] Screen 13 draws every artifact of the current level and the links between them from
      `artifacts.graph`, documents as circles and other artifacts as squares.
- [ ] Filters for level, kind, tag and link type narrow what is drawn, and the owner can zoom
      and highlight an artifact with its links.
- [ ] Choosing an artifact shows a view of its neighbours to a chosen depth, and opening a
      node goes to its artifact page.
- [ ] Inside a tenant, personal's artifacts are drawn too, marked as personal, and open
      read-only. A personal session's graph holds no tenant artifact.
- [ ] At the global level the graph is not offered, because global has no knowledge base and
      no graph.
- [ ] Every artifact page (the Document page and the generic artifact page included) shows a
      local graph of the artifact's neighbours, built from the same shared part.
- [ ] Loading, filtering and zooming the graph record no run.
- [ ] A level with no artifacts shows an empty state that says what to do next.
- [ ] Matches the approved mockup (the existing mockup for screen 13).
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).
