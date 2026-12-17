"""Facade results: `Item` (one record) and `Rows` (a list of records), with a plain table, an
HTML table for notebooks, Arrow and pandas."""

from __future__ import annotations

import html
import json
from collections.abc import Iterator, Mapping, Sequence
from typing import TYPE_CHECKING, Any, overload

from toft.core.errors import ErrorCategory, HandlerError

if TYPE_CHECKING:
    import pyarrow

    from toft.contracts import ExecutionResult

HTML_ROWS = 50  # a notebook shows at most this many rows, and says how many more there are
TEXT_WIDTH = 40  # a plain table cuts a longer cell


def cell(value: Any) -> str:
    """One value as short text: None is '-', a bool yes or no, containers compact JSON."""
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, Mapping | list | tuple):
        return visible(json.dumps(value, default=str, separators=(",", ":")))
    return visible(str(value))


def visible(text: str) -> str:
    """Control characters (newlines, ANSI escapes) as visible escapes, so a value cannot
    break a table or recolor the terminal."""
    if text.isprintable():
        return text
    return "".join(c if c.isprintable() else c.encode("unicode_escape").decode() for c in text)


def _clip(text: str, width: int = TEXT_WIDTH) -> str:
    return text if len(text) <= width else text[: width - 1] + "…"


def columns(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """Every key of the records, in the order they first appear."""
    return list(dict.fromkeys(k for r in rows for k in r))


def text_table(rows: Sequence[Mapping[str, Any]]) -> str:
    """An aligned plain-text table; wide cells are cut with '…'."""
    cols = columns(rows)
    body = [[_clip(cell(r.get(c))) for c in cols] for r in rows]
    widths = [max(len(c), *(len(b[i]) for b in body)) for i, c in enumerate(cols)]
    return "\n".join(
        "  ".join(v.ljust(w) for v, w in zip(line, widths, strict=True)).rstrip()
        for line in (cols, *body)
    )


def _html_table(header: Sequence[str], body: Sequence[Sequence[Any]], more: int = 0) -> str:
    """An HTML table; every key and value is escaped, so a value can never be markup."""
    e = html.escape
    out = ["<table>", "<tr>" + "".join(f"<th>{e(str(h))}</th>" for h in header) + "</tr>"]
    out += ["<tr>" + "".join(f"<td>{e(cell(v))}</td>" for v in row) + "</tr>" for row in body]
    out.append("</table>")
    if more:
        out.append(f"<p>… {more} more rows</p>")
    return "\n".join(out)


class _Table:
    """What both results turn into: Arrow and pandas, from their records."""

    def _records(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    def to_arrow(self) -> pyarrow.Table:
        """The records as a `pyarrow.Table`."""
        import pyarrow as pa

        return pa.Table.from_pylist(self._records())

    def to_pandas(self) -> Any:
        """The records as a `pandas.DataFrame`; NOT_INSTALLED when pandas is not installed."""
        try:
            import pandas as pd
        except ImportError:
            raise HandlerError(
                ErrorCategory.UNSUPPORTED,
                "NOT_INSTALLED",
                "pandas is not installed",
                "Use .to_arrow(), which needs nothing more, or install pandas beside toft: "
                "uv pip install pandas",
            ) from None
        return pd.DataFrame(self._records())


class Item(_Table, Mapping[str, Any]):
    """One result record: a read-only mapping whose keys are also attributes.

    `item.name` and `item["name"]` are the same. Keys named like a mapping method (`items`,
    `keys`, `values`, `get`) or starting with `_` are reached only as `item["items"]`.
    `result` is the call's `ExecutionResult` (its run id and warnings)."""

    def __init__(self, data: Mapping[str, Any], result: ExecutionResult | None = None) -> None:
        self._data = dict(data)
        self.result = result

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)

    def __getattr__(self, name: str) -> Any:
        data = self.__dict__.get("_data", {})
        try:
            return data[name]
        except KeyError:
            raise AttributeError(f"no field {name!r}; fields: {', '.join(data)}") from None

    def __dir__(self) -> list[str]:
        return [*super().__dir__(), *self._data]

    def __repr__(self) -> str:
        return "\n".join(f"{visible(k)}: {cell(v)}" for k, v in self._data.items()) or "(empty)"

    def _repr_html_(self) -> str:
        """A key and value table; a value that is a list of records (a graph's nodes) shows
        below it as a table of its own, under its key."""
        nested = [k for k, v in self._data.items() if v and is_table({k: v})]
        flat = [[k, v] for k, v in self._data.items() if k not in nested]
        out = [_html_table(["key", "value"], flat)] if flat or not nested else []
        for key in nested:
            out.append(f"<p>{html.escape(key)}</p>\n{Rows(self._data[key])._repr_html_()}")
        return "\n".join(out)

    def _records(self) -> list[dict[str, Any]]:
        return [dict(self._data)]


class Rows(_Table, Sequence[dict[str, Any]]):
    """A list of records, with a plain table, an HTML table for notebooks, Arrow and pandas.
    `result` is the call's `ExecutionResult`."""

    def __init__(
        self, rows: Sequence[Mapping[str, Any]], result: ExecutionResult | None = None
    ) -> None:
        self._rows = [dict(r) for r in rows]
        self.result = result

    @overload
    def __getitem__(self, i: int) -> dict[str, Any]: ...

    @overload
    def __getitem__(self, i: slice) -> Rows: ...

    def __getitem__(self, i: int | slice) -> dict[str, Any] | Rows:
        return Rows(self._rows[i], self.result) if isinstance(i, slice) else self._rows[i]

    def __len__(self) -> int:
        return len(self._rows)

    def __repr__(self) -> str:
        return text_table(self._rows) if self._rows else "(no rows)"

    def _repr_html_(self) -> str:
        if not self._rows:
            return "<p>(no rows)</p>"
        cols = columns(self._rows)
        shown = self._rows[:HTML_ROWS]
        body = [[r.get(c) for c in cols] for r in shown]
        return _html_table(cols, body, len(self._rows) - len(shown))

    def _records(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self._rows]


def is_table(report: Mapping[str, Any]) -> bool:
    """Whether a report is one list of records, which shows as a table."""
    if len(report) != 1:
        return False
    (only,) = report.values()
    return isinstance(only, list | tuple) and all(isinstance(r, Mapping) for r in only)
