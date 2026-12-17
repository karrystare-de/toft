# 51: Documents

**What to build:** The owner writes documents in toft instead of in loose files. A new
document starts as a note, or as any other kind from that kind's template, and its Markdown
lives in the `docs` catalog, one row per version, readable with any SQLite tool (ADR 0003).
While the owner types, a draft is autosaved; a version is kept when they pause or close the
document, or when they name one, and any two versions can be compared. Deleting moves a
document to a trash it can be restored from for 30 days, and archiving hides it. The console
gets the Knowledge home (screen 9) and the Document page and editor (screen 10), with a
CodeMirror 6 editor.

**Blocked by:** 13 Artifacts, 46 The console, with Runs and jobs

**Status:** ready-for-agent

**Design:** "Knowledge base", "Documents", "The editor", "Artifacts (module `artifacts`)",
"The plugins at a glance", "What runs where", "Personal, tenant and global", "Screens",
"Doctor"

**Port from:** Nothing: new in toft. The plugin's shape follows debox `plugins/README.md` and
`plugins/files/` at 1291f13.

## Acceptance criteria

- [ ] The `toft-docs` plugin exists: its `MODULE` keeps `DocsCatalog` and registers the
      `document` artifact type, every handler runs in main, its light part imports with only
      `toft` installed, it is in the `main` extra and `FIRST_PARTY`, and `toft docs --help`
      lists its operations.
- [ ] Creating a document with only a title makes a note from the note template: a
      `document` artifact owned by `docs`, whose text is the first version row in the `docs`
      catalog.
- [ ] Each kind (note, daily log, concept, article, idea, problem, research, design, decision,
      pattern, runbook, case study, meeting notes, reference, snippet) can be given at creation
      or later, starts from its template's sections and has its own fields (a decision's
      status, an idea's stage). An unknown kind is refused with a hint that lists the kinds and
      names the closest one.
- [ ] `docs.draft` updates the document's one draft row in place and adds no run to run
      history. The console autosaves through it every few seconds.
- [ ] A version is cut when the owner pauses for the idle time a `DocsConfig` field sets, when
      they close the document, and when they save a named version. Each cut is a recorded run,
      and the stored Markdown is exactly what was typed.
- [ ] Any two versions of a document can be diffed from the CLI (`--json` too) and in the
      console's diff viewer, showing only the lines that changed.
- [ ] Deleting moves a document to the trash; restoring it within 30 days brings back its text
      and versions, and a restore after 30 days is refused with a hint. Archiving hides a
      document from lists without deleting it, and it can be undone.
- [ ] Adding a Markdown file from outside toft makes a document from a copy of it; the
      original is untouched unless a move was asked for.
- [ ] Levels: from a tenant session, personal's documents can be read, and any write to them
      is refused with `PERSONAL_READ_ONLY` (hint: open a personal session, or promote). A
      personal session sees no tenant's documents. On an archived tenant, creating or
      changing a document is refused with `TENANT_ARCHIVED`, and reading still works.
- [ ] QoL: a missing title is asked for in a terminal, every operation takes `--json`, every
      expected error has a hint, and `@last` names the last document. `toft doctor` runs
      `docs.doctor` with no params, in main and offline, and it finds nothing on a healthy
      level.
- [ ] Screens 9 and 10 work only through dispatches; loading them and autosaving record no
      run, and the knowledge base is not offered at the global level. Matches the approved
      mockups (the existing mockups for screens 9 and 10).
- [ ] The plugin's README (generated part and notes), the help text and this ticket's status
      are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-17, from ticket 10's review: a Markdown file added from outside toft is an
  `OutsidePath` param; add the field to `OUTSIDE_FIELDS` in `scripts/architecture.py`, keyed by
  module, then by params class (ticket 10 keyed it by class, so a field of another class is
  refused), and declare what it reaches in its metadata, `field(metadata={"outside":
  Outside(...)})` (`toft.core.scoped_paths.Outside`: a file to read by default; `folder=True`
  for a folder and what is inside it; `write=True` only if the operation writes or removes it).
  The copy reads it, so it stays `Outside()`.
