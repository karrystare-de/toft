# 100: The Queries screen

**What to build:** The console's Queries screen (screen 21) over the query plugin's operations: the
library of saved queries, an editor with revisions and diffs, and a results grid that pages
through a query's rows.

**Blocked by:** 46 The console, with Runs and jobs, 67 Mockups: lakes, queries, pipelines, tools, 72
The query plugin

**Status:** done

**Design:** "query (`toft-query`)", "The fetch verbs work like a DB-API cursor", "Personal, tenant
and global", "Screens", "Console QoL"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [x] Screen 21's library lists and searches saved queries (name, engine, description, tags,
      latest revision); loading it records no run.
- [x] Screen 21's editor saves a new revision as a recorded run with a notice, lists the
      revisions, and shows a diff between any two in the diff viewer.
- [x] Screen 21's results grid runs `query.fetch_many` as a job from a form for the profile
      and binds, shows the first batch in the data grid, fetches the next batch on request,
      and closes the cursor when the owner leaves.
- [x] Inside a tenant, personal's saved queries show read-only with the `personal:` prefix.
- [x] Matches the approved mockup (ticket 67).
- [x] The console's docs, the help text and this ticket's status are updated (`Status: done`,
      criteria ticked).

## Comments

- 2026-12-22: split from ticket 72, which keeps the plugin.
  The criteria moved here as they were;
  the one on personal's items is ticket 72's, said for the screen.
- 2026-12-22: ticket 72 chooses how `query.fetch_many` gives its cursor (see its comments). The
  results grid uses what it chose.
- 2026-12-24: built. Settled on the way, in the design under "The Queries screen's cursor": the
  console's server holds each cursor in a session of its own, and closes it when its page is left,
  when that page says nothing for 150 seconds, and eight minutes after the last request for rows.
  "As a job" is a call the page doesn't wait for: a cursor lives in its session's worker, so it can't
  be a job of `runtimes`, and Cancel stops it as Ctrl-C does (`Session.interrupt`). A saved text runs
  as `query.fetch_many` and an edited one as `db.fetch_many`, so db's screen for reads stands before
  both; the SQL of a run is kept in run history as typed, as from anywhere else.
- 2026-12-24: for the tickets that come next: `Action.open` with `screens/cursors.py` and `DataGrid`
  show the rows of any `fetch_many` (69, a lake table's), `DiffTable` any `toft.core.diff`, and `SqlEditor` any SQL.
  **Use here** on one of personal's queries is ticket 98's.
