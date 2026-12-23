# 67: Mockups: lakes, queries, pipelines, tools

**What to build:** Clickable mockups of four data screens that have none yet, reviewed and
approved by the owner before their build tickets start: 19 Lakes and the table page, 21
Queries, 22 Pipelines and 26 Tools. They are throwaway (the console is built in Vue), but they
are the reference for the layout and content of these screens, and the design text wins where
the two differ.

**Blocked by:** None (can start immediately)

**Status:** done

**Design:** "Screens", "Console QoL", "Security", "Catalogs", "Dataset (`toft-dataset`)",
"query (`toft-query`)", "Pipeline (`toft-pipeline`)", "The toolkit plugin (`toft-toolkit`)",
"Runs (module `runs`)", "Personal, tenant and global"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [x] Screen 19 Lakes lists the level's lakes (alias, classification, tables) and opens a table
      page with the table's schema (columns and types, version, rows, files, size), stats (the
      per-column summary `dataset.stats` gives: type, nulls, distinct, min, max), note,
      contract (its rules and their levels) and history (version, when, operation, rows added,
      the run that made it).
- [x] Screen 21 Queries has a library of saved queries (name, engine, description, tags,
      latest revision, search), an editor for a query's SQL with its revisions and a diff
      between any two, and a results grid that shows the first batch of rows and offers the
      next.
- [x] Screen 22 Pipelines has a list of pipelines (name, latest revision, last run and its
      status), a step diagram drawn from the saved document, and for each run every step's
      rows, timing and findings, with the failed step and its error.
- [x] Screen 26 Tools lists every operation and every kit, grouped by module, each with a run
      form built from its typed params (defaults, required fields, choices, help) and the
      presets saved for it; a kit without its interface yet is listed with the hint to run it
      standalone.
- [x] Runs and jobs started from these screens (a query's results, a stats job, a pipeline run
      or dry run, a run form) link to screen 28 Runs and jobs for their status and logs.
- [x] All four use the console's shared layout and navigation and its shared parts (record
      table, artifact page frame, diagram renderer, run form, diff viewer, data grid, log
      viewer), as the existing mockups for screens 1–5, 9–13 and 16–18 do, with the level
      switcher.
- [x] They show the console's QoL: Ctrl+K, quick capture, Undo notices, keyboard hints on
      buttons, empty states that say what to do next, and personal's lake tables, queries,
      pipelines and presets read-only inside a tenant, with the `personal:` prefix.
- [x] No screen shows a secret or a bound value: a profile appears by its name only.
- [x] The owner approves each screen; any difference from the design text found in review is
      recorded, and the design is fixed where it is the one that is wrong.
- [x] The mockup link is recorded under a `## Comments` heading in this ticket, and this
      ticket's status is updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, the owner approved all four screens as published:
  https://claude.ai/artifact/L4j87ijGw5jyedn8m7DC4s (version `1797969166-53a1`; private to the
  owner). One page per screen: `Main` is 22 Pipelines, `Lakes` 19, `Queries` 21 and `Tools` 26.
- **Approved with them:**
  - Edited SQL runs without being saved, and is marked "edited, not saved".
  - An operation of tier S2 (`runtimes.remove`, `storage.command`) asks twice in the console;
    any other that asks, once. The design says so now ("Console QoL").
  - A pipeline whose last run failed stands in a banner above the list. Dry runs are listed among
    the runs, marked as such.
  - A lake's table has a tab with its rows.
  - Tools shows a call's result under its form, with a link to its run. Kits that run only on
    their own come last, in one group.
- **Where the mockups and the design differ, or the design is silent.** The design wins:
  - Run history keeps no rows, so the rows that broke a rule are gone after the run. The Pipelines
    page offers a larger dry run instead.
  - A preset never keeps a bound value, so a preset of a query with a bind asks for it. The
    Artifacts page approved in ticket 45 says that everything is saved: that sentence is wrong.
  - A revision holds no reason for its change, and a pipeline's variables have no date type.
  - Ticket 45's Storage page shows none of personal's lakes. These pages show two, read-only.
- **What these screens need that no operation gave when they were drawn,** by the ticket that
  builds it: a table's trust, rows and last write in the list, and stats that are kept (69); a
  step's arguments in `pipeline.show`, each pipeline's last run, and a run's steps while it runs
  (85, 102); a query's last run, what uses it and the line it last changed (100); each operation
  with its presets and last runs (68, 101); "Use here" for personal's things (98).
- Names and help on the Tools page came from branches not merged then (tickets 72, 78 and 85):
  the real operations win.
