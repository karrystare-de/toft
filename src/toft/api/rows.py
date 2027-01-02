"""Facade results: `Item` (one record), `Previewed` (one with a table to show after it) and
`Rows` (a list of records), with a plain table, an HTML table for notebooks, Arrow and
pandas."""

from __future__ import annotations

import html
import json
from collections.abc import Iterator, Mapping, Sequence
from typing import TYPE_CHECKING, Any, overload

from toft.core.arrow import as_text, lengths_said, values
from toft.core.errors import ErrorCategory, HandlerError, with_names

if TYPE_CHECKING:
    import pyarrow

    from toft.contracts import ExecutionResult

HTML_ROWS = 50  # a notebook shows at most this many rows, and says how many more there are
TEXT_WIDTH = 40  # a plain table cuts a longer cell
SNIPPET = "snippet"  # what every search calls the text around its hit
HELP = "help"  # what a thing is for: it is what one asked for, so it is never cut
HIT_WIDTH = 12  # and one no further than to this, however long its escapes are
HTML_WIDTH = 200  # ... and so does a notebook's table of fetched rows, which has more room
# a declared column's Python type, as Arrow types it (`Handler.tables`); a list is of strings,
# and a dict (keyed by names a call chooses, so with no fixed fields) is compact JSON text, as a
# list of records is in a column declared so
ARROW_TYPES = {
    str: "string", int: "int64", float: "float64", bool: "bool_", list: "list_", dict: "string",
}  # fmt: skip

type Columns = Mapping[str, type]


def cell(value: Any) -> str:
    """One value as short text: None is '-', a bool yes or no, a length of time in words
    (`1 month 2 days`), containers compact JSON."""
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    value = lengths_said(value)
    if isinstance(value, Mapping | list | tuple):
        return visible(json.dumps(value, default=as_text, separators=(",", ":")))
    return visible(as_text(value))


def visible(text: str) -> str:
    """Control characters (newlines, ANSI escapes) as visible escapes, so a value cannot
    break a table or recolor the terminal."""
    if text.isprintable():
        return text
    return "".join(c if c.isprintable() else c.encode("unicode_escape").decode() for c in text)


def _is_lines(value: Any) -> bool:
    """Whether a value is a text of several lines, which a record shows as lines: a log, or a
    pipeline's graph."""
    return isinstance(value, str) and "\n" in value


def _lines(text: str) -> list[str]:
    return [visible(line) for line in text.splitlines()]


def _clip(text: str, width: int = TEXT_WIDTH) -> str:
    return text if len(text) <= width else text[: width - 1] + "…"


def _short(value: Any, width: int = TEXT_WIDTH) -> str:
    """`cell`, cut to `width`; of a text of megabytes only what is shown is looked at."""
    return _clip(cell(value[: width + 1] if isinstance(value, str | bytes) else value), width)


def around_hit(value: Any, room: int = TEXT_WIDTH) -> str:
    """The snippet of a search as `_short` gives a value, cut around its hit: at its beginning
    alone nobody sees what was found. An escape makes it longer, so it is cut to fewer letters until
    it fits: once it was written out, a cut would leave half an escape."""
    from toft.core.search import narrowed  # searches alone have one

    if not isinstance(value, str):
        return _short(value)
    cut, room = "", min(max(room, HIT_WIDTH), TEXT_WIDTH)
    for width in range(room, HIT_WIDTH - 1, -1):
        cut = visible(narrowed(value, width))
        if len(cut) <= room:
            break
    return cut


def columns(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """Every key of the records, in the order they first appear."""
    return list(dict.fromkeys(k for r in rows for k in r))


def heading(name: Any) -> str:
    """A column's name as a table shows it: escaped as a value is (`visible`), so a name
    cannot clear the screen or retitle the terminal either."""
    return visible(str(name))


def text_table(rows: Sequence[Mapping[str, Any]], header: Sequence[str] | None = None) -> str:
    """An aligned plain-text table; wide cells are cut with '…', the snippet of a search around
    its hit, and a `help` not at all. `header` names the columns of fetched rows (default: the
    records' keys, as an operation gives them), so a table with no rows still shows them."""
    cols = list(header) if header is not None else columns(rows)
    names = [_clip(heading(c)) for c in cols]
    own = {SNIPPET: around_hit, HELP: cell} if header is None else {}  # an operation's columns
    texts = {c: own.get(c, _short) for c in cols}
    body = [[texts[c](r.get(c)) for c in cols] for r in rows]
    widths = [max([len(n), *(len(b[i]) for b in body)]) for i, n in enumerate(names)]
    return "\n".join(
        "  ".join(v.ljust(w) for v, w in zip(line, widths, strict=True)).rstrip()
        for line in (names, *body)
    )


def table_rows(table: pyarrow.Table) -> list[dict[str, Any]]:
    """An Arrow table's rows, as `to_pylist` gives them; a value that Python has no type for is a
    text (`toft.core.arrow.values`)."""
    cells = zip(*map(values, table.columns), strict=True)
    return [dict(zip(table.column_names, row, strict=True)) for row in cells]


def table_text(table: pyarrow.Table, limit: int | None = None) -> str:
    """A fetched Arrow table as a plain table: its first `limit` rows (all by default) and
    how many more there are; with no rows, its columns and `(no rows)`."""
    shown = table if limit is None else table.slice(0, limit)
    rows = table_rows(shown)
    if not table.column_names:
        return "(no rows)"
    text = text_table(rows, table.column_names)
    if not rows:
        return text + "\n(no rows)"
    more = table.num_rows - len(rows)
    return text + (f"\n… {more} more rows" if more else "")


def html_table(header: Sequence[str], body: Sequence[Sequence[Any]], more: int = 0) -> str:
    """An HTML table; every key and value is escaped, so a value can never be markup."""
    e = html.escape
    out = ["<table>", "<tr>" + "".join(f"<th>{e(heading(h))}</th>" for h in header) + "</tr>"]
    out += ["<tr>" + "".join(f"<td>{e(cell(v))}</td>" for v in row) + "</tr>" for row in body]
    out.append("</table>")
    if more:
        out.append(f"<p>… {more} more rows</p>")
    return "\n".join(out)


def table_html(table: pyarrow.Table) -> str:
    """The first HTML_ROWS rows of an Arrow table, as a notebook shows them, each cell cut at
    HTML_WIDTH: what is shown stays in the notebook's file."""
    shown = table.slice(0, HTML_ROWS)
    cells = ([_short(v, HTML_WIDTH) for v in values(column)] for column in shown.columns)
    body = list(zip(*cells, strict=True))
    return html_table(table.column_names, body, table.num_rows - shown.num_rows)


def show_tables(shell: Any) -> None:
    """Have the notebook of `shell`, an IPython one, show an Arrow table as `table_html` does. A
    fetch returns one, which is its schema and its columns as text otherwise. What the notebook's
    owner chooses for tables stays, before this and after it. pyarrow is named, not loaded."""
    formatters = getattr(getattr(shell, "display_formatter", None), "formatters", None) or {}
    shows, place = formatters.get("text/html"), ("pyarrow.lib", "Table")
    if shows is None or shows.for_type_by_name(*place) is not None:
        return

    def shown(table: Any) -> str | None:
        # IPython moves this one from its names to its types as it is first used, and would no
        # longer look at a name that the owner gives it then
        theirs = shows.deferred_printers.get(place)
        return str(theirs(table)) if theirs is not None else table_html(table)

    shows.for_type_by_name(*place, shown)


def pandas() -> Any:
    """The pandas module; NOT_INSTALLED when it is not installed (toft never needs it)."""
    try:
        import pandas
    except ImportError:
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "NOT_INSTALLED",
            "pandas is not installed",
            "Use .to_arrow(), which needs nothing more, or install pandas beside toft: "
            "uv pip install pandas",
        ) from None
    return pandas


def _arrow_type(pa: Any, declared: type) -> Any:
    made = getattr(pa, ARROW_TYPES[declared])
    return made(pa.string()) if declared is list else made()


def _json_cells(record: dict[str, Any], names: Sequence[str]) -> dict[str, Any]:
    """`record` with each mapping, or list, under `names` as compact JSON text."""
    return {
        k: _compact(v) if k in names and isinstance(v, Mapping | list) else v
        for k, v in record.items()
    }


def _compact(value: Mapping[str, Any] | list[Any]) -> str:
    return json.dumps(value, default=as_text, separators=(",", ":"))


class _Table:
    """What both results turn into: Arrow and pandas, from their records."""

    def _records(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    def _columns(self) -> Columns | None:
        """The declared columns and their types, if any: Arrow then types each one."""
        return None

    def to_arrow(self) -> pyarrow.Table:
        """The records as a `pyarrow.Table`; a declared table's columns have their types,
        even with no row, or no value in a column."""
        import pyarrow as pa

        records, columns = self._records(), self._columns()
        if columns is None:
            return pa.Table.from_pylist(records)
        schema = pa.schema([(name, _arrow_type(pa, t)) for name, t in columns.items()])
        as_json = [name for name, t in columns.items() if t is dict]
        return pa.Table.from_pylist([_json_cells(r, as_json) for r in records], schema=schema)

    def to_pandas(self) -> Any:
        """The records as a `pandas.DataFrame`; NOT_INSTALLED when pandas is not installed."""
        records = self._records()
        return pandas().DataFrame(records)


class Item(_Table, Mapping[str, Any]):
    """One result record: a read-only mapping whose keys are also attributes.

    `item.name` and `item["name"]` are the same. Keys named like a mapping method (`items`,
    `keys`, `values`, `get`) or starting with `_` are reached only as `item["items"]`.
    `result` is the call's `ExecutionResult` (its run id and warnings). A list of records
    `tables` declares (a graph's `nodes` and `links`) is `Rows` with those columns; an item
    holding one turns into no single Arrow row: take each table's own."""

    def __init__(
        self,
        data: Mapping[str, Any],
        result: ExecutionResult | None = None,
        tables: Mapping[str, Columns] | None = None,
    ) -> None:
        declared = tables or {}
        self._data = {
            k: Rows(v, result, declared[k]) if k in declared and is_records(v) else v
            for k, v in data.items()
        }
        self._tables = [k for k, v in self._data.items() if isinstance(v, Rows)]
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
            raise AttributeError(with_names(f"no field {name!r}.", name, data, "Fields")) from None

    def __dir__(self) -> list[str]:
        return [*super().__dir__(), *self._data]

    def __repr__(self) -> str:
        flat = [
            "\n  ".join([f"{visible(k)}:", *_lines(v)])
            if _is_lines(v)
            else f"{visible(k)}: {cell(v)}"
            for k, v in self._data.items()
            if k not in self._tables
        ]
        tables = [f"{visible(k)}:\n{self._data[k]!r}" for k in self._tables]
        return "\n".join(flat + tables) or "(empty)"

    def _repr_html_(self) -> str:
        """A key and value table, and below it each text of several lines and each table, under
        its key."""
        e, texts = html.escape, [k for k, v in self._data.items() if _is_lines(v)]
        flat = [[k, v] for k, v in self._data.items() if k not in (*self._tables, *texts)]
        out = [html_table(["key", "value"], flat)] if flat or not self._data else []
        for key in texts:
            shown = "\n".join(_lines(self._data[key]))
            out.append(f"<p>{e(heading(key))}</p>\n<pre>{e(shown)}</pre>")
        for key in self._tables:
            out.append(f"<p>{e(key)}</p>\n{self._data[key]._repr_html_()}")
        return "\n".join(out)

    def _records(self) -> list[dict[str, Any]]:
        if self._tables:
            listed = ", ".join(f"{_reached(k)}.to_arrow()" for k in self._tables)
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "RESULT_HAS_TABLES",
                f"this result holds {many} tables, which make no single row"
                if (many := len(self._tables)) > 1
                else "this result holds a table, which is more than a row",
                f"Take one table: {listed} (or .to_pandas()).",
            )
        return [dict(self._data)]


def _reached(key: str) -> str:
    """How a cell reaches the field `key` of an item: `.nodes`, and `["items"]`, as a mapping has
    a method of that name."""
    return f'["{key}"]' if key.startswith("_") or hasattr(Item, key) else f".{key}"


class Previewed(Item):
    """A report with a preview of the rows it is about (`files.show`): it reads as the
    report's `Item`, a notebook shows the preview below it, and `to_arrow()` and `to_pandas()`
    give the preview (None when there was nothing to show)."""

    def __init__(
        self, data: Mapping[str, Any], result: ExecutionResult | None, preview: pyarrow.Table | None
    ) -> None:
        super().__init__(data, result)
        self._preview = preview

    def to_arrow(self) -> pyarrow.Table | None:  # type: ignore[override]
        return self._preview

    def to_pandas(self) -> Any:
        return None if self._preview is None else pandas().DataFrame(table_rows(self._preview))

    def __repr__(self) -> str:
        report = super().__repr__()
        return report if self._preview is None else f"{report}\n\n{table_text(self._preview)}"

    def _repr_html_(self) -> str:
        report = super()._repr_html_()
        return report if self._preview is None else f"{report}\n{table_html(self._preview)}"


class Rows(_Table, Sequence[dict[str, Any]]):
    """A list of records, with a plain table, an HTML table for notebooks, Arrow and pandas.
    `result` is the call's `ExecutionResult`."""

    def __init__(
        self,
        rows: Sequence[Mapping[str, Any]],
        result: ExecutionResult | None = None,
        columns: Columns | None = None,
    ) -> None:
        self._rows = [dict(r) for r in rows]
        self.result = result
        self.columns = dict(columns) if columns is not None else None

    @overload
    def __getitem__(self, i: int) -> dict[str, Any]: ...

    @overload
    def __getitem__(self, i: slice) -> Rows: ...

    def __getitem__(self, i: int | slice) -> dict[str, Any] | Rows:
        if isinstance(i, slice):
            return Rows(self._rows[i], self.result, self.columns)
        return self._rows[i]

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
        return html_table(cols, body, len(self._rows) - len(shown))

    def _records(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self._rows]

    def _columns(self) -> Columns | None:
        return self.columns


def is_records(value: Any) -> bool:
    """Whether `value` is a list of records (mappings), which shows as a table."""
    return isinstance(value, list | tuple) and all(isinstance(r, Mapping) for r in value)


def is_table(report: Mapping[str, Any]) -> bool:
    """Whether a report is one list of records, which shows as a table."""
    return len(report) == 1 and is_records(next(iter(report.values())))
