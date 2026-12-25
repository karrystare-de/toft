# 58: The editor's full QoL

**What to build:** The document editor gets the comforts of a modern notes app, all in v1.
Text shows formatted as the owner types while the line under the cursor shows its Markdown,
and the stored Markdown stays exactly what was typed. Writing, linking, finding and the
templates' daily-use helpers listed in the design's "The editor" all work on the Document page
(screen 10) and on document lists.

**Blocked by:** 51 Documents, 52 Document search and mentions, 54 The knowledge graph, 57 Tasks,
111 The Knowledge home and the document page, 113 One set of keys, and F1 shows them, 119
Nothing typed is lost: tasks, Ctrl+S and the console's address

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
- [ ] The kind's fields show as a small form at the top of the document, never as raw YAML,
      and changing one is a recorded change.
- [ ] Enter in a checklist, a list or a quote starts the next line of it, and ends it on an
      empty one; one key, or a click on the box, ticks a line; Ctrl+B and Ctrl+I make the picked
      words bold and italic. The marks stay in the text as typed.
- [ ] A document opens where the cursor last was in it, today's log at the end of its Log
      section, a new document under its first heading, each with the cursor in the text.
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-25, from the screen review: points 11 and 12 are criteria now. The ticket was split:
  linking is 137, finding and moving around 138, and what a document can do (fill-ins, tasks
  from lines, printing) 139. The design's keys (ticket 113) come first.
