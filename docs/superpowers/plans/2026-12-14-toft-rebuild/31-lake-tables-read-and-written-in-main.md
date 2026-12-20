# 31: Lake tables, read and written in main

**What to build:** The `toft-dataset` plugin keeps lake tables: Delta tables named
`alias.table` in a lake scope. From a notebook, `toft.dataset["sales.orders"]` reads one into
Arrow and `s.dataset.write(...)` writes Arrow back, both in main with no worker start (ADR
0004). Inside a job, the same `dataset.write` runs as a planned child, so a source's
`fetch_all(to="sales.orders")` lands rows in a lake in one call. Tables can be listed, shown,
dropped and restored, and every write keeps its values exactly or refuses them.

**Blocked by:** 21 File sources and targets, 27 Selection, auto install, expiry, locks and the
runtime executor

**Status:** done

**Design:** "Dataset (`toft-dataset`)", "Config, catalog and lakes", "In main", "In a
runtime", "What runs where", "Lakes", "Settled when it was built (Task 18a)", "Settled when it
was built (Task 18b)", "Settled in the final review (PR 7a1)" (A lossless append)

**Port from:** debox plan Task 18 (built as 18a and 18b); debox `plugins/dataset/`
(`handlers.py`, `manage.py`, `refs.py`, `facade.py`, `types/delta/`), `plugins/dataset/tests/test_dataset.py`,
`test_manage.py`, `test_facade.py` and `tests/e2e/test_dataset_e2e.py` at 1291f13, changed so
`fetch_*` and `write` run in main.

## Acceptance criteria

- [x] `toft-dataset` is a first-party plugin (in the `main` extra and `FIRST_PARTY`; its
  feature brings pyarrow, deltalake and duckdb; deltalake is imported only in its `types/`).
  Main without its plugins is `NOT_INSTALLED` (hint `uv sync --extra main`).
- [x] From main, `s.dataset.write("sales.orders", value=table)` (append or overwrite) and
  `s.dataset.fetch_all(table="sales.orders@3")` or `toft.dataset["sales.orders"]` run with no
  runtime made or used. A write's report has `table`, `version`, `rows`, `mode`, `created` and
  `dry_run`, and each commit carries its run id.
- [x] Inside a job, a runtime source's `fetch_all(to="sales.orders")` plans `dataset.write` as a
  child (its write path and, for a new table, a deferred `lake_table` registration, which
  `toft runtimes explain` lists) and runs it in the same runtime, returning `written`, not rows.
  `max_rows` with `to` is `INVALID_PARAMS`, and a source with no records writes nothing
  (`NO_RECORDS`). (Built without `toft runtimes explain`, which is ticket 28's: the plan's
  deferred registration that explain lists is tested on the plan itself, `test_jobs.py`.)
- [x] Table names: `LAKE_NOT_FOUND` and `TABLE_NOT_FOUND` with the closest names,
  `TABLE_VERSION_INVALID` (hint `alias.table@3` and `toft dataset history`),
  `TABLE_VERSION_NOT_FOUND` naming the newest version, and `INVALID_NAME` for a name outside the
  alias rule or a Windows device name.
- [x] Writes: `merge` is `MERGE_NOT_YET` and `keys` with another mode `KEYS_NEED_MERGE`; an
  append whose columns differ or don't fit is `SCHEMA_MISMATCH` (hint `--mode overwrite`).
  `NO_COLUMNS`, `DUPLICATE_COLUMNS`, `TYPE_NOT_IN_DELTA` (every such column in one refusal),
  `VALUE_DOES_NOT_FIT`, `NULL_IN_REQUIRED_COLUMN` and the `TIMESTAMP_TRUNCATED` warning follow
  the lossless-append rules, the same in a dry run; `dry_run=True` writes nothing and reports the
  version a write would make.
- [x] Rows stricter than the lake are `CLASSIFICATION_BLOCKED` before any row is sent, the hint
  starting "The rows are <level> because of ...", unless `allow_classification` (recorded as
  `classification_override`); a level the plan never saw is `CLASSIFICATION_NOT_PLANNED`.
- [x] deltalake's messages never reach an error: `VALUE_STREAM_FAILED` and `TABLE_NOT_WRITTEN`
  name the exception's type only, and a failed first write leaves no empty table folder.
- [x] `toft dataset tables [--lake ALIAS]` lists each table with its `lake_table` artifact and
  `registered`; `toft dataset show TABLE` and `toft dataset history TABLE` report from the Delta
  log, never a file's minimum and maximum values or an operation's parameters.
- [x] `toft dataset drop TABLE [--dry-run]` trashes the table as the lake's owner, tags its
  artifact `trash-<id>` and archives it (a busy table is `RESOURCE_BUSY` and leaves the artifact
  as it was), and reports `toft dataset restore <trash_id>`; `restore` brings back the table and
  its artifact (`TRASH_NOT_FOUND`, `NOT_A_LAKE_TABLE` and `RESTORE_CONFLICT` with hints).
- [x] `table=` and `to=` complete as lake tables, `lake=` as aliases and `trash_id` as dropped
  tables; `@last` finds the last table written; `toft dataset write` is refused with
  `VALUE_REQUIRED`, naming `s.dataset.write(...)` and `toft dataset fetch-all ... --to alias.table`.
- [x] The dataset end-to-end test (marker `e2e`): offline after `toft runtimes download dataset`,
  a table written from main reads back, and a runtime source's `fetch_all(to=)` writes a second
  table inside a real runtime.
- [x] The plugin's generated README and help text describe lake tables, and the plan's ticket
  status is updated.

## Comments

- 2026-12-18, from ticket 21's review (`fetch_all(to=)` and its `dataset.write` child):
  - A main operation a runtime runs as a planned child sets `child_in_runtime = True`
    (`toft.dispatch.Handler`). Set it on `dataset.write` and the `fetch_*` verbs. `planner.child`
    then plans them, and a runtime runs the real handler, never a stand-in, and only as a
    granted child (an answer or a deferred grant is `NOT_GRANTED` there). Any other main
    operation is still `NOT_A_RUNTIME_OPERATION` for `child`.
  - In the runtime `fetch_all(to=)` hands the write a `pyarrow.RecordBatchReader` (first batch
    read for the schema, the rest as the write reads), with `classification` set to the level
    the source reports (`source_classification`, asked once the first batch is read). A source
    that fails on the way fails the call with its own error, not the write's.
  - What is left here: `planned_classification` (today `FetchAll` plans the child with
    `classification=None`, so a source that reports a level gets a child that is not the
    granted one, `NOT_GRANTED`, and nothing is written), `CLASSIFICATION_NOT_PLANNED` (raise it
    before the write instead) and `NO_RECORDS`. Pass the stricter of the planned level and the
    source's, as the design says.
