"""The DuckDB a run's steps share: the only place the pipeline plugin imports it.

A run gets one in-memory DuckDB, locked in by `toft.core.sql`'s sandbox before anything else
runs on it: its only files are those in the run's temp scope, its spill files included, and it
loads no extension and attaches no file. A step's rows are a Parquet file there, never a table:
DuckDB writes the file as it reads the step's inputs (`COPY ... TO`), and a view named for the
step reads it (`read_parquet`), so no step is held in memory."""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from typing import Any

from toft.core.dsl import Compiled
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import needs
from toft.core.rules import json_safe
from toft.core.scoped_paths import ScopedPath
from toft.core.sql import ident, literal, sandboxed, single_select, sql_error

SAMPLE_CHARS = 200  # the most a sample row's value shows of a long text or list
_IN_MAIN_OR_A_RUNTIME = (
    "Main gets it with the `main` extra: uv sync --extra main (in a checkout: "
    "uv sync --all-packages --all-extras); a runtime with the `pipeline` feature "
    "(toft runtimes install RUNTIME pipeline)."
)
_LOOK_S = 0.05  # how often a waiting call looks for Ctrl-C
# A step's file: a row group ends at this many bytes of rows, as its reader holds one at a time
_AS_PARQUET = "(FORMAT parquet, ROW_GROUP_SIZE_BYTES '16MiB')"
_MORE_MEMORY = (
    "The pipeline's DuckDB ran out of memory, or the disk with the run's temp folder is full. "
    "Read fewer or narrower columns before this step, or give it more memory: "
    "toft.init(pipeline=PipelineConfig(memory_bytes=N))."
)


@contextmanager
def opened(folder: ScopedPath, *, memory_bytes: int, threads: int) -> Iterator[StepRows]:
    """The run's DuckDB, over `folder`, its temp scope; closed when the block ends, on every
    path, so Windows can remove the files. It takes `memory_bytes` and `threads` at most: its
    own limit is most of the machine's memory, and for wide rows it uses what it may."""
    with needs("duckdb", "a pipeline cannot run", _IN_MAIN_OR_A_RUNTIME):
        import duckdb
    path = folder.os_path_to_write()
    limits = {
        "memory_limit": f"{memory_bytes // 2**20}MiB",
        "threads": str(min(threads, os.cpu_count() or threads)),
        # by them COPY knows that a column holds no null now, and marks it required in the file;
        # a lake table keeps that, and refuses the next day's null
        "disabled_optimizers": "statistics_propagation",
    }
    with closing(sandboxed(lambda: duckdb.connect(config=limits), path, [path])) as con:
        yield StepRows(con, folder)


class StepRows:
    """The rows of a run's steps: each a Parquet file in the run's temp scope, read through a
    view named for its step. A failed query is a `HandlerError` that keeps no row's value."""

    def __init__(self, con: Any, folder: ScopedPath) -> None:
        self._con, self._folder = con, folder

    def make(self, query: Compiled, values: Mapping[str, Any], file: str) -> int:
        """Run a step's SELECT into the new file `file`; how many rows it has. `values` holds
        every variable's: only those `query` names are bound. Its SQL is read as exactly one
        SELECT first, so no text a step takes from its owner ends the COPY round it."""
        target = literal(str((self._folder / file).os_path_to_write()))
        # newlines around the SQL: a trailing `-- comment` must not swallow the bracket
        copy = f"COPY (\n{query.sql}\n) TO {target} {_AS_PARQUET}"
        single_select(self._con, query.sql)
        bound = {name: values[name] for name in query.scalars}
        _, made = self._ran(f"DESCRIBE (\n{query.sql}\n)", bound)
        _refuse_same_names([column[0] for column in made])
        _, copied = self._ran(copy, bound)
        return int(copied[0][0])

    def show(self, step: str, file: str) -> dict[str, str]:
        """Let `step`'s view read `file`; its columns with their DuckDB types, in order."""
        source = literal(str((self._folder / file).os_path_to_read()))
        view = ident(step)
        self._ran(f"CREATE VIEW {view} AS SELECT * FROM read_parquet({source})")
        _, described = self._ran(f"DESCRIBE {view}")
        return {name: kind for name, kind, *_ in described}

    def sample(self, step: str, rows: int) -> list[dict[str, Any]]:
        """The first `rows` rows of `step`, as JSON holds them, with a long value cut."""
        names, held = self._ran(f"SELECT * FROM {ident(step)} LIMIT {int(rows)}")
        return [{n: _short(json_safe(v)) for n, v in zip(names, row, strict=True)} for row in held]

    def _ran(self, sql: str, bound: Mapping[str, Any] = {}) -> tuple[list[str], list[Any]]:
        """Run one statement to its end: its columns' names and its rows. A failure is one that
        is safe to keep (`sql_error`).

        It runs on a thread of its own while this one waits, so Ctrl-C (or SIGTERM) stops it at
        once. DuckDB's Python client looks for Ctrl-C only between two of its tasks, and a long
        sort or group-by can be one task for minutes."""
        import duckdb

        ran: list[tuple[list[str], list[Any]]] = []
        failed: list[BaseException] = []
        over = threading.Event()

        def work() -> None:
            try:
                done = self._con.execute(sql, dict(bound))
                ran.append(([c[0] for c in done.description or ()], done.fetchall()))
            except BaseException as exc:
                failed.append(exc)
            finally:
                over.set()

        worker = threading.Thread(target=work, name="toft-pipeline-duckdb", daemon=True)
        try:
            worker.start()
            while not over.wait(_LOOK_S):
                pass
        except BaseException:
            # asked again and again, as one that comes before the query starts is lost
            while worker.is_alive() and not over.wait(_LOOK_S):
                self._con.interrupt()
            raise
        if not failed:
            return ran[0]
        if isinstance(failed[0], duckdb.Error):
            error = sql_error(failed[0])
            if isinstance(failed[0], duckdb.OutOfMemoryException):
                error.hint = _MORE_MEMORY
            raise error from None
        raise failed[0]


def _refuse_same_names(columns: list[str]) -> None:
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


def _short(value: Any) -> Any:
    """`value`, or the start of its text when it is a text, a list or an object of a length no
    one reads."""
    if not isinstance(value, str | list | dict):
        return value
    text = value if isinstance(value, str) else str(value)
    return value if len(text) <= SAMPLE_CHARS else text[:SAMPLE_CHARS] + "…"
