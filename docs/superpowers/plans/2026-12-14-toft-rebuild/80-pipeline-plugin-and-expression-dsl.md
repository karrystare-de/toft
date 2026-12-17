# 80: Pipeline: plugin and expression DSL

**What to build:** The `toft-pipeline` plugin exists, with its config and no operations yet,
and the shared expression language in `toft.core.dsl` grows from its first few functions to
the wide allow-list a pipeline needs, plus variables. Expressions still compile to DuckDB SQL
from Python's `ast`, nothing is ever evaluated, and a variable's value is never pasted into
SQL.

**Blocked by:** 33 Rules, stats, check and reconcile

**Status:** ready-for-agent

**Design:** "Expressions", "`toft.core`", "Config, operations and artifacts", "Rules every
plugin follows", "Approaches considered (what a saved pipeline is)"

**Port from:** debox plan Task 36; the old DSL at
`git show dc3289409f21:src/debox/mapping/dsl.py`, already in core from ticket 33.

## Acceptance criteria

- [ ] The `toft-pipeline` plugin exists: its `run` extra holds pyarrow, duckdb and
      defusedxml, its `MODULE` has `PipelineConfig(dry_run_rows=1000)` and no operations, its
      light part imports with only `toft` installed, its README is generated, and it is in the
      `main` extra and `FIRST_PARTY`.
- [ ] `toft.core.dsl.to_sql(expr, columns, *, variables={})` returns the SQL and, in order, the
      names of the scalar parameters it uses; each variable's kind is `scalar` or `list`.
- [ ] A scalar variable (`:since`) compiles to a DuckDB parameter (`$since`), and the SQL holds
      no value.
- [ ] A list variable (`:ids`) compiles to a subquery over its Parquet file, whose path is
      bound as a parameter; `x in :ids` and `x in (1, 2)` both compile.
- [ ] The allow-list covers every group in "Expressions" (strings, numbers, dates, conditions,
      hashing, JSON, lists), and a parametrized test runs each allowed function in DuckDB on a
      one-row view.
- [ ] Anything else raises `ExpressionError`: `read_csv('x')`, `getvariable('a')`, attribute
      access, a lambda, a subquery, `__import__`, and an unknown variable.
- [ ] The `expect` rule uses the new return value, and every rule test, dataset's included,
      still passes; this is a core change, so every unit and plugin test runs.
- [ ] The DSL's functions and variables are documented for the person writing expressions,
      and this ticket's status is updated (`Status: done`, criteria ticked).
