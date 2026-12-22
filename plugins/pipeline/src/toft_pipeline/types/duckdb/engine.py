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
from itertools import chain
from pathlib import Path
from typing import TYPE_CHECKING, Any

from toft.core.arrow import inner_types
from toft.core.dsl import Compiled
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import needs
from toft.core.rules import json_safe
from toft.core.scoped_paths import ScopedPath
from toft.core.sql import Stoppable, ident, literal, sandboxed, single_select, sql_error

if TYPE_CHECKING:
    import pyarrow as pa

SAMPLE_CHARS = 200  # the most a sample row's value shows of a long text or list
IN_MAIN_OR_A_RUNTIME = (
    "Main gets it with the `main` extra: uv sync --extra main (in a checkout: "
    "uv sync --all-packages --all-extras); a runtime with the `pipeline` feature "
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
        return Stoppable(sandboxed(lambda: duckdb.connect(config=limits), temp, folders, files))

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
        self, query: Compiled, values: Mapping[str, Any], file: str, inputs: Iterable[str]
    ) -> int:
        """Run a step's SELECT over `inputs`, the steps it declares, into the new file `file`;
        how many rows it has. `values` holds every variable's: only those `query` names are
        bound. Its SQL is read as exactly one SELECT first, so no text a step takes from its
        owner ends the COPY round it."""
        target = (self._folder / file).os_path_to_write()
        sources = {step: self._source(step) for step in inputs}
        # newlines around the SQL: a trailing `-- comment` must not swallow the bracket
        copy = f"COPY (\n{query.sql}\n) TO {literal(str(target))} {_AS_PARQUET}"
        bound = {name: values[name] for name in query.scalars}
        with closing(self._alone([*sources.values(), target])) as con:
            for step, source in sources.items():
                ran(con, f"CREATE VIEW {ident(step)} AS SELECT * FROM {_read(source)}")
            columns_of(con, query.sql, bound)
            _, copied = ran(con, copy, bound)
        return int(copied[0][0])

    def show(self, step: str, file: str) -> dict[str, str]:
        """Take `file` as `step`'s; its columns with their DuckDB types, in order."""
        import pyarrow.parquet as pq

        self._files[step] = file
        source = self._source(step)
        with pq.ParquetFile(source) as rows:  # as DuckDB reads it, the second has a new name
            refuse_same_fields(rows.schema_arrow)
        _, described = ran(self._con, f"DESCRIBE SELECT * FROM {_read(source)}")
        return {name: kind for name, kind, *_ in described}

    def sample(self, step: str, rows: int) -> list[dict[str, Any]]:
        """The first `rows` rows of `step`, as JSON holds them, with a long value cut."""
        sql = f"SELECT * FROM {_read(self._source(step))} LIMIT {int(rows)}"
        names, held = ran(self._con, sql)
        return [{n: _short(json_safe(v)) for n, v in zip(names, row, strict=True)} for row in held]

    def _source(self, step: str) -> Path:
        return (self._folder / self._files[step]).os_path_to_read()


def _read(file: Path) -> str:
    return f"read_parquet({literal(str(file))})"


def columns_of(con: Stoppable[Any], sql: str, bound: Mapping[str, Any] = {}) -> dict[str, str]:
    """The columns a step's SELECT makes, with their DuckDB types, in order: how every step's
    SQL begins, wherever its inputs are. Text that is not exactly one SELECT is refused, and so
    are two columns of one name."""
    single_select(con, sql)
    # newlines around the SQL: a trailing `-- comment` must not swallow the bracket
    _, made = ran(con, f"DESCRIBE (\n{sql}\n)", bound)
    refuse_same_names([column[0] for column in made])
    return {name: kind for name, kind, *_ in made}


def ran(
    con: Stoppable[Any], sql: str, bound: Mapping[str, Any] = {}
) -> tuple[list[str], list[Any]]:
    """Run one statement to its end: its columns' names and its rows. A failure is one that is
    safe to keep (`sql_error`)."""
    import duckdb

    try:
        cursor = con.execute(sql, dict(bound))
        return [column[0] for column in cursor.description or ()], list(cursor.fetchall())
    except duckdb.Error as exc:
        error = sql_error(exc, sql, bound.values())
        if isinstance(exc, duckdb.OutOfMemoryException):
            error.hint = MORE_MEMORY
        raise error from None


def refuse_same_names(columns: list[str]) -> None:
    """DUPLICATE_COLUMNS for two columns of one name: DuckDB would rename the second in the
    step's file, without a word. `a` and `A` are one, as they are to it and to a lake."""
    seen: set[str] = set()
    for name in columns:
        if name.casefold() in seen:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "DUPLICATE_COLUMNS",
                f"it makes two columns called `{name}`",
                "Give one of them another name, or leave it out.",
            )
        seen.add(name.casefold())


def refuse_same_fields(fields: Iterable[pa.Field]) -> None:
    """DUPLICATE_COLUMNS for two columns of one name in what a step takes, or two fields of a
    struct in it."""
    held = list(fields)
    refuse_same_names([field.name for field in held])
    for struct in chain.from_iterable(_structs(field.type) for field in held):
        refuse_same_fields(struct)


def _structs(type_: pa.DataType) -> Iterator[pa.StructType]:
    """The struct `type_` is, or the first ones in it."""
    import pyarrow as pa

    if pa.types.is_struct(type_):
        yield type_
    else:
        for inner in inner_types(type_):
            yield from _structs(inner)


def _short(value: Any) -> Any:
    """`value`, or the start of its text when it is a text, a list or an object of a length no
    one reads."""
    if not isinstance(value, str | list | dict):
        return value
    text = value if isinstance(value, str) else str(value)
    return value if len(text) <= SAMPLE_CHARS else text[:SAMPLE_CHARS] + "…"
