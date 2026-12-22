"""Lake tables through DuckDB: the only place the dataset plugin imports it. It runs in a
runtime only (stats, check and reconcile), never in main.

Each call gets an in-memory DuckDB connection of its own, locked in by `toft.core.sql`'s
sandbox before anything else runs on it: its only files are its spill files in the call's
temp scope, and it loads no extension and attaches no database. A table is registered as a
view over its Arrow dataset, which deltalake reads (types/delta): DuckDB's file system never
touches a lake. The connection is closed on every path.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from toft.core import rules as core_rules
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.scoped_paths import ScopedPath
from toft.core.sql import sandbox_statements, sql_error
from toft_dataset.refs import Located
from toft_dataset.types.delta import tables
from toft_dataset.types.duckdb import reconcile as reconcile_sql
from toft_dataset.types.duckdb.sqltext import ident

DATA = core_rules.DATA  # the view stats and check read the table as; a `sql` rule reads it


def duckdb() -> Any:
    try:
        import duckdb
    except ModuleNotFoundError as exc:
        if exc.name != "duckdb":  # duckdb is there; something it imports is not
            raise
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "NOT_INSTALLED",
            "duckdb is not installed, so lake tables cannot be summarized, checked or compared",
            "stats, check and reconcile run in a runtime, which gets duckdb with the `dataset` "
            "feature: toft runtimes install RUNTIME dataset.",
        ) from None
    return duckdb


def sandboxed(spill: ScopedPath) -> Any:
    """A new in-memory DuckDB connection (no database file), locked in by the sandbox
    before anything else runs on it; closed again if a SET fails. No folder is allowed:
    DuckDB allows its own spill folder in `spill` (a folder of the call's own), and nothing
    else."""
    db = duckdb()
    con = db.connect()
    try:
        for statement in sandbox_statements([], spill.os_path_to_write()):
            con.execute(statement)
    except BaseException:
        con.close()
        raise
    return con


def _register(con: Any, found: Located, name: str) -> int:
    """The table at its version (`@N`, else the latest) as view `name`, every data file it
    names there (`refuse_missing_files`); that version."""
    table = tables.open_table(found)
    tables.refuse_missing_files(found, table)
    con.register(name, table.to_pyarrow_dataset())
    return table.version()


def stats(found: Located, *, spill: ScopedPath) -> tuple[int, list[dict[str, Any]]]:
    """DuckDB's SUMMARIZE over every row of the table, one dict per column, in JSON-safe
    values, with an exact `null_count` (SUMMARIZE's `null_percentage` rounds 1 null in 200,000
    to 0.00) and SUMMARIZE's estimate of the distinct values named `approx_distinct`: the
    table's version and its columns. A failure while the data is read (a file gone, a value
    that cannot be read) comes through `sql_error`: its type only, as DuckDB's message can
    hold a value."""
    import pyarrow as pa

    db = duckdb()
    con = sandboxed(spill)
    try:
        version = _register(con, found, DATA)
        try:
            cursor = con.execute(f"SUMMARIZE SELECT * FROM {ident(DATA)}")
            names = [d[0] for d in cursor.description]
            summary = [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
            nulls = _null_counts(con, [c["column_name"] for c in summary])
        except (db.Error, pa.ArrowException, OSError) as exc:
            raise sql_error(exc) from None
        return version, core_rules.json_safe([_column(c, nulls) for c in summary])
    finally:
        con.close()


def _null_counts(con: Any, columns: Sequence[str]) -> dict[str, int]:
    """Each column's nulls, counted exactly: one aggregate over every row for all of them."""
    if not columns:
        return {}
    counts = ", ".join(f"count(*) - count({ident(c)})" for c in columns)
    row = con.execute(f"SELECT {counts} FROM {ident(DATA)}").fetchone()
    return dict(zip(columns, row, strict=True))


def _column(summary: Mapping[str, Any], nulls: Mapping[str, int]) -> dict[str, Any]:
    """A SUMMARIZE row as stats reports it: its distinct estimate named as one, and the exact
    null count in place of the rounded percentage."""
    column = {k: v for k, v in summary.items() if k not in ("approx_unique", "null_percentage")}
    column["approx_distinct"] = summary["approx_unique"]
    column["null_count"] = nulls[summary["column_name"]]
    order = (*_STATS_ORDER, *(k for k in column if k not in _STATS_ORDER))
    return {k: column[k] for k in order if k in column}


_STATS_ORDER = (
    "column_name", "column_type", "min", "max", "approx_distinct", "avg", "std", "q25", "q50",
    "q75", "count", "null_count",
)  # fmt: skip


def check(
    found: Located,
    rules: Sequence[Mapping[str, Any]],
    targets: Mapping[str, Located],
    *,
    spill: ScopedPath,
    now: datetime,
    sample: int,
) -> tuple[int, list[core_rules.Verdict]]:
    """The rules over the table (view `data`), each relationship target a view of its own,
    `__to_N` (`targets` maps a rule's `to` to the table): the table's version and a verdict
    per rule. A `sql` rule sees `data` and the targets' views, no other table of any lake."""
    con = sandboxed(spill)
    try:
        version = _register(con, found, DATA)
        views: dict[str, str] = {}
        for n, (to, target) in enumerate(targets.items()):
            views[to] = f"__to_{n}"
            _register(con, target, views[to])
        return version, core_rules.evaluate(con, DATA, rules, now, sample=sample, views=views)
    finally:
        con.close()


def reconcile(
    left: Located,
    right: Located,
    *,
    keys: Sequence[str],
    group_by: Sequence[str],
    measures: Sequence[str],
    exclude: Sequence[str],
    tolerance: float,
    spill: ScopedPath,
    sample: int,
) -> tuple[int, int, reconcile_sql.Comparison]:
    """The two tables, each at its version, as views `__left` and `__right` (so one table
    at two versions works), compared: both versions and the comparison."""
    con = sandboxed(spill)
    try:
        left_version = _register(con, left, reconcile_sql.LEFT)
        right_version = _register(con, right, reconcile_sql.RIGHT)
        got = reconcile_sql.compare(
            con,
            keys=keys,
            group_by=group_by,
            measures=measures,
            exclude=exclude,
            tolerance=tolerance,
            sample=sample,
        )
        return left_version, right_version, got
    finally:
        con.close()
