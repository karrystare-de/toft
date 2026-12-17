# 67: Mockups: lakes, queries, pipelines, tools

**What to build:** Clickable mockups of four data screens that have none yet, reviewed and
approved by the owner before their build tickets start: 19 Lakes and the table page, 21
Queries, 22 Pipelines and 26 Tools. They are throwaway (the console is built in Vue), but they
are the reference for the layout and content of these screens, and the design text wins where
the two differ.

**Blocked by:** None (can start immediately)

**Status:** ready-for-human

**Design:** "Screens", "Console QoL", "Security", "Catalogs", "Dataset (`toft-dataset`)",
"query (`toft-query`)", "Pipeline (`toft-pipeline`)", "The toolkit plugin (`toft-toolkit`)",
"Runs (module `runs`)", "Personal, tenant and global"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [ ] Screen 19 Lakes lists the level's lakes (alias, classification, tables) and opens a table
      page with the table's schema (columns and types, version, rows, files, size), stats (the
      per-column summary `dataset.stats` gives: type, nulls, distinct, min, max), note,
      contract (its rules and their levels) and history (version, when, operation, rows added,
      the run that made it).
- [ ] Screen 21 Queries has a library of saved queries (name, engine, description, tags,
      latest revision, search), an editor for a query's SQL with its revisions and a diff
      between any two, and a results grid that shows the first batch of rows and offers the
      next.
- [ ] Screen 22 Pipelines has a list of pipelines (name, latest revision, last run and its
      status), a step diagram drawn from the saved document, and for each run every step's
      rows, timing and findings, with the failed step and its error.
- [ ] Screen 26 Tools lists every operation and every kit, grouped by module, each with a run
      form built from its typed params (defaults, required fields, choices, help) and the
      presets saved for it; a kit without its interface yet is listed with the hint to run it
      standalone.
- [ ] Runs and jobs started from these screens (a query's results, a stats job, a pipeline run
      or dry run, a run form) link to screen 28 Runs and jobs for their status and logs.
- [ ] All four use the console's shared layout and navigation and its shared parts (record
      table, artifact page frame, diagram renderer, run form, diff viewer, data grid, log
      viewer), as the existing mockups for screens 1–5, 9–13 and 16–18 do, with the level
      switcher.
- [ ] They show the console's QoL: Ctrl+K, quick capture, Undo notices, keyboard hints on
      buttons, empty states that say what to do next, and personal's lake tables, queries,
      pipelines and presets read-only inside a tenant, with the `personal:` prefix.
- [ ] No screen shows a secret or a bound value: a profile appears by its name only.
- [ ] The owner approves each screen; any difference from the design text found in review is
      recorded, and the design is fixed where it is the one that is wrong.
- [ ] The mockup link is recorded under a `## Comments` heading in this ticket, and this
      ticket's status is updated (`Status: done`, criteria ticked).
