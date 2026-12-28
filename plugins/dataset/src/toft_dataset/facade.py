"""The dataset module's Python face, `s.dataset` (and `toft.dataset`) (light: no driver).

It is the generic facade (one method per operation, with its real signature) plus
`s.dataset["alias.table"]`, the table's rows at its latest version (`"alias.table@3"`: at
version 3), as `fetch_all(table=...)` returns them, a `write` that takes the table first, and
`stats` and `check` that give their columns and verdicts as `Rows`:

    s.dataset.write("sales.orders", value=table)
    orders = s.dataset["sales.orders"]
    s.dataset.check(table="sales.orders", rules=[{"type": "not_null", "column": "id"}])
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any

_ITEM = '  ["alias.table"]  The rows of a lake table (alias.table@3: version 3), as fetch_all.'


class DatasetFacade:
    """`s.dataset`: the dataset operations, and `s.dataset["alias.table"]` for a table's rows."""

    def __init__(self, facade: Any) -> None:
        self._facade = facade  # the generic facade of the dataset operations (toft.api)
        # made for this wrapper alone: its listing (repr) shows the write that takes the table
        # first, as `s.dataset.write` is
        self.write = facade.write = _table_first(facade.write)
        self.stats = facade.stats = _rows_of(facade.stats, "columns", _STATS_RETURNS)
        self.check = facade.check = _rows_of(facade.check, "verdicts", _CHECK_RETURNS)
        facade.reconcile.__doc__ = _with_returns(facade.reconcile, _RECONCILE_RETURNS)

    def __getattr__(self, name: str) -> Any:
        facade = self.__dict__.get("_facade")
        if facade is None or name.startswith("__"):  # not made yet, or copy and pickle asking
            raise AttributeError(name)
        return getattr(facade, name)

    def __getitem__(self, table: str) -> Any:
        if not isinstance(table, str):
            raise TypeError(
                "a lake table is named by text, alias.table (e.g. sales.orders), "
                f"not {type(table).__name__}"
            )
        return self._facade.fetch_all(table=table)

    def __dir__(self) -> list[str]:
        return dir(self._facade)

    def __repr__(self) -> str:
        return f"{self._facade!r}\n{_ITEM}"


_STATS_RETURNS = """Returns Rows, one per column; `rows.result.report` keeps `table` and
`version`."""
_CHECK_RETURNS = """Returns Rows, one verdict per rule (`rule`, `passed`, `violations` and up
to `sample_rows` violating rows in `sample`); `rows.result.report` keeps `table` and
`version`. A failed error-level rule raises OperationError (RULE_FAILED) whose
`.result.report["verdicts"]` holds every verdict; a failed warn-level rule is a warning."""
_RECONCILE_RETURNS = """Returns the report (an Item: `matched`, `summary`, `duplicate_keys`,
`mismatches`, `groups`). Any difference raises OperationError (TABLES_DIFFER) whose
`.result.report` holds the same."""


def _rows_of(method: Callable[..., Any], key: str, returns: str) -> Callable[..., Any]:
    """`method`, giving its report's `key` (a table it declares: `Rows` that keep the
    call's result) instead of the whole report."""

    def rows(*given: Any, **params: Any) -> Any:
        return method(*given, **params)[key]

    rows.__signature__ = inspect.signature(method).replace(  # type: ignore[attr-defined]
        return_annotation="toft.api.rows.Rows"
    )
    rows.__name__ = rows.__qualname__ = method.__name__
    rows.__doc__ = _with_returns(method, returns)
    return rows


def _with_returns(method: Callable[..., Any], returns: str) -> str:
    """The generated docstring (the summary, then the parameters), with what the call gives
    back, and raises, between them."""
    head, sep, params = (method.__doc__ or "").partition("\n\nParameters:\n")
    return f"{head}\n\n{returns}{sep}{params}"


def _table_first(write: Callable[..., Any]) -> Callable[..., Any]:
    """`write`, taking the table first too: `write("sales.orders", value=table)`."""

    def method(*args: Any, **params: Any) -> Any:
        if len(args) == 1:  # the rest of a write's params are named, as the refusal says
            return write(**{"table": args[0], **params})
        return write(*args, **params)

    shown = inspect.signature(write)
    table_first = [
        p.replace(kind=inspect.Parameter.POSITIONAL_OR_KEYWORD) if p.name == "table" else p
        for p in shown.parameters.values()
    ]
    method.__signature__ = shown.replace(parameters=table_first)  # type: ignore[attr-defined]
    method.__name__ = method.__qualname__ = "write"
    method.__doc__ = write.__doc__
    return method
