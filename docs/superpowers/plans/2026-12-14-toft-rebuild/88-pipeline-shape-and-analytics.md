# 88: Pipeline: shape and analytics

**What to build:** Steps that reshape and analyse data: `group_by` with aggregates and
roll-ups, `pivot`, `unpivot` and `explode`, window analytics (ranks, lag and lead, running
totals, moving averages), `ratio_to_total`, `pct_change` and compound growth. Each is a saved
step and a direct function, compiled to DuckDB SQL.

**Blocked by:** 86 Pipeline: core steps and sources

**Status:** ready-for-agent

**Design:** "Step catalogue", "Expressions", "Execution"

**Port from:** debox plan Task 45.

## Acceptance criteria

- [ ] `group_by(keys, agg={out: "sum(x)", ...}, rollup=False, cube=False, grouping_sets=None)`
      groups and aggregates; with a roll-up option the output gains a `level` column from
      `GROUPING(...)`, and a test gives exact subtotals and levels.
- [ ] The aggregates `sum`, `avg`, `min`, `max`, `count`, `count_distinct`, `median`,
      `geomean` and `product` are allowed only inside `agg` and `outputs`; anywhere else an
      expression using one raises `ExpressionError`.
- [ ] `geomean` is `exp(avg(ln(x)))` and `cumprod` the same over the window, so non-positive
      values are left out; a test shows it, and the docs say so.
- [ ] `pivot(on, values, agg)`, `unpivot(columns, name="name", value="value")` and
      `explode(column)` give exact rows.
- [ ] `window(order_by, per=None, outputs={...})` offers `row_number()`, `rank()`,
      `dense_rank()`, `lag(x, n)`, `lead(x)`, `first(x)`, `last(x)`, `cumsum(x)`,
      `cumcount()`, `cummin(x)`, `cummax(x)`, `cumprod(x)` and `moving_avg(x, n)`; a test
      shows `cumsum` restarting for each group.
- [ ] `ratio_to_total(column, per=None, out)`, `pct_change(column, order_by, per=None, out)`
      (the first row of each group is NULL) and `cagr(start, end, periods, out)` give exact
      values.
- [ ] Each step gives the same rows as a saved step and as a direct function, and an unknown
      window function is refused when the pipeline is saved (`INVALID_PIPELINE`).
- [ ] The plugin's README lists these steps with an example each, and this ticket's status in
      the plan is updated.

## Comments

- 2026-12-22, from ticket 81's review: the aggregates and window functions are not in the
  row language (`toft.core.dsl`), so don't name `agg` and `outputs` in the op's
  `expressions`: validation compiles those args with `to_sql` and would refuse every one.
  This ticket compiles them itself, when the pipeline is saved too.
