# 83: Pipeline: the runner

**What to build:** A saved pipeline runs step by step with nothing held in memory between
steps: each step writes its output as `<step-id>.parquet` in the run's temp scope, and memory
keeps only references. A pipeline whose every step can run in main runs in main, as one
dispatch and one recorded run. A dry run reads at most 1,000 rows from each source and writes
nothing, and a failed run keeps nothing: its step files go with the temp scope.

**Blocked by:** 82 Pipeline: the catalog

**Status:** done

**Design:** "Execution", "Locality (decided by the owner)", "Classification, sources and
limits", "Running a pipeline: `pipeline.run`", "Contracts", "Temp scopes"

**Port from:** debox plan Task 39, changed by the design: step files in the run's temp scope
instead of a run folder, nothing kept when a run fails, and the run in main when every step
can. `dataset.write`'s `parquet` param changes debox `plugins/dataset/` at 1291f13.

## Acceptance criteria

- [x] Each step's output is a Parquet file, `<step-id>.parquet`, in the run's temp scope (a
      run in main gets one of its own); memory holds only each step's path, columns, row count
      and classification, and a test that makes reading a whole Arrow table raise still passes.
- [x] DuckDB steps run as `COPY (...) TO` over `read_parquet` of their inputs, in one
      sandboxed in-memory DuckDB per run: external access off, no extension autoload, only the
      run's temp scope allowed, and its spill folder inside it.
- [x] The ops that prove the runner work: `lake(table)` (`alias.table@N` reads version N)
      through a child `dataset.fetch_all`, `filter(expr)`, and `write(table,
      mode="append"|"overwrite")` through a child `dataset.write`. A lake, filter, write
      pipeline puts the rows in the target, and the report names its new Delta version.
- [x] `dataset.write` takes a `parquet` param instead of a value: a path inside the calling
      run's own temp scope only (any other is refused), streamed into the write, with the
      contract built over it as an Arrow dataset. Its `classification` param is set only by a
      child dispatch, and a user who passes it is refused.
- [x] A pipeline whose steps all run in main (lake reads, DuckDB steps, writes) runs in main:
      no worker starts, and it is one dispatch and one recorded run.
- [x] Every step's output carries the strictest classification of its inputs, and
      `dataset.write` refuses a write into a lake below it with `CLASSIFICATION_BLOCKED`.
- [x] A dry run reads at most `PipelineConfig.dry_run_rows` (1000) rows from each source, runs
      every step, and evaluates contracts through `dataset.write(dry_run=True)`: the target's
      Delta version is unchanged, a contract failure is in the report, and run history labels
      it `dry_run`, never as a real run.
- [x] The report lists each step's id, op, rows, columns, seconds and findings (a dry run adds
      5 sample rows), the variables, and each write's table and version; writes across tables
      are not atomic, and a failure says which committed.
- [x] A failed run keeps nothing: DuckDB is closed, the temp scope with its step files is
      discarded (on Windows too), and the report names the failed step, its error and the rows
      each earlier step produced.
- [x] No credential or bound value appears in a report, error, run history or log.
- [x] The plugin's and dataset's READMEs and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-22, from ticket 82's review: the pipeline operations are made by ticket 85, after this
  one. Until then the tests dispatch `pipeline.run` to stand-in handlers, as
  `plugins/pipeline/tests/operations.py` does, and ticket 85 replaces them.
- 2026-12-23, after the merge: dataset's `test_ctrl_c_stops_an_sql_fetch` failed now and then in
  CI, for two reasons, both in the code and not in the test. `Stoppable.close()` told DuckDB's
  thread to end and did not wait for it (Linux); it waits now. And a second or third Ctrl-C
  stopped the Dispatcher as it recorded the first, so the run stayed `running` (macOS). One
  Ctrl-C could do that too, between the record of the start and the call. The record is now
  finished first (`toft.core.interrupts`). The runner's `test_ctrl_c_in_a_query_cancels_the_run`
  failed the same way. More presses could also cut its clean-up short, and leave its files until
  the session closed: they wait for it now, for 10 s at most. The tests press at each step of a
  call, not at a moment that luck picks (`toft.testing.ctrl_c_at`).
