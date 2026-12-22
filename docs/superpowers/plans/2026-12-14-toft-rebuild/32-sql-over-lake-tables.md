# 32: SQL over lake tables

**What to build:** `dataset.fetch_*(sql=...)` runs one `SELECT` over every active lake's
tables, each seen as a view `"alias"."table"`, in a sandboxed DuckDB: no extension, no file but
its own spill files in the call's temp scope, and no setting changed once it is locked. The
statement test runs where the read runs, so a refused statement from main costs no runtime
start. The result is classified as strictly as the strictest lake the query can see.

**Blocked by:** 31 Lake tables, read and written in main

**Status:** ready-for-agent

**Design:** "SQL", "Settled when it was built (Task 19)", "`toft.core`" (`toft.core.sql`)

**Port from:** debox plan Task 19; debox
`plugins/dataset/src/debox_dataset/types/duckdb/engine.py` and
`plugins/dataset/tests/test_sql.py` at 1291f13, changed so the statement test runs in main for
a read from main. (`toft.core.sql` and its tests landed with ticket 33: see Comments.)

## Acceptance criteria

- [ ] `toft dataset fetch-all --sql "select * from sales.orders"` and
  `s.dataset.fetch_all(sql=...)` return the rows, and the report's `versions` names each view's
  table and the version it read. Exactly one of `table` and `sql` is required (`TABLE_OR_SQL`),
  and a blank `sql` is `INVALID_PARAMS`.
- [ ] Anything but one `SELECT` is `READ_ONLY_SQL`, including two statements in one string; a
  read from main is refused in main, with no runtime started.
- [ ] The sandbox refuses reading or listing files (`read_text`, a path in `read_csv`, the call's
  temp folder) with `SQL_SANDBOX_REFUSED`; DuckDB spills only into `<temp>/duckdb` of the call's
  temp scope, and no setting can change after the connection is locked.
- [ ] The result's classification is the strictest of every active lake, even for `SELECT 1`,
  and the report names `strictest_lake`; `fetch_all(sql=..., to=...)` into a laxer lake is
  `CLASSIFICATION_BLOCKED` unless `allow_classification`.
- [ ] A table that can't be read is skipped with a `TABLE_SKIPPED` warning naming it and its
  error's code or type, never its message.
- [ ] Errors keep no values: an unknown table hints the closest view
  (`Did you mean "sales"."orders"?`), an unknown function says only DuckDB's built-in functions
  run, an unknown column points to `toft dataset show`, and any other DuckDB error names its type
  (or DuckDB's kind, for a failure while the result streams).
- [ ] `max_rows`, `fetch_one` and a cursor work over SQL as they do over a table; each call opens
  one connection and closes it on every path.
- [ ] `toft.core.sql` (`single_select`, `sql_error`, `sandbox_statements`) imports no driver, and
  its unit tests use a fake connection.
- [ ] Main's extra and the plugin's feature need DuckDB 2 or later.
- [ ] The plugin's README and help text describe SQL fetches and the sandbox, and the plan's
  ticket status is updated.

## Comments

- 2026-12-22, from ticket 33: `toft.core.sql` (`single_select`, `sql_error`,
  `sandbox_statements`) landed with ticket 33, which needed it for the `sql` rule. It imports no
  driver, and `tests/unit/core/test_sql.py` tests it on a fake connection (the stand-ins are in
  `tests/unit/core/conftest.py`), so the criterion "`toft.core.sql` ... imports no driver, and
  its unit tests use a fake connection" is done. Build on it rather than porting it again.
- 2026-12-22, from ticket 33's review: `single_select` also refuses a SELECT whose WITH changes
  data (`WITH t AS (INSERT INTO tt VALUES (7) RETURNING *) SELECT * FROM t` parses as one
  SELECT, and the INSERT would run), at any depth, and a query DuckDB cannot serialize. This
  ticket runs SQL unwrapped, so that refusal matters most here. The sandbox also points
  `secret_directory` and `home_directory` into the call's temp folder, so no setting shows the
  user's own folders.
