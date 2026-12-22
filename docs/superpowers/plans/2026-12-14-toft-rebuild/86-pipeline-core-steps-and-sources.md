# 86: Pipeline: core steps and sources

**What to build:** The core of the step catalogue: column, cleaning, row, combining, check and
SQL steps, and the sources that bring data in (`source` through `db.fetch_all`, `api` through
`httpapi.fetch_all`, `file` through `files.fetch_all`). Saved queries are pinned to their
revision when the pipeline is saved, so a changed query never changes a rerun. A pipeline with
a source step runs as one job; one without still runs in main.

**Blocked by:** 36 Showing, writing and packing files, 71 db: `fetch_*` and `download`, 72 The query
plugin and the Queries screen, 74 The httpapi plugin, 85 Pipeline: handlers, run plan, CLI and the
Pipelines screen

**Status:** ready-for-agent

**Design:** "Step catalogue", "The pipeline document", "Locality (decided by the owner)",
"Classification, sources and limits", "Running a pipeline: `pipeline.run`", "Quality rules",
"SQL"

**Port from:** debox plan Task 42.

## Acceptance criteria

- [ ] Column steps (`select`, `drop`, `rename`, `map` and `add`, `cast`, `reorder`), cleaning
      steps (`trim`, `blank_to_null`, `fill_null`, `standardize_case`, `dedupe(keys,
      keep="first"|"last", order_by)`, `drop_empty_rows`) and row steps (`filter`, `sort`,
      `limit`, `top_n(n, by, per)`, `sample`) are each tested on a small Arrow table against
      exact output rows, as a saved step and as a direct function; `dedupe` with
      `keep="last"` and no `order_by` is refused with a hint.
- [ ] `join(on, how=inner|left|full|anti|semi)` takes two inputs, `union(by_name=True)` any
      number, and `lookup(column, mapping or table, on_missing="error"|"null")` fails the run
      on a missing key with "toft pipeline: a lookup has no entry for a source key", never the
      key's value.
- [ ] `check(rules)` compiles the rules with `toft.core.rules` and runs them on the step's
      Parquet with the run's DuckDB, in the run's process, with no child and no dataset call;
      an error-level failure stops the run with `CHECK_FAILED` and the verdicts, and the same
      rules on the same rows give the same verdicts as `dataset.check`.
- [ ] `sql("select ... from input")` sees its inputs as views named by step id and allows
      exactly one `SELECT`, through `toft.core.sql` (`single_select`, `sandbox_statements`,
      `sql_error`, none copied); anything else is refused with `READ_ONLY_SQL`.
- [ ] Sources: `file(scope, path, format)` plans `child files.fetch_all` with `path` split into
      `dir` and `name`, so a path that leaves its scope is refused (`PATH_OUTSIDE_SCOPE`);
      `source(profile, query | saved_query, binds)` plans the profile and `child
      db.fetch_all`; `api(profile, ...)` plans the profile and `child httpapi.fetch_all`.
      Binds are saved constants or scalar `p.run` overrides only.
- [ ] `pipeline.save` pins each saved query: a child `query.show(name)` gives its current
      revision, stored in the step as `saved_query` and `rev`, and the plan reads the SQL with
      `ask query.text(name, rev=<pinned rev>)`. A query changed after the save doesn't change
      the rerun; a draft's dry run reads the current revision.
- [ ] A pinned revision that is gone fails the plan with `QUERY_NOT_FOUND`; the hint names the
      pipeline, the step and the revision, and says to save the pipeline again.
- [ ] A truncated source fails the run with `SOURCE_TRUNCATED` unless its step sets
      `max_rows`; a dry run's own sampling cap is exempt.
- [ ] A join of a `confidential` lake table with an `internal` one, written to an `internal`
      lake, is refused with `CLASSIFICATION_BLOCKED`.
- [ ] A pipeline with a `source`, `api` or `file` step is planned as one runtime call (one
      job, one ticket, its writes planned children in the same runtime); one without such a
      step still runs in main.
- [ ] The plugin's README lists the steps with an example each, and this ticket's status in
      the plan is updated.

## Comments

- 2026-12-22, from ticket 28's review: `CHECK_FAILED` is this ticket's alone, for a data
  check. The runtimes doctor used the same code for a runtime whose doctor run did not pass;
  it is now `RUNTIME_DOCTOR_FAILED`, so this ticket can take `CHECK_FAILED` as written.
- 2026-12-22, from ticket 80's review: the expression language has no arithmetic. The
  design lists no operators, so `+ - * /` are refused (`id + 1` is EXPRESSION_INVALID), and
  `map`/`add` can't compute `price * qty`; `safe_divide` only makes sense beside a plain `/`.
  The owner must decide before this ticket is built: add `+ - * /` (and `%`?) to
  `toft.core.dsl`, or keep `map`/`add` to the functions.
- 2026-12-22, from ticket 81's review: say which way `rename` maps, `{old: new}` or
  `{new: old}`, in its docstring, the README and a test. The design doesn't, and either
  reads as right.
- 2026-12-22, from ticket 82's review: an option block's own keys are not validated when a
  pipeline is saved. An arg typed `CsvOptions | dict` takes `csv: {"delimeter": ";"}` without
  a word, and the misspelt key shows only when it runs, or never. This ticket's ops validate
  the block when the pipeline is saved, naming the close key; a test saves one.
