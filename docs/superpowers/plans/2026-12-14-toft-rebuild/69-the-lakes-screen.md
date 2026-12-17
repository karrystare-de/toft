# 69: The Lakes screen

**What to build:** The owner sees what data they hold on the console's Lakes screen (screen
19): every lake of the level with its tables, and a table page with the table's schema, stats,
note, contract and history. The note and the contract can be edited there, and stats are
computed on request as a job. Every read and change is a dispatch of dataset and storage
operations that already exist.

**Blocked by:** 34 Notes, contracts and the dataset doctor, 46 The console, with Runs and jobs, 67
Mockups: lakes, queries, pipelines, tools

**Status:** ready-for-agent

**Design:** "Dataset (`toft-dataset`)", "Config, catalog and lakes", "In main", "In a
runtime", "Stats, check and reconcile", "Contracts", "Lakes", "What it is", "Screens",
"Console QoL", "Personal, tenant and global"

**Port from:** Nothing: new in toft. The operations it shows are debox `plugins/dataset/` at
1291f13, ported by tickets 31–34.

## Acceptance criteria

- [ ] The Lakes list shows each lake of the current level (alias, classification) with its
      tables from `dataset.tables`, each linked to its `lake_table` artifact; with no lake, the
      empty state says how to make one with `toft storage create`.
- [ ] The table page's schema shows what `dataset.show` reports: version, rows, files, bytes,
      columns (name and type) and level. It never shows a file's minimum or maximum values.
- [ ] Stats start `dataset.stats` as a recorded job, with its live log while it runs, and show
      the per-column summary (type, nulls, distinct, min, max) when it ends.
- [ ] The note shows the table's note and saves an edit through `dataset.annotate`, as a
      recorded run with an Undo notice.
- [ ] The contract shows the table's rules with their levels, and sets or clears them through
      `dataset.contract`; a refused contract (a bad rule, an unknown target table) shows the
      error's message and hint, and nothing changes.
- [ ] History lists `dataset.history` (version, when, operation, rows added, run id), newest
      first, never an operation's parameters, and each run id opens that run on screen 28.
- [ ] Loading the list and a table page records no run; only edits and jobs are runs.
- [ ] From a tenant session, personal's lake tables are listed read-only with the `personal:`
      prefix: their pages show, and no edit is offered (a dispatched one is
      `PERSONAL_READ_ONLY`).
- [ ] A table that is gone (dropped meanwhile) shows its error's hint instead of a broken page.
- [ ] Matches the approved mockup (ticket 67).
- [ ] The console's README and this ticket's status are updated (`Status: done`, criteria ticked).
