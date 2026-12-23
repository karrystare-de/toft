# 58: The editor's full QoL

**What to build:** The document editor gets the comforts of a modern notes app, all in v1.
Text shows formatted as the owner types while the line under the cursor shows its Markdown,
and the stored Markdown stays exactly what was typed. Writing, linking, finding and the
templates' daily-use helpers listed in the design's "The editor" all work on the Document page
(screen 10) and on document lists.

**Blocked by:** 51 Documents, 52 Document search and mentions, 54 The knowledge graph, 57 Tasks,
111 The Knowledge home and the document page

**Status:** ready-for-agent

**Design:** "The editor", "Documents", "Console QoL", "Artifacts (module `artifacts`)"
(saved views, tags)

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [ ] Live preview: text shows formatted as it is typed and the line under the cursor shows
      its Markdown. A front-end test types a document and finds the stored Markdown identical
      to what was typed, so a diff of two versions shows only real changes.
- [ ] The `/` menu inserts a heading, a table, a checklist, code, a Mermaid diagram, a
      callout, a file and a link. Code blocks are highlighted and have a copy button, Mermaid
      is drawn live, and the browser marks misspelt words.
- [ ] Tables: Tab moves between cells, rows and columns can be added, and a range pasted from
      Excel becomes a Markdown table.
- [ ] `[[` suggests every artifact by name (personal's with the `personal:` prefix inside a
      tenant) and offers to create a new document when nothing matches. Suggestions record no
      run.
- [ ] The kind's fields show as a small form at the top of the document, never as raw YAML,
      and changing one is a recorded change.
- [ ] Linking: backlinks each show the sentence around the link; unlinked mentions (this
      document's name in plain text elsewhere) can be linked in one click; links show a
      preview on hover; a list of broken links offers suggested fixes; the side panel shows a
      local graph.
- [ ] Finding and moving around: Ctrl+K, recent and pinned documents, tabs, two documents side
      by side, back and forward, saved views, an outline beside long documents, and focus
      mode.
- [ ] Nested tags (`oracle/performance`) are suggested as the owner types. Lists offer bulk
      tag, change kind and archive; each takes `dry_run=True`, which lists what would change,
      and the change shows a notice with Undo.
- [ ] A new document fills its template's fill-ins (date, title, initiative). "Add missing
      sections" brings an older document up to its kind's template without changing its
      existing text, and its dry run lists the sections it would add.
- [ ] A checklist line becomes a real task, linked both ways, only when the owner asks; saving
      a document never makes a task.
- [ ] Any document can be printed (and so saved as PDF), and a link to it copied. Matches the
      approved mockup (the existing mockup for screen 10).
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).
