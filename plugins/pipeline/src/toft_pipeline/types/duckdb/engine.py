"""DuckDB for a run's steps. This folder is the only place the pipeline plugin imports it:
`tables` runs the same SELECTs on Arrow tables in memory, for direct functions, with what is
shared here (`limited`, `columns_of`, `ran`).

A step's rows are a Parquet file in the run's temp scope, never a table: DuckDB writes the file
as it reads the step's inputs (`COPY ... TO`), so no step is held in memory.

A step's SELECT runs on an in-memory DuckDB of its own, locked in by `toft.core.sql`'s sandbox
before anything else runs on it. It has a view for each input the step declares, and may open
those inputs' files, the step's own and its spill files: no other step's, whatever the SQL finds
out, as the step's level comes from its declared inputs alone. It loads no extension and
attaches no file. toft's own SQL, which reads a step's columns and first rows, runs on one more,
which may open the run's files."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from toft.core.arrow import structs
from toft.core.dsl import Compiled
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import needs
from toft.core.rules import json_safe
from toft.core.scoped_paths import ScopedPath
from toft.core.sql import (
    RaisedError,
    Stoppable,
    ident,
    literal,
    names_written,
    sandboxed,
    single_select,
    sql_error,
)

if TYPE_CHECKING:
    import pyarrow as pa

SAMPLE_CHARS = 200  # the most a sample row's value shows of a long text or list
IN_MAIN_OR_A_RUNTIME = (
    "Main gets it with the `main` extra: uv sync --extra main (in a checkout: "
    "uv sync --all-packages --extra all); a runtime with the `pipeline` feature "
    "(toft runtimes install RUNTIME pipeline)."
)
# A step's file: a row group ends at this many bytes of rows, as its reader holds one at a time
_AS_PARQUET = "(FORMAT parquet, ROW_GROUP_SIZE_BYTES '16MiB')"
_WORK = "sql"  # a folder of the run's own for a step's spill files; no step's file is called so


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
    }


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

    def make(
        self, query: Compiled, values: Mapping[str, Any], file: str, inputs: Sequence[str]
    ) -> int:
        """Run a step's SELECT over `inputs`, the steps it declares, into the new file `file`;
        how many rows it has. Each is a view called as its step, and as `views` calls it.
        `values` holds every variable's: only those `query` names are
        bound. Its SQL is read as exactly one SELECT first, so no text a step takes from its
        owner ends the COPY round it."""
        target = (self._folder / file).os_path_to_write()
        sources = {step: self._source(step) for step in inputs}
        # newlines around the SQL: a trailing `-- comment` must not swallow the bracket
        copy = f"COPY (\n{query.sql}\n) TO {literal(str(target))} {_AS_PARQUET}"
        bound = {name: values[name] for name in query.scalars}
        by_place = dict(zip(views(len(inputs)), inputs, strict=True))
        with closing(self._alone([*sources.values(), target])) as con:
            for step, source in sources.items():
                ran(con, f"CREATE VIEW {ident(step)} AS SELECT * FROM {_read(source)}")
            for view, step in by_place.items():
                if view not in sources:  # a step called so is itself
                    ran(con, f"CREATE VIEW {ident(view)} AS SELECT * FROM {ident(step)}")
            columns_of(con, query, bound)
            _, copied = ran(con, copy, bound, query.raises)
        return int(copied[0][0])

    def show(self, step: str, file: str) -> dict[str, str]:
        """Take `file` as `step`'s; its columns with their DuckDB types, in order."""
        import pyarrow.parquet as pq

        self._files[step] = file
        source = self._source(step)
        with pq.ParquetFile(source) as rows:  # as DuckDB reads it, the second has a new name
            read_names(rows.schema_arrow, "its rows have")
        _, described = ran(self._con, f"DESCRIBE SELECT * FROM {_read(source)}")
        return {name: kind for name, kind, *_ in described}

    def sample(self, step: str, rows: int) -> list[dict[str, Any]]:
        """The first `rows` rows of `step`, as JSON holds them, with a long value cut."""
        sql = f"SELECT * FROM {_read(self._source(step))} LIMIT {int(rows)}"
        names, held = ran(self._con, sql)
        return [{n: _short(json_safe(v)) for n, v in zip(names, row, strict=True)} for row in held]

    def _source(self, step: str) -> Path:
        return (self._folder / self._files[step]).os_path_to_read()


def views(count: int) -> list[str]:
    """What the `count` inputs of a step are called in its SQL by their place, wherever they are:
    `input` when there is one, else `input_1`, `input_2` and so on."""
    return ["input"] if count == 1 else [f"input_{n}" for n in range(1, count + 1)]


def _read(file: Path) -> str:
    return f"read_parquet({literal(str(file))})"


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
                f"it makes the column `{name}` ({made[name]}), which a step's file can't keep",
                "Make it text in the step, such as a::VARCHAR, or a number, such as epoch(a) of "
                "an INTERVAL.",
            )
    return made


def _refuse_made_up_names(con: Stoppable[Any], sql: str, made: Iterable[str]) -> None:
    """COLUMN_NOT_NAMED for a column whose name is neither in the SQL nor an input's: DuckDB calls
    `status || 'x'` by its text, and a PIVOT's columns by the rows' values, and a column's name
    goes where no value may, to run history and a lake."""
    odd = {place: name.casefold() for place, name in enumerate(made, 1)}
    _, held = ran(con, "SELECT data_type, column_name FROM duckdb_columns() WHERE NOT internal")
    theirs = {name.casefold() for _, name in held}
    odd = {place: name for place, name in odd.items() if name not in theirs}
    if odd:
        written = names_written(con, sql)
        odd = {place: name for place, name in odd.items() if name not in written}
    if odd:
        fields = con.run(
            lambda db: {f for kind in {kind for kind, _ in held} for f in _fields(db.type(kind))}
        )
        odd = {place: name for place, name in odd.items() if name not in fields}
    if odd:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "COLUMN_NOT_NAMED",
            f"column {min(odd)} of the {len(list(made))} it makes has no name of its own",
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


def ran(
    con: Stoppable[Any],
    sql: str,
    bound: Mapping[str, Any] = {},
    raises: Iterable[RaisedError] = (),
) -> tuple[list[str], list[Any]]:
    """Run one statement to its end: its columns' names and its rows. A failure is one that is
    safe to keep (`sql_error`), and one of `raises` when the SQL raised it itself."""
    import duckdb

    try:
        cursor = con.execute(sql, dict(bound))
        return [column[0] for column in cursor.description or ()], list(cursor.fetchall())
    except duckdb.Error as exc:
        error = sql_error(exc, sql, bound.values(), raises)
        if isinstance(exc, duckdb.OutOfMemoryException):
            error.hint = MORE_MEMORY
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
