# 86: Pipeline: core steps

**What to build:** The core of the step catalogue: column, cleaning, row, combining, check and
SQL steps, each a saved step and a direct function. The sources that bring data in are ticket
103.

**Blocked by:** 84 Pipeline: builder API and direct functions

**Status:** done

**Design:** "Step catalogue", "The pipeline document", "Execution", "Classification, sources and
limits", "Quality rules", "SQL"

**Port from:** debox plan Task 42.

## Acceptance criteria

- [x] Column steps (`select`, `drop`, `rename`, `map` and `add`, `cast`, `reorder`), cleaning
      steps (`trim`, `blank_to_null`, `fill_null`, `standardize_case`, `dedupe(keys,
      keep="first"|"last", order_by)`, `drop_empty_rows`) and row steps (`filter`, `sort`,
      `limit`, `top_n(n, by, per)`, `sample`) are each tested on a small Arrow table against
      exact output rows, as a saved step and as a direct function; `dedupe` with
      `keep="last"` and no `order_by` is refused with a hint.
- [x] `join(on, how=inner|left|full|anti|semi)` takes two inputs, `union(by_name=True)` any
      number, and `lookup(column, mapping or table, on_missing="error"|"null")` fails the run
      on a missing key with "toft pipeline: a lookup has no entry for a source key", never the
      key's value.
- [x] `check(rules)` compiles the rules with `toft.core.rules` and runs them on the step's
      Parquet with a DuckDB of the step's, in the run's process, with no child and no dataset call;
      an error-level failure stops the run with `CHECK_FAILED` and the verdicts, and the same
      rules on the same rows give the same verdicts as `dataset.check`.
- [x] `sql("select ... from input")` sees its inputs as views named by step id and allows
      exactly one `SELECT`, through `toft.core.sql` (`single_select`, `sandbox_statements`,
      `sql_error`, none copied); anything else is refused with `READ_ONLY_SQL`.
- [x] A join of a `confidential` lake table with an `internal` one, written to an `internal`
      lake, is refused with `CLASSIFICATION_BLOCKED`.
- [x] The plugin's README lists the steps with an example each, and this ticket's status in
      the plan is updated.

## Comments

- 2026-12-22: the sources, and the saved queries they pin, are now ticket 103. This ticket needs
  no operation of ticket 85's, so the two can be built at once: until 85 lands, the tests run
  pipelines through the stand-ins in `plugins/pipeline/tests/operations.py`.
- 2026-12-22, from ticket 28's review: `CHECK_FAILED` is this ticket's alone, for a data
  check. The runtimes doctor used the same code for a runtime whose doctor run did not pass;
  it is now `RUNTIME_DOCTOR_FAILED`, so this ticket can take `CHECK_FAILED` as written.
- 2026-12-22, from ticket 80's review: the expression language has no arithmetic. The
  design lists no operators, so `+ - * /` are refused (`id + 1` is EXPRESSION_INVALID), and
  `map`/`add` can't compute `price * qty`; `safe_divide` only makes sense beside a plain `/`.
  The owner must decide before this ticket is built: add `+ - * /` (and `%`?) to
  `toft.core.dsl`, or keep `map`/`add` to the functions.
  - **The owner, 2026-12-23: "Add arithmetic".** Built here: `+ - * /` and `-x`, not `%`, `//` or
    `**`. What each gives, by type, is in the core README's "Arithmetic".
- 2026-12-22, from ticket 81's review: say which way `rename` maps, `{old: new}` or
  `{new: old}`, in its docstring, the README and a test. The design doesn't, and either
  reads as right.
  - Built as `{old: new}`; all names change at once, so two may be swapped.
- 2026-12-23, from ticket 83's review:
  - **The `sql` step's level.** It is its declared inputs' strictest, as for any step: the
    step's DuckDB has a view for each of them and opens no other step's file
    (`engine.StepFiles.make`). Test it with a `confidential` step that is no input, as
    `test_a_step_sees_only_the_inputs_it_declares` does with a stand-in op.
  - **A null variable filters out everything.** `day >= :since` with `since` null is null for
    every row, so the filter keeps none and the run succeeds. A variable that is null in the
    document is meant to be given when it runs: say so when it is not, or say in the README what
    comes of it.
  - Built: the `sql` step has that test, and `test_steps_levels.py` tests the level of every step.
    A null variable is ticket 85's `VARIABLE_NOT_GIVEN`, or a `NULL_VARIABLE` warning when it is
    given as null.
- 2026-12-23, from this ticket's own review: 22 points, each fixed with a test. What the design
  says of them is under "Settled when it was built" in "Step catalogue". `check` runs in ticket
  85's `runner.py`, so that ticket merges first.
