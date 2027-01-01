"""Lake tables through DuckDB: the only place the dataset plugin imports it. An SQL fetch
(`Query`) runs where its call runs: in main for a call from main (ADR 0004), in the job's
runtime for a job's step. stats, check and reconcile run in a runtime only.

Each call gets an in-memory DuckDB connection of its own, locked in by `toft.core.sql`'s
sandbox before anything else runs on it: its only files are its spill files in the call's
temp scope, and it loads no extension and attaches no database. A table is registered as a
view over its Arrow dataset, which deltalake reads (types/delta): DuckDB's file system never
touches a lake. The statement test (one SELECT only) runs on that connection, before any
view is made. The connection is closed on every path.
"""

from __future__ import annotations

import functools
import json
import re
from collections.abc import (
    Callable,
    Collection,
    Container,
    Iterable,
    Iterator,
    Mapping,
    Sequence,
)
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import datetime
from itertools import pairwise
from typing import TYPE_CHECKING, Any, NamedTuple, Protocol

from toft.contracts import Issue
from toft.core import rules as core_rules
from toft.core import sql as core_sql
from toft.core.arrow import holds
from toft.core.errors import HandlerError
from toft.core.ids import new_id
from toft.core.packages import needs
from toft.core.rules import Connection
from toft.core.scoped_paths import ScopedPath
from toft.core.sql import (
    ident,
    reads_only_named,
    single_select,
    sql_error,
    tables_read,
    words_of,
)
from toft.core.sql_text import DUCKDB, bind_names, match_binds, names_of, placed, without_end
from toft_dataset.refs import Located, TableRef, VisibleLake, parse_table, refuse_link, scan
from toft_dataset.rulesets import no_query, not_run, rule_cannot_run
from toft_dataset.types import IN_MAIN_OR_A_RUNTIME, Needed
from toft_dataset.types.delta import damage, tables
from toft_dataset.types.duckdb import reconcile as reconcile_sql
from toft_dataset.types.duckdb import refused

if TYPE_CHECKING:
    import pyarrow as pa

    from toft.dispatch.fetch import WriteMode

DATA = core_rules.DATA  # the view stats and check read the table as; a `sql` rule reads it
# what cannot run without duckdb, and how to get it: stats, check and reconcile run in a
# runtime only; an SQL fetch runs in main too
FOR_QUALITY = Needed(
    "lake tables cannot be summarized, checked or compared",
    "stats, check and reconcile run in a runtime, which gets duckdb with the `dataset` "
    "feature: toft runtimes install RUNTIME dataset.",
)
FOR_SQL = Needed("lake tables cannot be queried with SQL", IN_MAIN_OR_A_RUNTIME)
FOR_CONTRACT = Needed("a table with a contract cannot be written", IN_MAIN_OR_A_RUNTIME)
FOR_MERGE = Needed("rows cannot be merged into a table", IN_MAIN_OR_A_RUNTIME)
INSTEAD = (  # the end of a refused query's hint
    " A lake table changes by a write: dataset.write_query puts the rows of a SELECT in one (toft "
    "dataset write-query --help), and dataset.write those of a program."
)
# how DuckDB names a failed scan of Arrow data, such as a table's: a damaged file ends one
SCAN_FAILED = "InvalidInputException"
# in the text of one, whose view it read. A query's own fault has the same type, and the query may
# read any number of tables, so nothing but the text says which it was; the view's name is
# toft's own (`Query._views`). With other words the error is SQL_ERROR, by its type
_SCAN_OF = re.compile(r"reading the stream registered as '(__lake_\d+)' failed")


def duckdb(needed: Needed = FOR_QUALITY) -> Any:
    """The driver, or NOT_INSTALLED saying what cannot run without it and how to get it."""
    with needs("duckdb", needed.cannot, needed.hint):
        import duckdb
    return duckdb


def short(name: str) -> str:
    """`name` in SQL, with no quotes where DuckDB takes it without: SQL with none in it goes into a
    command in any shell."""
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) and name.lower() not in _reserved():
        return name
    return ident(name)


@functools.cache
def _reserved() -> frozenset[str]:
    with closing(duckdb().connect()) as con:
        words = con.execute(
            "SELECT keyword_name FROM duckdb_keywords() "
            "WHERE keyword_category IN ('reserved', 'type_function')"
        ).fetchall()
    return frozenset(word for (word,) in words)


class Lake(Connection, Protocol):
    """A DuckDB connection, as the engine uses it: a rule's queries, and the views it
    registers a lake table's Arrow dataset as."""

    def register(self, view_name: str, python_object: Any, /) -> Any: ...


def sandboxed(spill: ScopedPath | None, *, errors_as_data: bool = False) -> core_sql.Stoppable[Any]:
    """A new in-memory DuckDB connection (no database file), locked in by the sandbox
    before anything else runs on it; closed again if a SET fails. Ctrl-C stops its queries. No
    folder is allowed: DuckDB allows its own spill folder in `spill` (a folder of the call's
    own; None for a call that reads no row), and nothing else."""
    folder = None if spill is None else spill.os_path_to_write()
    return core_sql.sandboxed(duckdb().connect, folder, errors_as_data=errors_as_data)


@contextmanager
def connected(
    spill: ScopedPath | None, *, errors_as_data: bool = False
) -> Iterator[core_sql.Stoppable[Any]]:
    """A sandboxed connection (`sandboxed`) for one call, closed when the block ends, on every
    path."""
    with closing(sandboxed(spill, errors_as_data=errors_as_data)) as con:
        yield con


def _register(con: Lake, found: Located, name: str, *, no_rows: bool = False) -> tables.Whole:
    """The table at its version (`@N`, else the latest) as view `name`, every data file it
    names there. `no_rows`: its columns alone, and no query of it reads a file."""
    read, rows = _rows_of(con, found, f"__files_{new_id()}")
    con.execute(f"CREATE TEMP VIEW {ident(name)} AS {rows}{' LIMIT 0' * no_rows}")
    return read


_COLUMNS_A_LOOK = 100  # that many expressions take as long as a look into one file


def _rows_of(
    con: Lake, found: Located, files: str, few_ahead: Callable[[], bool] = lambda: False
) -> tuple[tables.Whole, str]:
    """The table at its version, its data files registered as `files`, and the SELECT of its rows.

    DuckDB hands a filter on to Arrow, which passes over what a file says it has not. deltalake
    writes a merge's files with Arrow's view types, though the table's column is plain text, and
    Arrow (26) can't compare the two: the whole scan fails. So a column with texts or bytes in it
    that a file has so is read by an expression, which DuckDB filters itself. The others are
    handed on as ever. `few_ahead` is `tables.to_filter`'s.

    One expression costs next to nothing, some thousands cost a `SELECT *` seconds. A look into a
    file costs what a hundred of them do, so a wide table of few files is looked into for the
    columns that need one; of any other table each column of texts is read by one."""
    read = tables.open_whole(found)
    given = tables.to_filter(read, few_ahead)
    con.register(files, given)
    texts = {field.name for field in given.schema if holds(field.type, _text)}
    if len(given.files) * _COLUMNS_A_LOOK <= len(texts):
        texts &= tables.typed_otherwise(given)
    if not texts:
        return read, f"SELECT * FROM {ident(files)}"
    # each column by its name: DuckDB's time for `* REPLACE (...)` grows with the square of its list
    columns = ", ".join(
        f"coalesce({ident(name)}, NULL) AS {ident(name)}" if name in texts else ident(name)
        for name in given.schema.names
    )
    return read, f"SELECT {columns} FROM {ident(files)}"


def _text(type_: pa.DataType) -> bool:
    import pyarrow as pa

    return pa.types.is_string(type_) or pa.types.is_binary(type_)


@contextmanager
def _blaming(*tables_read: tables.Whole) -> Iterator[None]:
    """Queries of these tables' views. When a failed scan ends one, the table whose files can't
    be read says so (`tables.refuse_damaged_files`); DuckDB's error may be the query's own
    fault, so it stands when every row of them can be read."""
    try:
        yield
    except HandlerError as exc:
        if SCAN_FAILED in exc.message:
            for read in tables_read:
                tables.refuse_damaged_files(read)
        raise


class Version(NamedTuple):
    """The version of a table that a call read: its number, and what no other of that number has
    (`tables.version_id`)."""

    number: int
    id: str


def stats(found: Located, *, spill: ScopedPath) -> tuple[Version, list[dict[str, Any]]]:
    """DuckDB's SUMMARIZE over every row of the table, one dict per column, in JSON-safe
    values, with an exact `null_count` (SUMMARIZE's `null_percentage` rounds 1 null in 200,000
    to 0.00) and SUMMARIZE's estimate of the distinct values named `approx_distinct`: the
    table's version and its columns. A failure while the data is read is the table's
    (`_blaming`), or comes through `sql_error`: its type only, as DuckDB's message can hold a
    value."""
    import pyarrow as pa

    db = duckdb()
    with connected(spill) as con:
        read = _register(con, found, DATA)
        version = Version(read.version, tables.version_id(read))
        with _blaming(read):
            try:
                summary = _summary(db, con)
                nulls = _null_counts(con, [c["column_name"] for c in summary])
            except (db.Error, pa.ArrowException, OSError) as exc:
                raise sql_error(exc, "") from None
        return version, core_rules.json_safe([_column(c, nulls) for c in summary])


def _summary(db: Any, con: Connection) -> list[dict[str, Any]]:
    """SUMMARIZE's rows. It takes the average of a date in nanoseconds, which end in 2262 and begin
    in 1677, and fails for the usual open end, 9999-12-31: then each date is summarized as the
    moment it begins, and said as a date again."""

    def summarized(rows: str) -> list[dict[str, Any]]:
        cursor = con.execute(f"SUMMARIZE {rows}")
        names = [d[0] for d in cursor.description]
        return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]

    every = f"SELECT * FROM {ident(DATA)}"
    try:
        return summarized(every)
    except db.ConversionException:
        kinds = con.execute(f"DESCRIBE {every}").fetchall()
        dates = {name for name, kind, *_ in kinds if kind == "DATE"}
        if not dates:
            raise
    moments = ", ".join(f"{ident(d)}::TIMESTAMP AS {ident(d)}" for d in sorted(dates))
    found = summarized(f"SELECT * REPLACE ({moments}) FROM {ident(DATA)}")
    for column in found:
        if column["column_name"] in dates:
            days = {k: _TIME.sub("", column[k]) for k in _OF_DATES if column[k] is not None}
            column |= {"column_type": "DATE", **days}
    return found


_TIME = re.compile(r" [0-9:.]+$")  # the time of a moment's text
_OF_DATES = ("min", "max", "q25", "q50", "q75")  # what SUMMARIZE says of a date as a date


def _null_counts(con: Connection, columns: Sequence[str]) -> dict[str, int]:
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
    targets: Mapping[str, Located | None],
    *,
    spill: ScopedPath,
    now: datetime,
    sample: int,
    kept: bool = False,
) -> tuple[Version, list[core_rules.Verdict]]:
    """The rules over the table (view `data`), each relationship target a view of its own,
    `__to_N` (`targets` maps a rule's `to` to the table): the table's version and a verdict
    per rule. A `sql` rule sees `data` and the targets' views, no other table of any lake.
    `kept`: the rules are the table's contract."""
    with connected(spill) as con:
        read = _register(con, found, DATA)
        version = Version(read.version, tables.version_id(read))
        if kept:
            return version, _verdicts(con, found, rules, targets, read, now=now, sample=sample)
        views, others = _targets(con, targets)
        with _blaming(read, *others):
            verdicts = core_rules.evaluate(con, DATA, rules, now, sample=sample, views=views)
        return version, verdicts


def _targets(
    con: Lake,
    targets: Mapping[str, Located | None],
    optional: Container[str] = (),
    *,
    no_rows: bool = False,
) -> tuple[dict[str, str], list[tables.Whole]]:
    """Each relationship target registered, by the rule's `to`: its view's name, `__to_N` in
    the order the rules name them; and those tables. One that is not there has none, and nor has
    an `optional` one that can't be read: a rule that needs it cannot run."""
    views: dict[str, str] = {}
    opened: list[tables.Whole] = []
    for n, (to, target) in enumerate(targets.items()):
        if target is None:
            continue
        try:
            opened.append(_register(con, target, f"__to_{n}", no_rows=no_rows))
        except HandlerError:
            if to not in optional:
                raise
        else:
            views[to] = f"__to_{n}"
    return views, opened


class Finds(NamedTuple):
    """The statement that finds the rows that break a rule, as `Query` runs it: the version it
    reads of the rule's table, its SQL (None: no row breaks such a rule), and the other tables it
    reads, as they are when it runs."""

    version: Version
    sql: str | None
    others: list[str]


def finds(
    found: Located,
    place: int,
    rules: Sequence[Mapping[str, Any]],
    targets: Mapping[str, Located | None],
    *,
    now: datetime,
) -> Finds:
    """What finds the rows of `found`'s version that break the rule at `place` of its contract. It
    reads no row. The tables have the names that a query has for them (`_view`), and no other, so
    one that DuckDB reads here is one that a query of the same text can run."""
    rule = rules[place - 1]
    with connected(None) as con:
        for alias in sorted({t.ref.alias for t in (found, *targets.values()) if t is not None}):
            con.execute(f"CREATE SCHEMA {ident(alias)}")
        # the number is said in full, though the call may have left it out, and both looks are at it
        ref = replace(found.ref, version=tables.open_table(found).version())
        own = TableRef(ref.alias, f"{ref.table}@{ref.version}")
        read = _view(con, replace(found, ref=ref), "__lake", own.table)
        there: dict[str, str] = {}  # each target by the rule's `to`, as SQL
        views: dict[str, str] = {}  # and by the name that a check has for it (`_targets`)
        names: list[str] = []
        for n, (to, target) in enumerate(targets.items()):
            if target is None:
                continue
            try:
                _view(con, target, f"__lake_{n}")
            except _unreadable():
                continue  # a rule that needs it cannot run, and says so
            there[to] = refused.shown(target.ref)
            views[f"__to_{n}"] = f"SELECT * FROM {there[to]}"
            names.append(target.ref.name)
        rows = refused.shown(own)
        there |= {found.ref.name: rows}  # a rule that looks into its own table
        try:
            sql = core_rules.statement(con, place, rule, now, rows=rows, others=there, views=views)
        except core_rules.RuleNotRun as exc:
            if rule["type"] in (core_rules.RuleType.SQL, core_rules.RuleType.EXPECT):
                raise no_query(exc, found.ref.name) from None
            raise not_run(exc, found.ref.name) from None
        read_by_name = set() if sql is None else {".".join(n) for n in tables_read(con, sql)}
        others = [name for name in names if name in read_by_name]
        return Finds(Version(read.version, tables.version_id(read)), sql, others)


def contract(
    found: Located,
    new: Any,
    rules: Sequence[Mapping[str, Any]],
    targets: Mapping[str, Located | None],
    *,
    mode: WriteMode,
    keys: Sequence[str] = (),
    spill: ScopedPath | None,
    now: datetime,
    sample: int,
    no_rows: bool = False,
) -> tuple[int | None, list[core_rules.Verdict]]:
    """A table's contract over the table as a write would leave it (view `data`): for an
    append its rows and the new ones (`new`, an Arrow table or dataset), for a merge by `keys`
    what `_merged` says, else the new rows alone. The table's version now (None when there is
    none yet) and a verdict per rule. In the same sandbox as any other call's: DuckDB reads no
    file, only Arrow data. The views `data` is made of have names no rule can know: a `sql` rule
    reads what a check of the contract reads, `data` and the targets.

    `no_rows`: no row of the table or of a target is read, for whoever has only the columns of the
    new ones: a rule that can't run on them is refused as ever, and the verdicts say nothing."""
    db = duckdb(FOR_CONTRACT)
    added, current = f"__new_{new_id()}", f"__current_{new_id()}"
    with connected(spill) as con:
        con.register(added, new)
        rows, version = f"SELECT * FROM {ident(added)}", None
        read: tables.Whole | None = None
        there = tables.has_version(found)
        if there and mode != "overwrite":
            read = _register(con, found, current, no_rows=no_rows)
            version = read.version
            rows = (
                _merged(current, added, keys)
                if mode == "merge"
                else f"SELECT * FROM {ident(current)} UNION ALL BY NAME {rows}"
            )
        elif there:  # its rows go: a missing data file is no reason to refuse
            version = tables.open_table(found).version()
        try:
            con.execute(f"CREATE VIEW {ident(DATA)} AS {rows}")
        except db.Error as exc:
            raise sql_error(exc, "") from None
        how = {"now": now, "sample": sample, "no_rows": no_rows}
        return version, _verdicts(con, found, rules, targets, read, **how)


def _merged(current: str, added: str, keys: Sequence[str]) -> str:
    """The rows of view `current` as a merge of `added`'s leaves them: those whose key no new
    row has, and each new row once, or as often as `current` has its key: a merge updates them
    all. `tables.merge` finds the same keys equal."""
    same = " AND ".join(f"c.{ident(k)} IS NOT DISTINCT FROM n.{ident(k)}" for k in keys)
    return (
        f"SELECT c.* FROM {ident(current)} c ANTI JOIN {ident(added)} n ON {same} "
        f"UNION ALL BY NAME SELECT n.* FROM {ident(added)} n LEFT JOIN {ident(current)} c ON {same}"
    )


def new_keys(new: Any, keys: Sequence[str], *, spill: ScopedPath) -> tuple[int, set[str]]:
    """Of the rows a merge brings (`new`, an Arrow table or dataset): how many keys more than
    one of them has, and which of `keys` some row has no value for."""
    db = duckdb(FOR_MERGE)
    named = ", ".join(f"{ident(key)} AS k{i}" for i, key in enumerate(keys))
    nulls = ", ".join(f"coalesce(bool_or(k{i} IS NULL), false)" for i in range(len(keys)))
    with connected(spill) as con:
        con.register("rows", new)
        try:
            found = con.execute(
                f"SELECT count(*) FILTER (times > 1), {nulls} "
                f'FROM (SELECT {named}, count(*) AS times FROM "rows" GROUP BY ALL)'
            ).fetchone()
        except db.Error as exc:
            raise sql_error(exc, "") from None
    repeated, *missing = found
    return int(repeated), {k for k, null in zip(keys, missing, strict=True) if null}


def _verdicts(
    con: Lake,
    found: Located,
    rules: Sequence[Mapping[str, Any]],
    targets: Mapping[str, Located | None],
    read: tables.Whole | None,
    *,
    now: datetime,
    sample: int,
    no_rows: bool = False,
) -> list[core_rules.Verdict]:
    """The verdicts of `found`'s own contract over view `data`, which a relationship rule that
    names the table itself reads too. One that cannot run is named by its place, and refuses
    the call only at level `error` (`rule_cannot_run`), unless the table is to blame: `data`
    has its rows (`read`) and one of its files is damaged."""

    def unable(exc: core_rules.RuleNotRun) -> core_rules.Verdict:
        if read is not None and SCAN_FAILED in exc.safe:
            tables.refuse_damaged_files(read)
        return rule_cannot_run(exc, found.ref.name)

    needed = {r["to"] for r in rules if "to" in r and r["level"] == core_rules.RuleLevel.ERROR}
    views, others = _targets(con, targets, targets.keys() - needed, no_rows=no_rows)
    with _blaming(*others):
        return core_rules.evaluate(
            con,
            DATA,
            rules,
            now,
            sample=sample,
            views={found.ref.name: DATA, **views},
            unable=unable,
        )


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
    with connected(spill) as con:
        lefts = _register(con, left, reconcile_sql.LEFT)
        rights = _register(con, right, reconcile_sql.RIGHT)
        with _blaming(lefts, rights):
            got = reconcile_sql.compare(
                con,
                keys=keys,
                group_by=group_by,
                measures=measures,
                exclude=exclude,
                tolerance=tolerance,
                sample=sample,
            )
        return lefts.version, rights.version, got


class Reads(NamedTuple):
    """What a statement reads, by its text alone: the lakes, by alias, and the tables that it names,
    each as it names it, folded (`sales.orders`, `sales.orders@3`). `all`: it may read any other
    too, and the lakes are all there are."""

    lakes: tuple[str, ...]
    tables: frozenset[str]
    all: bool

    def newest_of(self, table: str) -> bool:
        """Whether it may read `table` as it is now."""
        return self.all or table in self.tables


def reads(sql: str, lakes: Collection[str]) -> Reads:
    """What `sql` reads of `lakes`, which are all that it can see, by their aliases. No lake is
    looked into; a text that is not one SELECT is refused."""
    with connected(None, errors_as_data=True) as con:
        _one_select(con, sql)
        return _reads(con, sql, lakes, tables_read(con, sql))


def _reads(
    con: Lake, sql: str, lakes: Collection[str], read_by_name: Iterable[tuple[str, str]]
) -> Reads:
    named = [(schema.casefold(), name.casefold()) for schema, name in read_by_name]
    every = not reads_only_named(con, sql, lakes)
    seen = sorted(lakes) if every else sorted({schema for schema, _ in named} & set(lakes))
    return Reads(tuple(seen), frozenset(f"{schema}.{name}" for schema, name in named), every)


def _one_select(con: core_sql.Stoppable[Any], sql: str) -> None:
    """Refuse a `sql` that DuckDB cannot read, with the place, or that is not one SELECT."""
    try:
        con.extract_statements(sql)
    except duckdb(FOR_SQL).ParserException as exc:
        raise refused.unread(exc, sql) from None
    single_select(con, sql, instead=INSTEAD)


# the parts of DuckDB's plan that hand on each row as it comes. Any other gathers them first
_HAND_ON = frozenset(
    {"PROJECTION", "FILTER", "STREAMING_LIMIT", "STREAMING_WINDOW", "UNION", "UNNEST"}
)
_JOINS = frozenset({"HASH_JOIN", "NESTED_LOOP_JOIN", "CROSS_PRODUCT", "BLOCKWISE_NL_JOIN"})
_SCAN = "PYTHON_ARROW_SCAN"


class Query:
    """One SELECT over the tables of `lakes`, each that it names a view "<alias>"."<table>" at
    its latest version, on a sandboxed connection of its own that spills into `spill`; and over
    each older version that it names, a view "<alias>"."<table>@<N>". The version is a part of
    the name, so no statement can name one and read another. DuckDB is given the values of `binds`
    (`$region`) beside the text: they are never a part of it, and no error says one. `versions`
    (each view's table version), `read` (those the statement names), `version_ids` (what tells the
    version of each of these from another of its number) and `skipped` (TABLE_SKIPPED warnings)
    fill in as it opens."""

    def __init__(
        self,
        sql: str,
        lakes: Sequence[VisibleLake],
        *,
        binds: Mapping[str, Any],
        spill: ScopedPath | None,
        size: int,
    ) -> None:
        self.sql = sql
        self.binds = binds  # by the names the caller gave, and as the text declares them once run
        self.lakes = lakes
        # a folder of the call's own: DuckDB's only files, its spill files. None: it makes no row
        self.spill = spill
        self.size = size
        # "alias.table", or "alias.table@N" where the statement names N: the version its view reads
        self.versions: dict[str, int] = {}
        # those of `versions` that the statement names: a level may have a thousand tables
        self.read: tuple[str, ...] = ()
        self.version_ids: dict[str, str | None] = {}  # None: its log does not tell it
        self.skipped: list[Issue] = []
        self._made: dict[str, tables.Whole] = {}  # what each view is registered as: its table
        self._hands_on = False  # its rows, as they are read (`_rows_go_on`), once it runs

    def batches(self) -> Iterator[pa.RecordBatch]:
        """The rows in batches of up to `size`; one empty batch with the columns when there
        are none. The statement test runs first, on the query's own connection; the reader
        and then the connection close when this generator does, on every path."""
        with self._asked(self._reader) as (con, reader):
            try:
                yield from self._rows(duckdb(FOR_SQL), con, reader)
            finally:
                con.run(lambda _: reader.close())

    def columns(self) -> pa.Schema:
        """The columns of its rows, each with the type that a batch has it in. It makes no row, and
        fails where `batches` would before its first one."""
        with self._asked(self._columns) as (_, found):
            return found

    @contextmanager
    def _asked[T](self, ask: Callable[[Any], T]) -> Iterator[tuple[core_sql.Stoppable[Any], T]]:
        """What `ask` gives of DuckDB's connection once the query can run on it: it is one SELECT,
        its binds have their values, and its tables are there. An error of `ask` is the query's."""
        import pyarrow as pa

        db = duckdb(FOR_SQL)
        tables.deltalake()  # NOT_INSTALLED now, not as a skipped table for every table
        # the place of a mistake in a person's SQL is only in an error that comes as data
        with connected(self.spill, errors_as_data=True) as con:
            _one_select(con, self.sql)  # before any lake is read: refused, nothing opened
            names = bind_names(self.sql, DUCKDB)
            self.binds = match_binds(names, self.binds, platform=DUCKDB, of="the query")
            views = self._views(con)
            try:
                given = con.run(ask)
            except (db.Error, pa.ArrowException, OSError) as exc:
                raise self._unread(exc) or self._wrong(db, con, exc, views) from None
            yield con, given

    def _relation(self, db: Any, sql: str) -> Any:
        values = {"params": dict(self.binds)} if self.binds else {}
        return db.sql(sql, **values)

    def _reader(self, db: Any) -> pa.RecordBatchReader:
        """The rows as DuckDB makes them, none before it is asked for."""
        self._hands_on = self._rows_go_on(db)
        return self._relation(db, self.sql).to_arrow_reader(self.size)

    def _rows_go_on(self, db: Any) -> bool:
        """Whether rows go to who asks for them as they are read, by DuckDB's plan, which takes some
        2 ms: then a scan runs ahead of who takes them, and holds all that it has read. What sums up
        its rows or sorts them takes them as fast as they come."""
        values = (dict(self.binds),) if self.binds else ()
        ((_, plan),) = db.execute(f"EXPLAIN (FORMAT JSON) {self.sql}", *values).fetchall()
        try:
            left = json.loads(plan)
        except RecursionError:
            return False
        while left:
            part = left.pop()
            if part["name"] == _SCAN:
                return True
            if part["name"] in _HAND_ON:
                left += part["children"]
            elif part["name"] in _JOINS:  # the rows of its second are all held
                left += part["children"][:1]
        return False

    def _columns(self, db: Any) -> pa.Schema:
        """DuckDB makes none of the rows of a `LIMIT 0`, which it puts round the text: none can
        stand behind a `;`. It names the second column of a name otherwise in one, which `batches`
        gives as the query does."""
        import pyarrow as pa

        query = self._relation(db, without_end(self.sql, DUCKDB))
        with closing(query.limit(0).to_arrow_reader(1)) as reader:
            fields = zip(query.columns, reader.schema, strict=True)
            return pa.schema([field.with_name(name) for name, field in fields])

    def _error(self, exc: BaseException) -> HandlerError:
        return sql_error(exc, self.sql, self.binds.values())

    def _rows(
        self, db: Any, con: core_sql.Stoppable[Any], reader: pa.RecordBatchReader
    ) -> Iterator[pa.RecordBatch]:
        """The batches of `reader`. A failure while they stream (a value that does not cast)
        comes through Arrow with DuckDB's message, which can hold the value: `sql_error` keeps
        only its type, or DuckDB's kind."""
        import pyarrow as pa

        batches = iter(reader)
        empty = True
        while True:
            try:
                batch = con.run(lambda _: next(batches, None))
            except (db.Error, pa.ArrowException, OSError) as exc:
                raise self._unread(exc) or self._error(exc) from None
            if batch is None:
                break
            empty = False
            yield batch
        if empty:  # the verbs keep the columns from it
            yield pa.RecordBatch.from_pylist([], schema=reader.schema)

    def _wrong(
        self, db: Any, con: core_sql.Stoppable[Any], exc: BaseException, views: list[TableRef]
    ) -> HandlerError:
        """What is wrong with the query (`refused.wrong_sql`), when it is its text."""
        if not isinstance(exc, db.CatalogException | db.BinderException):
            return self._error(exc)
        written = {part for name in names_of(self.sql, DUCKDB) for part in name.parts}
        named = {part.partition("@")[0] for part in written}
        columns = [
            field.name
            for read in self._made.values()
            if read.found.ref.table.casefold() in named
            for field in read.table.schema().fields
        ]
        return refused.wrong_sql(con, exc, self.sql, self.binds, views, columns)

    def _unread(self, exc: BaseException) -> HandlerError | None:
        """What is wrong with the table whose files `exc` says could not be read; None when it
        says nothing of the kind, or every row of the table can be read: nobody puts an older copy
        over a whole table."""
        named = _SCAN_OF.search(words_of(exc))
        read = self._made.get(named[1]) if named else None
        if read is not None:
            try:
                tables.refuse_damaged_files(read)
            except HandlerError as damaged:
                return damaged
        return None

    def _views(self, con: Lake) -> list[TableRef]:
        """Each table that the query names as a view "<alias>"."<table>", and every table when it
        may look at others too (`SHOW TABLES`): to open one takes some 10 ms, and a level may have
        a thousand. A table that cannot be read, or an entry that cannot be tested (a link out of
        its lake), is left out, with a warning naming it and the error's code or type, so one
        broken table does not break every query. The versions that the query names come first: it
        is refused before any other table is opened when one can't be read. The tables that a
        query may name are returned, by alias then table."""
        unreadable = _unreadable()
        unread: set[TableRef] = set()
        found: list[Located] = []
        older: dict[str, Located] = {}
        read_by_name = tables_read(con, self.sql)
        read = _reads(con, self.sql, {lake.alias for lake in self.lakes}, read_by_name)
        named = set(read.tables)

        def needed(ref: TableRef) -> bool:
            return read.newest_of(ref.name.casefold())

        for lake in self.lakes:
            names, skipped = scan(lake.root)
            found += [lake.table(name) for name in names]
            left_out = {TableRef(lake.alias, name): why for name, why in skipped.items()}
            self.skipped += [_skipped(ref, why) for ref, why in left_out.items() if needed(ref)]
            older |= self._older(lake, {*names, *skipped}, read_by_name)
        for alias in sorted({f.ref.alias for f in (*found, *older.values())}):
            con.execute(f"CREATE SCHEMA {ident(alias)}")
        opened: dict[str, tables.Whole] = {}
        for n, (name, table) in enumerate(older.items(), start=len(found)):
            whole = self._view_of_older(con, table, f"__lake_{n}", name)
            opened[f"{table.ref.name}@{whole.version}"] = whole
        for n, table in enumerate(found):
            if not needed(table.ref):
                continue
            try:
                whole = self._view(con, table, f"__lake_{n}")
                opened[table.ref.name] = whole
            except unreadable as exc:
                self.skipped.append(_skipped(table.ref, exc))
                unread.add(table.ref)
        self.versions = {name: whole.version for name, whole in opened.items()}
        named |= {f"{x.ref.name}@{x.ref.version}" for x in older.values()}  # written `orders@01`
        self.read = tuple(name for name in sorted(self.versions) if name in named)
        self.version_ids = {name: _version_id(opened[name]) for name in self.read}
        views = {table.ref for table in found} - unread
        return sorted(views, key=lambda ref: (ref.alias, ref.table))

    def _view(
        self, con: Lake, found: Located, registered: str, name: str | None = None
    ) -> tables.Whole:
        read = _view(con, found, registered, name, few_ahead=lambda: self._hands_on)
        self._made[registered] = read
        return read

    def _older(
        self, lake: VisibleLake, there: Container[str], read_by_name: Sequence[tuple[str, str]]
    ) -> dict[str, Located]:
        """The versions of the lake's tables that the query names (`sales."orders@3"`), by that
        name as DuckDB finds it, in any case. A name whose table the lake has not is DuckDB's to
        refuse, as any other unknown table."""
        found = {}
        for schema, written in read_by_name:
            table, at, _ = written.casefold().partition("@")
            if at and schema.casefold() == lake.alias and table in there:
                name = f"{lake.alias}.{written.casefold()}"
                try:
                    found[name] = lake.table(table, parse_table(name).version)
                except HandlerError as exc:
                    raise self._refused_version(exc, name) from None
        return found

    def _view_of_older(self, con: Lake, found: Located, registered: str, name: str) -> tables.Whole:
        """A version that the query names, as the view `name`. One that can't be read refuses the
        query: it is no table that a query may do without."""
        try:
            refuse_link(found.path, found.ref.name)
            return self._view(con, found, registered, name.partition(".")[2])
        except _unreadable() as exc:
            why = exc if isinstance(exc, HandlerError) else damage.why_unopened(found, exc)
            raise self._refused_version(why, name) from None

    def _refused_version(self, error: HandlerError, name: str) -> HandlerError:
        """`error` about the version that the query names `name`, with the place where it does."""
        alias, _, table = name.partition(".")
        error = refused.wrong_version(error, alias)
        at = next(
            (
                named.start
                for named in names_of(self.sql, DUCKDB)
                if (alias, table) in pairwise(named.parts)
            ),
            None,
        )
        return error if at is None else placed(error, self.sql, DUCKDB, at)


def _version_id(read: tables.Whole) -> str | None:
    """`tables.version_id`; None when the log does not tell it: the rows are read all the same."""
    try:
        return tables.version_id(read)
    except HandlerError:
        return None


def _view(
    con: Lake,
    found: Located,
    registered: str,
    name: str | None = None,
    few_ahead: Callable[[], bool] = lambda: False,
) -> tables.Whole:
    """The table at its version as view "<alias>"."<name>" (the table's own name by default),
    over the Arrow dataset registered as `registered`."""
    read, rows = _rows_of(con, found, registered, few_ahead)
    view = refused.shown(TableRef(found.ref.alias, name or found.ref.table))
    con.execute(f"CREATE VIEW {view} AS {rows}")
    return read


def _unreadable() -> tuple[type[BaseException], ...]:
    """What reading a table into a view can raise when the table, not the code, is at fault:
    toft's own (a damaged log or a missing file: TABLE_UNREADABLE), deltalake's, Arrow's, the
    file system's and DuckDB's (two folders whose names differ only in case)."""
    import pyarrow as pa

    return (
        HandlerError,
        tables.deltalake().exceptions.DeltaError,
        pa.ArrowException,
        OSError,
        duckdb(FOR_SQL).Error,
    )


def _skipped(ref: TableRef, exc: BaseException) -> Issue:
    """TABLE_SKIPPED, naming the table and the error's code or type, never its message: a
    driver's can hold a value."""
    why = exc.code if isinstance(exc, HandlerError) else type(exc).__name__
    return Issue(
        "TABLE_SKIPPED",
        f"{ref.name} cannot be read, so the query cannot see it ({why})",
        f"The other tables were queried. See what is wrong with: toft dataset fetch-one {ref.name}",
    )
