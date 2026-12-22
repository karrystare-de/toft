# 111: The Knowledge home and the document page

**What to build:** The console's Knowledge home (screen 9) and the Document page and editor
(screen 10), on the operations ticket 51 builds: the owner finds, opens and writes documents in
a CodeMirror 6 editor that saves a draft as they type and keeps a version when they pause.

**Blocked by:** 46 The console, with Runs and jobs, 47 Search and commands, and the Artifacts
screen, 51 Documents

**Status:** ready-for-agent

**Design:** "Knowledge base", "Documents", "The editor", "Personal, tenant and global",
"Screens", "Console QoL"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [ ] Screen 9 lists the level's documents, with what its mockup offers to find and open them,
      and makes a new one of any kind.
- [ ] Screen 10 shows and edits one document in a CodeMirror 6 editor. The stored Markdown is
      exactly what was typed.
- [ ] The console autosaves a draft through `docs.draft` every few seconds, and cuts a version
      when the owner pauses for the idle time a `DocsConfig` field sets, when they close the
      document, and when they save a named version. Nothing typed is lost when the page is closed,
      reloaded or loses its server for a while, and two pages open on one document never replace
      each other's text in silence.
- [ ] Any two versions can be compared in the console's diff viewer, showing only the lines that
      changed.
- [ ] A document can be deleted, restored from the trash, archived and given another kind, and a
      kind's own fields are a small form, never raw YAML.
- [ ] Inside a tenant, personal's documents open read-only. On an archived tenant nothing can be
      changed, and reading still works.
- [ ] Both screens work only through dispatches; loading them and autosaving record no run, and
      the knowledge base is not offered at the global level.
- [ ] Text in a document (HTML, scripts, links) is never run by the page, and no address, browser
      storage or history holds a document's text.
- [ ] Matches the approved mockups (the existing mockups for screens 9 and 10).
- [ ] The console's docs, the help text and this ticket's status are updated (`Status: done`,
      criteria ticked).

## Comments

- 2026-12-23: split from ticket 51, which keeps the plugin. The criteria moved here as they were;
  the ones on lost text, on two pages at once and on a document's own HTML say what "autosaved"
  and "exactly what was typed" ask of a page.
