# 71: db: `fetch_*` and `download`

**What to build:** The owner reads a query straight into Arrow with the shared fetch verbs
(`db.fetch_one`, `fetch_many`, `fetch_all`), optionally landing the rows in a lake table with
`to=`, or brings query rows or object DDL in as files with `db.download`. Every call runs as a
job with one connection, binds never leave the ticket, and every file lands through storage.

**Blocked by:** 31 Lake tables, read and written in main, 70 db: engines, connector schema, probe,
list, show

**Status:** ready-for-agent

**Design:** "db (`toft-db`)", "The fetch verbs work like a DB-API cursor", "Cursors
(`fetch_many`)", "Shared params and planning (no copies)", "Writing files (`FileTarget`)",
"The download verb"

**Port from:** debox plan Task 26; the old `db.extract` and `db.ddl` at
`git show dc3289409f21:src/debox/modules/database/`.

## Acceptance criteria

- [ ] `db.fetch_*(profile, sql, binds={}, oracle={}, postgres={})` (runtime, S0) are built on
      `FetchHandler` from one `batches` method that uses the driver's server-side cursor
      (`arraysize`, `itersize`); `fetch_all` returns Arrow and writes no file into any scope.
- [ ] `fetch_all` stops at `max_rows` as PARTIAL with `TRUNCATED`, the hint naming
      `fetch_many` or `to=`; `fetch_one` returns the first row as a one-row table (an empty
      table with the columns when there is none) and cancels the query.
- [ ] `fetch_many` keeps one connection for the cursor's life, each later call on the cursor
      gets the next rows from it, and `close()` cancels the query. In a terminal,
      `toft db fetch-many --size 1000 ...` shows 1,000 rows and asks whether to show more;
      with `--json` or off a terminal it returns the first batch.
- [ ] `fetch_all(..., to="sales.orders")` plans `dataset.write` as its child with the
      profile's classification and returns the write's report, never the rows; a lake below
      that level is `CLASSIFICATION_BLOCKED` (hint `--allow-classification`), and on an
      archived tenant the write is refused with `TENANT_ARCHIVED` while planning, before any
      worker starts.
- [ ] Bind values reach only the driver: a test plants a bind and finds it in no run, error,
      log, result or file in the temp scope.
- [ ] `db.download(profile, sql=None, objects=(), format="parquet", csv={}, parquet={},
      +FileTarget)` (runtime, S1) is planned with `download_targets`. Rows of `sql`, as
      `parquet` or `csv`, need `to_name` (asked for in a terminal, else `INVALID_PARAMS`), and
      `format="sql"` writes one `{object}.sql` per object unless `to_name` says otherwise.
- [ ] Each downloaded file is staged in the temp scope and moved into place by a deferred
      `storage.write_file` under the granted folder; the report's `files` lists each one
      (`source`, `to_scope`, `to_dir`, `to_name`, `size`, `sha256`, `action`).
- [ ] `if_exists` works as for every write: `fail` is `FILE_EXISTS` listing the files,
      `overwrite` replaces them, and `skip` keeps them and reports them `skipped`;
      `dry_run=True` lists what would be written and writes nothing.
- [ ] Unit tests run through the inline executor with fake drivers; an integration test per
      engine (`oracle`, `postgres`) runs a real fetch and a real download.
- [ ] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-22, from ticket 70's review: a fetch runs the caller's SQL, which can undo a
  read-only open. On SQLite the connection's authorizer already refuses every change (ATTACH,
  `PRAGMA query_only = OFF`, writes; see the design, db). On PostgreSQL the login's
  `default_transaction_read_only=on` is no guard: a plain `SET default_transaction_read_only
  = off` or `BEGIN READ WRITE` turns it off. The fetch needs a real one: a login whose role
  may only read, or those statements refused before they reach the server. Decide which, and
  test that a write through the caller's SQL is refused.
