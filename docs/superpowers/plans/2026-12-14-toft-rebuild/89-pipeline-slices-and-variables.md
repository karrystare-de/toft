# 89: Pipeline: slices and variables

**What to build:** A pipeline cuts rows and columns out of a step or a lake table and keeps
them under a name instead of in the step chain: one column gives a variable (a distinct list,
or a scalar), several give a temporary table that later `sql`, `join` and `lookup` steps can
use. `var` sets a constant, and `p.run(name=value)` overrides any variable. Variables live only
inside the pipeline and never reach a source query.

**Blocked by:** 85 Pipeline: handlers, run plan and CLI, 86 Pipeline: core steps, 103
Pipeline: sources

**Status:** ready-for-agent

**Design:** "Step catalogue", "Expressions", "Locality (decided by the owner)", "Execution",
"Classification, sources and limits"

**Port from:** debox plan Task 46, changed by the design: list variables are Parquet files in
the run's temp scope.

## Acceptance criteria

- [ ] `slice(name, from_=step or "alias.table", where=None, columns=None, offset=None,
      length=None, distinct=True)` cuts its input; a lake table is planned as a lake read
      (`child dataset.fetch_all`), and the slice is not in the chain, so the next step takes
      the slice's input.
- [ ] One column gives a list variable, a Parquet file with the column `v` in the run's temp
      scope; `filter("id in :ids")`, and `:ids` in a `sql` step, compile to a subquery over it,
      never to pasted values.
- [ ] A one-column, one-row result with `scalar=True` gives a scalar, bound as a DuckDB
      parameter.
- [ ] Several columns give a temporary table, visible by `name` to later `sql`, `join` and
      `lookup` steps for the rest of the run.
- [ ] `var(name, value)` sets a constant (a JSON scalar, or a list written to Parquet when the
      run starts), and variables are resolved in the steps' topological order.
- [ ] `p.run(name=value)` and `--var` override a variable of the same kind; another kind is
      `INVALID_VARIABLE`.
- [ ] A `source` step whose args refer to a variable (`:x`) is refused with
      `INVALID_PIPELINE`: slices and variables never reach a source query.
- [ ] A slice's output carries the strictest classification of its input to every step that
      uses it.
- [ ] A dry run shows each variable's value, a list cut to its first 20 values with its count;
      no variable value reaches run history.
- [ ] The plugin's README explains slices and variables with an example, and this ticket's
      status is updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-22, from ticket 81's review:
  - **An op can't say that its step makes a variable.** Validation knows only the variables
    in `vars`, so the design's own example (a `slice` named `ids`, then
    `filter("id in :ids")`) is refused until this ticket gives `Op` a way to say it.
  - **`PipelineDocument.order()` knows only inputs.** It doesn't put a slice before a filter
    that reads its variable, as the two are not joined by an input. This ticket adds that
    too, with the cycles it makes possible (a slice of a step that waits for its variable).
  - **Whether a source's binds may name a variable** was settled in ticket 103: no, they may
    not. `p.run(since=...)` and `--var since=...` give the bind `since` of each source step a value
    by the bind's own name, as they give a variable one; the document's value is its default, and
    null has to be given. A bind and a variable of one name are refused (`INVALID_PIPELINE`). So
    no other form is needed here: a bind whose value is `:x` is what this ticket refuses. The
    names a `var` or a `slice` step makes join the variables in that rule. See the design,
    "What a source takes".
- 2026-12-23, from ticket 83's review: a run's report gives each variable's name and kind, never
  its value. The design's edit there leaves open whether a dry run may show one, and where, while
  the criterion here asks for it ("A dry run shows each variable's value"). Settle it here, in
  the design too. Under `samples`, the values would be kept out of run history as the rows are.
