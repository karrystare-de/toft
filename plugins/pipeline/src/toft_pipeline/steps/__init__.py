"""The ops a pipeline's steps may be. Importing the package registers them, each group from a
module of its own:

- `lakes`: `lake`, `write`
- `columns`: `select`, `drop`, `rename`, `reorder`, `map`, `add`, `cast`
- `cleaning`: `trim`, `blank_to_null`, `fill_null`, `standardize_case`, `dedupe`, `drop_empty_rows`
- `rows`: `filter`, `sort`, `limit`, `top_n`, `sample`
- `joining`: `join`, `union`, `lookup`
- `query`: `sql`
- `checks`: `check`

An op is a `Params` class, whose docstring is its help, and up to two functions: one that gives the
columns that come out and refuses an arg that names none of its input's, and one that writes the
SELECT. `shared.sql_op` puts them together, so what is refused when a pipeline is saved is refused
in a run and in a direct function too, once the columns are known there.

Every op keeps the order of its input's rows, or says which order it gives (`shared.numbered`).

Light: no driver."""

from __future__ import annotations

from toft_pipeline.steps import checks, cleaning, columns, joining, lakes, query, rows

__all__ = ["checks", "cleaning", "columns", "joining", "lakes", "query", "rows"]
