"""The ops a pipeline's steps may be. Importing the package registers them, each group from a
module of its own:

- `sources`: `file`, `source`, `api`
- `lakes`: `lake`, `write`
- `columns`: `select`, `drop`, `rename`, `reorder`, `map`, `add`, `cast`
- `cleaning`: `trim`, `blank_to_null`, `fill_null`, `standardize_case`, `dedupe`, `drop_empty_rows`
- `rows`: `filter`, `sort`, `limit`, `top_n`, `sample`
- `joining`: `join`, `union`, `lookup`
- `shape`: `group_by`, `pivot`, `unpivot`, `explode`
- `analytics`: `window`, `ratio_to_total`, `pct_change`, `cagr`
- `json`: `json_flatten`, `json_explode`
- `xml`: `xml_get`, `xml_explode`
- `query`: `sql`
- `slices`: `slice`, `var`
- `checks`: `check`

An op is a `Params` class, whose docstring is its help, and up to two functions: one that gives the
columns that come out and refuses an arg that names none of its input's, and one that writes the
SELECT. `shared.sql_op` puts them together (`shared.expression_op` for an op with expressions), so
what is refused when a pipeline is saved is refused in a run and in a direct function too, once the
columns are known there.

What two types have in common, and which values one holds, is said in `types` alone: a step gives a
value as it is or an error, where DuckDB would round it.

Every op keeps the order of its input's rows, or says which order it gives (`shared.numbered`).

Light: no driver."""

from __future__ import annotations

from toft_pipeline.steps import (
    analytics,
    checks,
    cleaning,
    columns,
    joining,
    json,
    lakes,
    query,
    rows,
    shape,
    slices,
    sources,
    xml,
)

__all__ = [
    "analytics",
    "checks",
    "cleaning",
    "columns",
    "joining",
    "json",
    "lakes",
    "query",
    "rows",
    "shape",
    "slices",
    "sources",
    "xml",
]
