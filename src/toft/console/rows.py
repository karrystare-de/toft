"""The rows of a cursor's batch as a page shows them: every value as text the server made, since a
browser's numbers lose a digit past 2**53, and its dates know no nanosecond.

A null is None, which is no text, so the page can show it apart from an empty one. A text is cut to
what a grid shows (`{"cut": ..., "size": characters}`), shorter in a wide batch, and its whole is
given beside (`Page.whole`) for the server to keep until it is asked for. A number, a moment and a
yes or no are never cut.

The page sorts by these texts and copies them for Excel, and reads them with patterns of its own
(console/src/gridsort.ts and gridcopy.ts): who writes one here in another way changes those.
`console/tests/cells.json` has a column of every type as this module says it, for both sides'
tests (test_rows.py writes it)."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal

from toft.core.arrow import decimal_text, duration_text, holds, length_text, lengths_said, values

if TYPE_CHECKING:
    import pyarrow as pa

CELL_MAX = 300  # characters of a text a page gets, and the fewest it gets of one in a wide batch
CELL_MIN = 40
TEXT_MAX = 4_000_000  # characters of a batch, about: what a page gets in one answer

type Kind = Literal["number", "text", "time", "yes_no", "binary", "nested"]
type Cell = str | None | dict[str, Any]

_WHOLE: tuple[Kind, ...] = ("number", "time", "yes_no")
_PER_SECOND = {"s": 1, "ms": 1_000, "us": 1_000_000, "ns": 1_000_000_000}
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_DAY_S = 86_400
_FLOATS = {"nan": "NaN", "inf": "Infinity", "-inf": "-Infinity"}


@dataclass(frozen=True)
class Page:
    """A batch: its columns, its rows (a cell by its column's place, as two may share a name), and
    the whole text of each cell that was cut, by its row and column."""

    columns: list[dict[str, str]]
    rows: list[list[Cell]]
    whole: dict[tuple[int, int], str]


def page_of(table: pa.Table, *, text_max: int = TEXT_MAX) -> Page:
    kinds = [_kind(field.type) for field in table.schema]
    columns = [
        {"name": field.name, "type": str(field.type), "kind": kind}
        for field, kind in zip(table.schema, kinds, strict=True)
    ]
    most = min(CELL_MAX, max(CELL_MIN, text_max // max(1, table.num_rows * table.num_columns)))
    whole: dict[tuple[int, int], str] = {}
    shown: list[list[Cell]] = []
    for at, (column, kind) in enumerate(zip(table.columns, kinds, strict=True)):
        cells: list[Cell] = []
        for row, text in enumerate(_texts(column)):
            if text is None or len(text) <= most or kind in _WHOLE:
                cells.append(text)
            else:
                whole[row, at] = text
                cells.append({"cut": text[:most], "size": len(text)})
        shown.append(cells)
    rows = [list(row) for row in zip(*shown, strict=True)]
    return Page(columns, rows, whole)


def _kind(t: pa.DataType) -> Kind:
    import pyarrow.types as is_

    if is_.is_dictionary(t):
        return _kind(t.value_type)
    if is_.is_integer(t) or is_.is_floating(t) or is_.is_decimal(t):
        return "number"
    if is_.is_temporal(t):
        return "time"
    if is_.is_boolean(t):
        return "yes_no"
    if is_.is_binary(t) or is_.is_large_binary(t) or is_.is_fixed_size_binary(t):
        return "binary"
    return "nested" if is_.is_nested(t) else "text"


def _texts(column: pa.ChunkedArray) -> Iterator[str | None]:
    import pyarrow as pa
    import pyarrow.types as is_

    t = column.type
    if is_.is_dictionary(t):
        yield from _texts(column.cast(t.value_type))
        return
    said: Callable[[Any], str] = _said
    if is_.is_floating(t):  # as text in Arrow: a 32-bit 0.1 is 0.1, and not 0.10000000149011612
        column, said = column.cast(pa.string()), lambda text: _FLOATS.get(text, text)
    elif is_.is_timestamp(t):
        unit, zone = t.unit, _zone(t.tz)
        column, said = column.cast(pa.int64()), lambda n: _moment(n, unit, zone)
    elif is_.is_date(t):
        a_day = 1 if is_.is_date32(t) else _DAY_S * 1000
        column = column.cast(pa.int32() if is_.is_date32(t) else pa.int64())
        said = lambda n: _day(n // a_day)  # noqa: E731
    elif is_.is_time(t):
        unit = t.unit
        column = column.cast(pa.int32() if is_.is_time32(t) else pa.int64())
        said = lambda n: _clock(*divmod(n, _PER_SECOND[unit]), unit)  # noqa: E731
    elif is_.is_duration(t):
        a_tick = _PER_SECOND["ns"] // _PER_SECOND[t.unit]
        column, said = column.cast(pa.int64()), lambda n: duration_text(n * a_tick)
    elif is_.is_interval(t):
        said = lambda parts: length_text(*parts)  # noqa: E731
    elif is_.is_nested(t) and holds(t, _is_length):
        said = lambda value: _said(lengths_said(value))  # noqa: E731
    for value in values(column):
        yield None if value is None else said(value)


def _is_length(t: pa.DataType) -> bool:
    import pyarrow.types as is_

    return is_.is_interval(t) or is_.is_duration(t)


def _said(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Decimal):
        return decimal_text(value)
    if isinstance(value, bytes):
        return "0x" + value.hex()
    if isinstance(value, dict | list):
        return json.dumps(value, ensure_ascii=False, default=_said)
    return str(value)


def _zone(name: str | None) -> Any:
    if name is None:
        return None
    from zoneinfo import ZoneInfo

    try:  # Arrow's own way to say a fixed one
        return datetime.strptime(name, "%z").tzinfo
    except ValueError:
        pass
    try:
        return ZoneInfo(name)
    except (ValueError, LookupError):
        return UTC  # a zone nobody knows: a file may name any. The column's type says it


def _moment(n: int, unit: str, zone: Any) -> str:
    """A moment as SQL writes one, with its offset when the column has a zone; one that Python's
    calendar does not hold, as its number."""
    seconds, part = divmod(n, _PER_SECOND[unit])
    try:
        at = _EPOCH + timedelta(seconds=seconds)
        if zone is not None:
            at = at.astimezone(zone)
    except OverflowError:
        return f"{n} {unit} from 1970-01-01"
    day = f"{at.year:04d}-{at.month:02d}-{at.day:02d}"
    clock = _clock(at.hour * 3600 + at.minute * 60 + at.second, part, unit)
    offset = "" if zone is None else at.strftime("%:z")
    return f"{day} {clock}{offset}"


def _day(n: int) -> str:
    try:
        return (_EPOCH + timedelta(days=n)).date().isoformat()
    except OverflowError:
        return f"{n} days from 1970-01-01"


def _clock(seconds: int, part: int, unit: str) -> str:
    """`09:05:07.5`: the part of a second as far as it goes."""
    text = f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"
    if not part:
        return text
    places = len(str(_PER_SECOND[unit])) - 1
    return f"{text}.{part:0{places}d}".rstrip("0")
