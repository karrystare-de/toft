"""DuckDB for a run's steps. This folder is the only place the pipeline plugin imports it:
`tables` runs the same SELECTs on Arrow tables in memory, for direct functions, with what is
shared here (`limited`, `columns_of`, `ran`), and `batches` a step in Python on either.

A step's rows are a Parquet file in the run's temp scope, never a table: DuckDB writes the file
as it reads the step's inputs (`COPY ... TO`), so no step is held in memory.

A step's SELECT runs on an in-memory DuckDB of its own, locked in by `toft.core.sql`'s sandbox
before anything else runs on it. It has a view for each input the step declares, and for each
temporary table its SQL names, and may open the files of those and of the list variables it names,
the step's own and its spill files: no other step's, whatever the SQL finds out, as the step's
level comes from what it names alone. It loads no extension and attaches no file. toft's own SQL,
which reads a step's columns and first rows, runs on one more, which may open the run's files."""

from __future__ import annotations

import dataclasses
import itertools
import os
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from toft.core.arrow import retyped, structs
from toft.core.checkout import INSTALL
from toft.core.dsl import LIST_COLUMN, Compiled, TypeOf
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import needs
from toft.core.rules import Verdict, evaluate, json_safe
from toft.core.scoped_paths import ScopedPath
from toft.core.sql import (
    Look,
    RaisedError,
    Stoppable,
    ident,
    literal,
    names_written,
    sandboxed,
    single_select,
    sql_error,
    wide_type,
)
from toft_pipeline._common import views
from toft_pipeline.ops import Check
from toft_pipeline.types.duckdb.variables import exactly, typed
from toft_pipeline.values import list_column

if TYPE_CHECKING:
    import pyarrow as pa

# the most a sample row's value shows of a long text or list; the console's page tells by it, and by
# the "…" of `_short`, that the value is cut (`SAMPLE_CHARS` in toft.console.screens.verdicts)
SAMPLE_CHARS = 200
IN_MAIN_OR_A_RUNTIME = (
    f"{INSTALL}. A runtime gets it with the `pipeline` feature: "
    "toft runtimes install RUNTIME pipeline"
)
# A step's file: a row group ends at this many bytes of rows, as its reader holds one at a time
_AS_PARQUET = "(FORMAT parquet, ROW_GROUP_SIZE_BYTES '16MiB')"
_WORK = "sql"  # a folder of the run's own for a step's spill files; no step's file is called so


# How DuckDB says that the values after `in` are of another type, which it converts for `=` alone
_OTHER_TYPE = "in IN/ANY/ALL clause"
_AS_THEY_ARE = (
    "`in` compares values as they are, and a text is no date and no number. Make the column text "
    "in a `cast` step before this one, or give the list values of the column's type: a document "
    "holds no date, and p.run(days=[datetime.date(2026, 3, 1)]) gives one."
)

# How DuckDB says that it could not delete a spill file it was done with. On Windows a file that
# another program holds open (a virus scanner, a backup) can't be deleted, and DuckDB then fails
# the query, though it needs nothing of that file
_HELD = "IO Error: Failed to delete file"
SPILL_FILE_IN_USE = "SPILL_FILE_IN_USE"
_TRIES = 3  # for a step whose query failed so: it only reads, and its scanner has moved on
MORE_MEMORY = (
    "The step's DuckDB ran out of memory, or the disk with the run's temp folder is full. Read "
    "fewer or narrower columns before this step, or give it more memory or fewer threads, as "
    "each thread holds rows of its own: toft.init(pipeline=PipelineConfig(memory_bytes=N, "
    "threads=M))."
)


@contextmanager
def opened(folder: ScopedPath, *, memory_bytes: int, threads: int) -> Iterator[StepFiles]:
    """The files of a run's steps, over `folder`, its temp scope; DuckDB is closed when the
    block ends, on every path, so Windows can remove them. It takes `memory_bytes` and
    `threads` at most: its own limit is most of the machine's memory, and for wide rows it
    uses what it may."""
    with needs("duckdb", "a pipeline cannot run", IN_MAIN_OR_A_RUNTIME):
        import duckdb
    limits = limited(memory_bytes, threads)
    (folder / _WORK).mkdir()

    def connect(temp: Path, folders: Sequence[Path], files: Sequence[Path]) -> Stoppable[Any]:
        return sandboxed(lambda: duckdb.connect(config=limits), temp, folders, files)

    path = folder.os_path_to_write()
    with closing(connect(path, [path], [])) as con:
        work = (folder / _WORK).os_path_to_write()
        yield StepFiles(con, lambda files: connect(work, [], files), folder)


def limited(memory_bytes: int, threads: int) -> dict[str, str]:
    """The settings of a DuckDB that runs a step's SELECT, in a run or in a direct function."""
    return {
        "memory_limit": f"{memory_bytes // 2**20}MiB",
        "threads": str(min(threads, os.cpu_count() or threads)),
        # by them COPY knows that a column holds no null now, and marks it required in the file;
        # a lake table keeps that, and refuses the next day's null
        "disabled_optimizers": "statistics_propagation",
        "arrow_lossless_conversion": "true",  # else a UUID and JSON are plain text to Arrow
    }


def plain_bool(type_: pa.DataType) -> pa.DataType:
    """`type_`, or the plain type of a boolean, which comes with the lossless conversion as a number
    that is called one."""
    import pyarrow as pa

    return pa.bool_() if type_ == pa.bool8() else type_


def _in_a_file(type_: pa.DataType) -> pa.DataType:
    """`type_` as `plain_bool` has it, and for a TIMETZ, which comes with the lossless conversion as
    bytes of DuckDB's own, the time in UTC that a file has."""
    import pyarrow as pa

    of_duckdb = isinstance(type_, pa.OpaqueType) and type_.type_name == "time_tz"
    return pa.time64("us") if of_duckdb else plain_bool(type_)


class StepFiles:
    """The rows of a run's steps, each step's a Parquet file in the run's temp scope: made by
    its SELECT (`make`), or by something else and then shown (`show`). A failed query is a
    `HandlerError` that keeps no row's value."""

    def __init__(
        self, con: Any, alone: Callable[[Sequence[Path]], Stoppable[Any]], folder: ScopedPath
    ) -> None:
        self._con = con  # for toft's own SQL only
        self._alone = alone  # a connection that may open the files it is given, and no other
        self._folder = folder
        self._files: dict[str, str] = {}  # by the step's id
        self._lists: dict[str, Path] = {}  # by the variable's name
        self._types: dict[str, str] = {}  # of one value, by the variable's name

    def make(
        self,
        query: Compiled,
        values: Mapping[str, Any],
        file: str,
        inputs: Sequence[str],
        tables: Sequence[str] = (),
    ) -> int:
        """Run a step's SELECT over `inputs`, the steps it declares, into the new file `file`;
        how many rows it has. Each is a view called as its step, and as `views` calls it, and each
        of the temporary `tables` it names is one called as the table. `values` holds every
        parameter's (a variable's, a lookup's): only those `query` names are bound, and of the
        lists' files (`keep_list`) it may open the ones it names. Its SQL is read as exactly one
        SELECT first, so no text a step takes from its owner ends the COPY round it."""
        target = (self._folder / file).os_path_to_write()
        lists = {name: self._lists[name] for name in query.lists}
        bound = {name: values[name] for name in query.values}
        query = self._typed(query, bound)

        def copied(con: Stoppable[Any]) -> int:
            made = with_lists(con, query, lists, bound)
            columns_of(con, made, bound)
            # newlines around the SQL: a trailing `-- comment` must not swallow the bracket
            copy = f"COPY (\n{made.sql}\n) TO {literal(str(target))} {_AS_PARQUET}"
            _, rows = ran(con, copy, bound, query.raises)
            return int(rows[0][0])

        return self._over(inputs, copied, [target, *lists.values()], tables)

    def _typed(self, query: Compiled, bound: Mapping[str, Any]) -> Compiled:
        """`query` with what a slice cut read as its column's type, and a whole number past 64 bits
        as one that a file keeps every digit of."""
        wide = {name: wide_type(bound.get(name)) for name in query.scalars}
        types = {name: type_ for name, type_ in wide.items() if type_}
        types |= {name: self._types[name] for name in query.scalars if name in self._types}
        return dataclasses.replace(query, sql=typed(query.sql, types))

    def type_of(self, step: str, values: Mapping[str, Any]) -> TypeOf:
        """What says the type of a part of an expression over the rows of `step`, with the variables
        and lookups it names as `make` binds them."""

        def asked(part: Compiled) -> str:
            source, lists = self._source(step), {name: self._lists[name] for name in part.lists}
            bound = {name: values[name] for name in part.values}
            bound |= {name: str(file) for name, file in lists.items()}
            files = [source, *lists.values()]
            return type_of(self._con, self._typed(part, bound), _read(source), bound, files)

        return asked

    def look(self, step: str) -> Look:
        """What gives the rows of a SELECT of toft's own over the view of `step`: a few, which are
        held in memory."""
        return lambda sql: self._over([step], lambda con: ran(con, sql)[1])

    def _over[T](
        self,
        inputs: Sequence[str],
        work: Callable[[Stoppable[Any]], T],
        files: Sequence[Path] = (),
        tables: Sequence[str] = (),
    ) -> T:
        """What `work` gives on a DuckDB of its own that has a view for each of `inputs`, called as
        its step and as `views` calls it, and for each of `tables`, and may open their files and
        `files`. It is done again when another program held a spill file open."""
        sources = {step: self._source(step) for step in (*inputs, *tables)}
        by_place = dict(zip(views(len(inputs)), inputs, strict=True))
        for tried in itertools.count(1):
            with closing(self._alone([*sources.values(), *files])) as con:
                for step, source in sources.items():
                    ran(con, f"CREATE VIEW {ident(step)} AS SELECT * FROM {_read(source)}")
                for view, step in by_place.items():
                    if view not in sources:  # a step called so is that input (`validation`)
                        ran(con, f"CREATE VIEW {ident(view)} AS SELECT * FROM {ident(step)}")
                try:
                    return work(con)
                except HandlerError as exc:
                    if exc.code != SPILL_FILE_IN_USE or tried == _TRIES:
                        raise
        raise AssertionError  # the count never ends

    def verdicts(self, check: Check, inputs: Sequence[str]) -> list[Verdict]:
        """Whether the rows of a check's one input keep each of its rules."""
        return self._over(inputs, lambda con: verdicts(con, check))

    def keep_list(self, name: str, values: Sequence[Any]) -> None:
        """Write the values of the list variable `name` to a file of its own, whose one column is
        what an expression reads. No step's file has its name: an id starts with a letter."""
        import pyarrow as pa
        import pyarrow.parquet as pq

        file = self._folder / f"_{name}.parquet"
        pq.write_table(pa.table({LIST_COLUMN: list_column(values)}), file.os_path_to_write())
        self._lists[name] = file.os_path_to_read()

    def take_list(self, name: str, step: str) -> None:
        """Take the file of `step`, whose one column is what an expression reads, for the values of
        the list variable `name`."""
        self._lists[name] = self._source(step)

    def has_list(self, name: str) -> bool:
        return name in self._lists

    def first_of(self, name: str, most: int) -> tuple[list[Any], int]:
        """The first `most` values of the list variable `name`, as `sample` gives a row's, and how
        many it has."""
        rows = _read(self._lists[name])
        _, held = ran(self._con, f"SELECT * FROM {rows} LIMIT {int(most)}")
        _, ((count,),) = ran(self._con, f"SELECT count(*) FROM {rows}")
        return [self.shown(value) for (value,) in held], int(count)

    def keep_type(self, name: str, type_: str) -> None:
        """Read the one value of the variable `name` as `type_`, its column's. A text stays the
        parameter it is, which DuckDB compares with a date as it does a text in the SQL."""
        if type_ != "VARCHAR":
            self._types[name] = type_

    def value(self, step: str, name: str) -> Any:
        """The one value of `step`, for the variable `name`. A step's SQL is bound to a value of
        Python's, so one that it can't hold as it is (a time to the nanosecond, a list) is
        refused."""
        rows, column = _read(self._source(step)), ident(LIST_COLUMN)
        _, ((value,),) = ran(self._con, f"SELECT {column} FROM {rows}")
        same = f"SELECT {column} IS NOT DISTINCT FROM $value FROM {rows}"
        if not isinstance(value, list | dict):
            _, ((is_same,),) = ran(self._con, same, {"value": value})
            if is_same:
                return value
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "VALUE_NOT_READ",
            f"`{name}` can't hold the value as it is: a variable is a text, a number, true or "
            "false, a date or a time",
            "Make it one of them in a step before the slice, such as `sql` with "
            "SELECT max(at)::TIMESTAMP AS last.",
        )

    @staticmethod
    def shown(value: Any) -> Any:
        """A value as `sample` gives a row's: as JSON holds it, and a long one cut."""
        return _short(json_safe(value))

    def show(self, step: str, file: str) -> dict[str, str]:
        """Take `file` as `step`'s; its columns with their DuckDB types, in order."""
        import pyarrow.parquet as pq

        self._files[step] = file
        source = self._source(step)
        with pq.ParquetFile(source) as rows:  # as DuckDB reads it, the second has a new name
            read_names(rows.schema_arrow, "its rows have")
        return self.types(step)

    def types(self, step: str) -> dict[str, str]:
        """The columns of `step` with their DuckDB types, in order."""
        _, described = ran(self._con, f"DESCRIBE SELECT * FROM {_read(self._source(step))}")
        return {name: kind for name, kind, *_ in described}

    def arrow_schema(self, step: str) -> pa.Schema:
        """The columns of `step` with the Arrow types that a direct function gives them."""
        import pyarrow as pa

        sql = f"SELECT * FROM {_read(self._source(step))} LIMIT 0"
        held = self._con.run(lambda db: db.sql(sql).to_arrow_table().schema)
        return pa.schema([(field.name, retyped(field.type, _in_a_file)) for field in held])

    def file_of(self, step: str) -> ScopedPath:
        """The file with the rows of `step`."""
        return self._folder / self._files[step]

    def new_file(self, name: str) -> ScopedPath:
        """The file `name`, for a step that writes its own."""
        return self._folder / name

    def sample(self, step: str, rows: int) -> list[dict[str, Any]]:
        """The first `rows` rows of `step`, as JSON holds them, with a long value cut."""
        sql = f"SELECT * FROM {_read(self._source(step))} LIMIT {int(rows)}"
        names, held = ran(self._con, sql)
        return [{n: self.shown(v) for n, v in zip(names, row, strict=True)} for row in held]

    def _source(self, step: str) -> Path:
        return self.file_of(step).os_path_to_read()


def _read(file: Path) -> str:
    return f"read_parquet({literal(str(file))})"


def with_lists(
    con: Stoppable[Any], query: Compiled, files: Mapping[str, Path], bound: Mapping[str, Any]
) -> Compiled:
    """`query`, run with the values `bound`, reading each list variable it names from its file in
    `files` (`variables`)."""
    import duckdb

    if not files:
        return query
    single_select(con, query.sql)  # before a part of it is bound

    def refusal(sql: str) -> str | None:
        try:
            con.execute(f"DESCRIBE (\n{sql}\n)", dict(bound)).fetchall()
        except duckdb.Error as exc:
            return str(exc)
        return None

    sql = exactly(query, files, lambda statement: ran(con, statement)[1], refusal)
    return dataclasses.replace(query, sql=sql, lists=())


def type_of(
    con: Stoppable[Any],
    part: Compiled,
    rows: str,
    bound: Mapping[str, Any] = {},
    files: Sequence[Path] = (),
) -> str:
    """The DuckDB type of `part`, a part of an expression over `rows`, a table as SQL has it.
    `files` are those that `rows` and `bound` name (`ran`)."""
    described = f"DESCRIBE SELECT {part.sql} AS part FROM {rows}"
    _, ((_, type_, *_),) = ran(con, described, bound, part.raises, files)
    return str(type_)


def columns_of(
    con: Stoppable[Any], query: Compiled, bound: Mapping[str, Any] = {}
) -> dict[str, str]:
    """The columns a step's SELECT makes, with their DuckDB types, in order: how every step's
    SQL begins, wherever its inputs are. Text that is not exactly one SELECT is refused, and so
    are two columns of one name, one with no name of its own and a column a step's file would not
    keep."""
    single_select(con, query.sql)
    # newlines around the SQL: a trailing `-- comment` must not swallow the bracket
    _, described = ran(con, f"DESCRIBE (\n{query.sql}\n)", bound, query.raises)
    made = {name: kind for name, kind, *_ in described}
    _refuse_same_names([name for name, *_ in described], "it makes two columns")
    _refuse_made_up_names(con, query.sql, made)
    kinds = con.run(lambda db: [db.type(kind) for kind in made.values()])
    for name, kind in zip(made, kinds, strict=True):
        if not _file_keeps(kind):
            raise HandlerError(
                ErrorCategory.UNSUPPORTED,
                "COLUMN_NOT_WRITTEN",
                # the kind alone: the whole type may have texts of the query's in it, an ENUM's
                f"it makes the column `{name}` ({kind.id.upper()}), which a step's file can't keep",
                "Make it text in the step, such as a::VARCHAR, or a number, such as epoch(a) of "
                "an INTERVAL.",
            )
    return made


def _refuse_made_up_names(con: Stoppable[Any], sql: str, made: Iterable[str]) -> None:
    """COLUMN_NOT_NAMED for a column whose name is neither in the SQL nor an input's: DuckDB calls
    `status || 'x'` by its text, and a PIVOT's columns by the rows' values, and a column's name
    goes where no value may, to run history and a lake."""
    names = [name.casefold() for name in made]
    _, held = ran(con, "SELECT column_name, data_type FROM duckdb_columns() WHERE NOT internal")
    known = {name.casefold() for name, _ in held}
    if not known.issuperset(names):
        known |= names_written(con, sql)
    if not known.issuperset(names):
        kinds = {kind for _, kind in held}
        known |= con.run(lambda db: {name for kind in kinds for name in _fields(db.type(kind))})
    odd = [place for place, name in enumerate(names, 1) if name not in known]
    if odd:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "COLUMN_NOT_NAMED",
            f"column {odd[0]} of the {len(names)} it makes has no name of its own",
            "Give each column that is calculated a name: SELECT count(*) AS orders. A table "
            "function's columns are named one by one, not with *.",
        )


def _fields(kind: Any) -> Iterator[str]:
    """The name, folded, of each field of a struct in the DuckDB type `kind`."""
    for name, child in inner_kinds(kind):
        yield name.casefold()
        yield from _fields(child)


# By their id, the DuckDB types COPY has none for in a Parquet file. It writes an interval as 12
# bytes and a union as a struct, without a word, so what comes back is another thing.
_NOT_KEPT = frozenset({"interval", "union", "variant", "geometry"})
_MOMENT = "time with time zone"  # COPY writes one as the time it is in UTC


def _file_keeps(kind: Any, inside: bool = False) -> bool:
    """Whether a step's file keeps a column of DuckDB type `kind`: as it is, or as the type
    `tables` gives a direct function's rows too, which it can't do for a moment `inside` a list,
    a struct or a map."""
    if kind.id in _NOT_KEPT or (inside and kind.id == _MOMENT):
        return False
    held = inner_kinds(kind)
    if not held:
        return kind.id != "struct"  # one with no fields
    return all(_file_keeps(child, inside=True) for _, child in held)


def inner_kinds(kind: Any) -> list[tuple[str, Any]]:
    """The DuckDB types `kind` holds one level down, each with its name: a list's item, a
    struct's fields, a map's key and value; none for a plain type."""
    if kind.id in ("list", "array"):
        return kind.children[:1]  # an array's second is its size
    return kind.children if kind.id in ("struct", "map") else []


def verdicts(con: Stoppable[Any], check: Check) -> list[Verdict]:
    """Whether the rows of the one input on `con` keep each of the check's rules."""
    (view,) = views(1)
    return evaluate(_Rules(con), view, check.rules, datetime.now(UTC), sample=check.sample)


class _Rules:
    """The connection rules are tested on, which tells apart the failures that are no rule's."""

    def __init__(self, con: Stoppable[Any]) -> None:
        self._con = con
        self.extract_statements = con.extract_statements

    @property
    def description(self) -> Sequence[Sequence[Any]]:
        return self._con.description

    def execute(self, sql: str, /, *parameters: Any) -> _Rules:
        with _no_query_s():
            self._con.execute(sql, *parameters)
        return self

    def fetchall(self) -> Sequence[Sequence[Any]]:
        with _no_query_s():
            return self._con.fetchall()

    def fetchone(self) -> Sequence[Any] | None:
        with _no_query_s():
            return self._con.fetchone()


@contextmanager
def _no_query_s() -> Iterator[None]:
    """Tell a failure that is no fault of the query in words of its own: a spill file that another
    program held, and memory that ran out."""
    import duckdb

    try:
        yield
    except duckdb.IOException as exc:
        if not str(exc).startswith(_HELD):
            raise
        raise HandlerError(
            ErrorCategory.CONFLICT,
            SPILL_FILE_IN_USE,
            "another program held one of DuckDB's temp files open, so the query was stopped",
            "Run the pipeline again. If it goes on, have your virus scanner or backup program "
            "leave out toft's temp folder (TOFT_HOME, tenants/<tenant>/temp).",
        ) from None
    except duckdb.OutOfMemoryException as exc:
        error = sql_error(exc, "")
        error.hint = MORE_MEMORY
        raise error from None


def ran(
    con: Stoppable[Any],
    sql: str,
    bound: Mapping[str, Any] = {},
    raises: Iterable[RaisedError] = (),
    files: Sequence[Path] = (),
) -> tuple[list[str], list[Any]]:
    """Run one statement to its end: its columns' names and its rows. A failure is one that is
    safe to keep (`sql_error`), and one of `raises` when the SQL raised it itself. It leaves out
    what it repeats of the statement's texts and of `bound`, but for the paths of `files`, which
    are toft's own: a step called `decimal` would take that word from what DuckDB says."""
    import duckdb

    try:
        with _no_query_s():
            cursor = con.execute(sql, dict(bound))
            return [column[0] for column in cursor.description or ()], list(cursor.fetchall())
    except duckdb.Error as exc:
        paths = [str(file) for file in files]
        for path in paths:
            sql = sql.replace(literal(path), "''")
        given = [value for value in bound.values() if value not in paths]
        error = sql_error(exc, sql, given, raises, lambda asked: con.execute(asked).fetchall())
        if _OTHER_TYPE in str(exc):
            error.hint = _AS_THEY_ARE
        raise error from None


def read_names(schema: pa.Schema, whose: str) -> list[str]:
    """What DuckDB calls the columns of a file with `schema`: one with no name is `C` and its
    place. Refused are two columns of one name, two such fields of a struct, and a name with a
    NUL in it, which ends one in Arrow's way to DuckDB. `whose` begins the message:
    `the table has`."""
    for place, field in enumerate(schema, 1):
        if "\0" in field.name:
            raise HandlerError(
                ErrorCategory.UNSUPPORTED,
                "COLUMN_NOT_READ",
                f"the name of column {place} has a NUL character in it",
                "Rename the column first.",
            )
    names = [field.name or f"C{place}" for place, field in enumerate(schema)]
    _refuse_same_names(schema.names, f"{whose} two columns")
    try:
        _refuse_same_names(names, f"{whose} two columns")
    except HandlerError as exc:
        exc.hint = "A column with no name is called so when it is read: give it one of its own."
        raise
    for field in schema:
        _refuse_same_fields(field.type, f"{whose} a struct with two fields")
    return names


def _refuse_same_fields(type_: pa.DataType, two: str) -> None:
    for struct in structs(type_):
        _refuse_same_names([field.name for field in struct], two)
        for field in struct:
            _refuse_same_fields(field.type, two)


def _refuse_same_names(names: Iterable[str], two: str) -> None:
    """DUPLICATE_COLUMNS for `two columns` of one name: DuckDB would rename the second in the
    step's file, without a word. `a` and `A` are one, as they are to it and to a lake."""
    seen: set[str] = set()
    for name in names:
        if name.casefold() in seen:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "DUPLICATE_COLUMNS",
                f"{two} called `{name}`",
                "Give one of them another name, or leave it out.",
            )
        seen.add(name.casefold())


def _short(value: Any) -> Any:
    """`value`, or the start of its text when it is a text, a list or an object of a length no
    one reads."""
    if not isinstance(value, str | list | dict):
        return value
    text = value if isinstance(value, str) else str(value)
    return value if len(text) <= SAMPLE_CHARS else text[:SAMPLE_CHARS] + "…"
