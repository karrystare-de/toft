# 72: The query plugin

**What to build:** The owner keeps the SQL they reuse as saved queries with revisions, and runs
one by name: `query.fetch_*` reads the saved SQL, compares its declared binds with the ones
given, and child-dispatches the same verb on db, which runs as a job. Its screen is ticket 100.

**Blocked by:** 71 db: `fetch_*` and `download`

**Status:** done

**Design:** "query (`toft-query`)", "The fetch verbs work like a DB-API cursor", "Artifacts
(module `artifacts`)", "Personal, tenant and global"

**Port from:** debox plan Task 27; the old queries module at
`git show dc3289409f21:src/debox/queries/`.

## Acceptance criteria

- [x] The `toft-query` plugin runs everything in main and starts no runtime itself.
      `QueriesConfig(max_text_bytes=1_000_000)` refuses longer SQL with a hint; `QueryCatalog`
      indexes the revisions, and the SQL files live in the `query` module scope, which only
      `query` writes.
- [x] `query.save(name, sql, engine, description=None)` registers a `query` artifact on the
      first save and adds a revision when the text changes. A bad name is `BAD_QUERY_NAME`
      (the hint gives the rule), and saving a name under another engine is `ENGINE_MISMATCH`.
- [x] `query.show`, `list`, `search` (full text), `diff(name, a, b)` and `rename` work from the
      CLI with `--json`; renaming to a taken name is `QUERY_EXISTS`; names complete in the
      shell and take `@last`.
- [x] `query.text(name, rev=None)` is hidden and child-only (a top-level call is
      `CHILD_ONLY`); an unknown name or revision is `QUERY_NOT_FOUND` with close names.
- [x] `query.fetch_*(name, profile, binds={}, rev=None)` refuses binds that differ from the
      declared ones (`BIND_MISMATCH`, naming the names, never values) and a profile whose
      platform is not the query's engine (`ENGINE_MISMATCH`), then child-dispatches the same
      verb on db (`db.fetch_many` for `fetch_many`) and returns db's table or cursor.
- [x] Bind values appear in no run, error or log (a planted-value test).
- [x] From a tenant session, personal's saved queries are listed and shown read-only with the
      `personal:` prefix; saving or renaming one is `PERSONAL_READ_ONLY`, and running one
      directly is refused with a hint to take a copy into the tenant first.
- [x] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-22: the Queries screen (screen 21) is now ticket 100, so this plugin does not wait for
  the mockups.
- 2026-12-22, from ticket 71's review: `query.fetch_many` can't child-dispatch
  `db.fetch_many` as the criterion above says: a child `fetch_many` is `CURSOR_IN_CHILD`
  (design, "Only a top-level call opens one"), so a handler never holds a cursor it can't
  step. Pick one, and write the choice and why in the design's "query (`toft-query`)":
  - hand off: `query.fetch_many` resolves the saved SQL and its binds in main, and the
    session opens a top-level `db.fetch_many` run with them (the run the caller steps and
    closes); recommended, as the cursor stays one run of db's, as every other cursor is;
  - a pass-through child cursor: the Dispatcher lets a parent return its child's cursor
    unopened by the parent, so the caller steps the child's run (a core change, with its
    own tests that no handler can step it);
  - drop `query.fetch_many`: `query.fetch_one` and `fetch_all` only, and ticket 100's results
    grid pages with `db.fetch_many` over `query.text`'s SQL.
  Whichever it is, the saved SQL still goes through db's screen (`READ_ONLY_SQL`: it runs
  as `db.fetch_*`'s `sql`, never around it), and a test calls `next_batch` and `close` on
  the cursor `query.fetch_many` returns.
- 2026-12-23, built: `query.fetch_many` hands off. The Dispatcher opens a top-level
  `db.fetch_many` with what it resolved (`toft.dispatch.HandOff`), so the fifth criterion's
  "child-dispatches" holds for `fetch_one` and `fetch_all` only. The design's "query
  (`toft-query`)" says why.
- 2026-12-23: the names of saved things (found at both levels, refused with the closest) are in
  `toft.dispatch.named`. `toft_pipeline.saved` holds its own copy of them: ticket 108.
- 2026-12-23, after the reviews. A broken search index stops no save, and `query.doctor` mends it.
  A save puts a damaged revision's file back without making it the latest, and never writes over a
  file that no row names: it takes the next number, and the doctor reads such a file in as a
  revision. `--file` takes the SQL from a file, since Windows PowerShell 5.1 changes a text it
  passes on. The two runs of a fetch in batches name each other (`handed_by`, `handed_to`), and
  the caller gets the query's run.
- `query.save` registers a first save's artifact while it holds its catalog's write lock, as
  `pipeline.save` does, and `query.rename` renames it there. Ticket 107, written the same day,
  says why that can end `CATALOG_BUSY` on a slow disk; it changes all three.
