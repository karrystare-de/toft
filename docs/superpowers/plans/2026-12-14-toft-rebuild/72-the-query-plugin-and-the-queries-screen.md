# 72: The query plugin and the Queries screen

**What to build:** The owner keeps the SQL they reuse as saved queries with revisions, and runs
one by name: `query.fetch_*` reads the saved SQL, compares its declared binds with the ones
given, and child-dispatches the same verb on db, which runs as a job. The console's Queries
screen (screen 21) is the library, an editor with revisions and diffs, and a results grid.

**Blocked by:** 67 Mockups: lakes, queries, pipelines, tools, 71 db: `fetch_*` and `download`

**Status:** ready-for-agent

**Design:** "query (`toft-query`)", "The fetch verbs work like a DB-API cursor", "Artifacts
(module `artifacts`)", "Personal, tenant and global", "Screens", "Console QoL"

**Port from:** debox plan Task 27; the old queries module at
`git show dc3289409f21:src/debox/queries/`.

## Acceptance criteria

- [ ] The `toft-query` plugin runs everything in main and starts no runtime itself.
      `QueriesConfig(max_text_bytes=1_000_000)` refuses longer SQL with a hint; `QueryCatalog`
      indexes the revisions, and the SQL files live in the `query` module scope, which only
      `query` writes.
- [ ] `query.save(name, sql, engine, description=None)` registers a `query` artifact on the
      first save and adds a revision when the text changes. A bad name is `BAD_QUERY_NAME`
      (the hint gives the rule), and saving a name under another engine is `ENGINE_MISMATCH`.
- [ ] `query.show`, `list`, `search` (full text), `diff(name, a, b)` and `rename` work from the
      CLI with `--json`; renaming to a taken name is `QUERY_EXISTS`; names complete in the
      shell and take `@last`.
- [ ] `query.text(name, rev=None)` is hidden and child-only (a top-level call is
      `CHILD_ONLY`); an unknown name or revision is `QUERY_NOT_FOUND` with close names.
- [ ] `query.fetch_*(name, profile, binds={}, rev=None)` refuses binds that differ from the
      declared ones (`BIND_MISMATCH`, naming the names, never values) and a profile whose
      platform is not the query's engine (`ENGINE_MISMATCH`), then child-dispatches the same
      verb on db (`db.fetch_many` for `fetch_many`) and returns db's table or cursor.
- [ ] Bind values appear in no run, error or log (a planted-value test).
- [ ] From a tenant session, personal's saved queries are listed and shown read-only with the
      `personal:` prefix; saving or renaming one is `PERSONAL_READ_ONLY`, and running one
      directly is refused with a hint to take a copy into the tenant first.
- [ ] Screen 21's library lists and searches saved queries (name, engine, description, tags,
      latest revision); loading it records no run.
- [ ] Screen 21's editor saves a new revision as a recorded run with a notice, lists the
      revisions, and shows a diff between any two in the diff viewer.
- [ ] Screen 21's results grid runs `query.fetch_many` as a job from a form for the profile
      and binds, shows the first batch in the data grid, fetches the next batch on request,
      and closes the cursor when the owner leaves.
- [ ] Matches the approved mockup (ticket 67).
- [ ] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).
