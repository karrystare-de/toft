"""`Cursor`: what `<module>.fetch_many` returns in a notebook or script, DB-API style.

The cursor's source lives where the call runs (a runtime); this object holds only its id and
the batch it fetched last, and asks for each next step through `CursorSteps`: its session,
which finds the Dispatcher that holds it. The Cursor never knows where the source runs, so
the same object serves a cursor held in this process or in a runtime's worker.

Closing is idempotent. Dropping the object releases it: a `weakref.finalize` only queues its
id (`release_cursor`), and the session closes it at its next call or when it ends. A
finalizer can run in the middle of anything (the cyclic garbage collector), so it runs no
effects, run history or plugin code there.
"""

from __future__ import annotations

import html
import warnings
import weakref
from typing import TYPE_CHECKING, Any, Protocol

from toft.api.errors import OperationError, raise_or_warn
from toft.api.rows import HTML_ROWS, _html_table, pandas, text_table
from toft.contracts import ExecutionResult
from toft.core.errors import ErrorCategory

if TYPE_CHECKING:
    import pyarrow as pa


class CursorSteps(Protocol):
    """What a cursor's steps go through: its session (or a Dispatcher, in a test)."""

    def next_batch(self, cursor_id: str, size: int | None = None) -> ExecutionResult: ...

    def close_cursor(self, cursor_id: str) -> ExecutionResult: ...

    def release_cursor(self, cursor_id: str) -> None: ...


def _gone(result: ExecutionResult) -> bool:
    """The cursor was closed already where it runs (by its session's end)."""
    return not result.ok and result.errors[0].code == "CURSOR_NOT_FOUND"


class Cursor:
    """An open `fetch_many` cursor. Each fetch continues where the last one stopped.

        cur = s.echo.fetch_many(n=25, size=10)
        cur.to_arrow()    # the first 10 rows
        cur.fetch_many()  # the next 10
        cur.fetch_one()   # the next row
        cur.fetch_all()   # everything left
        cur.close()       # or `with s.echo.fetch_many(...) as cur:`

    Every fetch returns a `pyarrow.Table`. Once the source has no more rows, fetches return
    an empty table with the columns; after `close()` they raise CURSOR_CLOSED. A cursor
    dropped without `close()` is closed at its session's next call, or when it ends. The
    cursor is one run: `toft runs show <cursor.run_id>`.

    Use a cursor from one thread only. It takes no lock, so two threads race: a `close()` in
    one can run while the other's batch is being read, and `to_arrow()`, the row count and
    the batch count can mix steps from both. Share it only behind your own lock."""

    def __init__(self, steps: CursorSteps, result: ExecutionResult) -> None:
        self.result = result  # the latest step's result (the opening call's first)
        self.run_id = result.run_id  # the cursor's id, and its run's
        self.operation = result.operation
        self._steps = steps  # kept: an open cursor keeps its session alive
        self._batch: pa.Table = result.value
        self._rows = self._batch.num_rows
        self._batches = int(self._rows > 0)
        self._done = bool(result.report["done"])  # no more rows: nothing open any more
        self._closed = False
        # the finalizer holds the steps only, never this object
        self._finalizer = weakref.finalize(self, steps.release_cursor, self.run_id)
        if self._done:
            self._finalizer.detach()

    @property
    def closed(self) -> bool:
        """True once `close()` ran."""
        return self._closed

    @property
    def done(self) -> bool:
        """True once the source has no more rows (the cursor closed where it runs)."""
        return self._done

    # -- fetching ----------------------------------------------------------------------

    def fetch_many(self, size: int | None = None) -> pa.Table:
        """The next `size` rows (default: the size the cursor was opened with)."""
        self._check_open()
        if self._done:
            self._batch = self._batch.schema.empty_table()
            return self._batch
        result = self._steps.next_batch(self.run_id, size)
        if result.report.get("done") is True:  # the cursor closed where it runs
            self._done = True
            self._finalizer.detach()
        raise_or_warn(result, stacklevel=2)
        self.result, self._batch = result, result.value
        self._rows += self._batch.num_rows
        self._batches += int(self._batch.num_rows > 0)
        return self._batch

    def fetch_one(self) -> pa.Table:
        """The next row, as a one-row table (no rows left: an empty table)."""
        return self.fetch_many(1)

    def fetch_all(self) -> pa.Table:
        """Every row left, as one table."""
        import pyarrow as pa

        parts = [self.fetch_many()]
        while not self._done:
            parts.append(self.fetch_many())
        self._batch = pa.concat_tables(parts)
        return self._batch

    def _check_open(self) -> None:
        if self._closed:
            raise OperationError(
                ErrorCategory.INVALID_INPUT,
                "CURSOR_CLOSED",
                f"this {self.operation} cursor is closed",
                f"Open a new one with {self.operation}(...).",
            )

    # -- closing -----------------------------------------------------------------------

    def close(self) -> None:
        """Close the cursor: its source is cancelled, its effects applied and its run
        finished. A second close, or one after the session closed, does nothing."""
        self._closed = True
        if self._finalizer.detach() is None:  # it ran out of rows, or was closed already
            return
        result = self._steps.close_cursor(self.run_id)
        if not _gone(result):  # gone: its session closed it
            self.result = raise_or_warn(result, stacklevel=2)

    def __enter__(self) -> Cursor:
        return self

    def __exit__(self, exc_type: type[BaseException] | None, *exc_info: object) -> None:
        if exc_type is None:
            self.close()
            return
        try:  # the block's own exception is the one to see: a failed close is a warning
            self.close()
        except OperationError as exc:
            warnings.warn(f"{exc.code} while closing the cursor: {exc.message}", stacklevel=2)

    # -- notebook niceties -------------------------------------------------------------

    def to_arrow(self) -> pa.Table:
        """The rows the last fetch returned (first: the opening batch)."""
        return self._batch

    def to_pandas(self) -> Any:
        """The last fetch's rows as a `pandas.DataFrame`; NOT_INSTALLED without pandas."""
        pandas()
        return self._batch.to_pandas()

    def _state(self) -> str:
        state = "closed" if self._closed else "done" if self._done else "open"
        batches = f"{self._batches} batch{'es' * (self._batches != 1)}"
        return f"{self.operation} cursor, {state}: {self._rows} rows fetched in {batches}"

    def __repr__(self) -> str:
        rows = self._batch.slice(0, HTML_ROWS).to_pylist()
        more = self._batch.num_rows - len(rows)
        tail = f"\n… {more} more rows" if more else ""
        return self._state() + ("\n" + text_table(rows) + tail if rows else "\n(no rows)")

    def _repr_html_(self) -> str:
        shown = self._batch.slice(0, HTML_ROWS)
        body = [list(row.values()) for row in shown.to_pylist()]
        more = self._batch.num_rows - shown.num_rows
        table = _html_table(self._batch.column_names, body, more)
        return f"<p>{html.escape(self._state())}</p>\n{table}"
