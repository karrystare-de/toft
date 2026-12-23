# 111: The Knowledge home and the document page

**What to build:** The console's Knowledge home (screen 9) and the Document page and editor
(screen 10), on the operations ticket 51 builds: the owner finds, opens and writes documents in
a CodeMirror 6 editor that saves a draft as they type and keeps a version when they pause.

**Blocked by:** 46 The console, with Runs and jobs, 47 Search and commands, and the Artifacts
screen, 51 Documents

**Status:** claimed

**Design:** "Knowledge base", "Documents", "The editor", "Personal, tenant and global",
"Screens", "Console QoL"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [x] Screen 9 lists the level's documents, with what its mockup offers to find and open them,
      and makes a new one of any kind.
- [x] Screen 10 shows and edits one document in a CodeMirror 6 editor. The stored Markdown is
      exactly what was typed.
- [x] The console autosaves a draft through `docs.draft` every few seconds, and cuts a version
      when the owner pauses for the idle time a `DocsConfig` field sets, when they close the
      document, and when they save a named version. Nothing typed is lost when the page is closed,
      reloaded or loses its server for a while, and two pages open on one document never replace
      each other's text in silence.
- [x] A page makes its `writer` anew each time it is loaded, and keeps it nowhere a copied tab or
      a reload would inherit it: two tabs with one `writer` would replace each other's kept text
      unseen, and a page that kept its own but counted from 1 again would have each draft dropped.
      A save or a draft that is not kept (`TEXT_NOT_KEPT`, `DRAFT_STALE`) is shown, with the text
      still in the editor.
- [x] A text of up to the 10 MB `docs` takes is saved from the page, whatever its characters take as
      JSON. The console refuses a request over 1 MiB today (`Limits.body`): the larger limit is
      only for the operations that carry a document's text.
- [x] The editor loads its text from the document's own answer, never as the console's command form
      or a command line shows it: there `password=...` reads `<redacted>`, and saving that would
      change what was typed.
- [x] The console runs `docs.gc` when it starts, so the trash of personal and of each tenant that
      is not archived is emptied in time without the owner asking; one that fails stops nothing
      and is told.
- [x] Any two versions can be compared in the console's diff viewer, showing only the lines that
      changed.
- [x] A document can be deleted, restored from the trash, archived and given another kind, and a
      kind's own fields are a small form, never raw YAML.
- [x] Inside a tenant, personal's documents open read-only. On an archived tenant nothing can be
      changed, and reading still works.
- [x] Both screens work only through dispatches; loading them and autosaving record no run, and
      the knowledge base is not offered at the global level.
- [x] Text in a document (HTML, scripts, links) is never run by the page, and no address, browser
      storage or history holds a document's text.
- [x] Matches the approved mockups (the existing mockups for screens 9 and 10).
- [x] The console's docs, the help text and this ticket's status are updated (`Status: done`,
      criteria ticked).

## Comments

- 2026-12-23: split from ticket 51, which keeps the plugin. The criteria moved here as they were;
  the ones on lost text, on two pages at once and on a document's own HTML say what "autosaved"
  and "exactly what was typed" ask of a page.
- 2026-12-23: added from the review of ticket 51 (PR 87): who a page's `writer` is, the size of a
  request, where the editor's text comes from, and running `docs.gc`, which the design gives this
  ticket.
- 2026-12-23: built. Settled on the way: a text that another one came before is a version named
  `Kept aside`, and its writer says which goes on; a page that closes asks to stay while a text is not
  kept; the editor is a shadow tree, so the content security policy stays as it is. What the mockups
  show of tickets 52, 53, 54, 58, 61, 62 and 64 is theirs to add: `openEditor`'s list of extensions,
  and the tabs of the page's side panel. The console's README says what of a text can't be kept.
- 2026-12-23: from the review. The console keeps what a closed page sent until it can be written, and
  says so when it can't; a text kept aside is one change of the document (`docs.save` with `aside`);
  only who writes is told of another's text. A document's page is in parts now: `acts.ts` has what is
  done with a document, `MoreMenu.vue` the menu, `TrashNote.vue` and `SaveVersion.vue` theirs.
