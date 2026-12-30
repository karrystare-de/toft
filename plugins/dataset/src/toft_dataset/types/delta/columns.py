"""Column types as Delta keeps them, and which new rows fit a table's columns.

Delta has fewer types than Arrow, so a first write keeps some as others (`stored`): every
timestamp in microseconds (an aware one in UTC), an unsigned integer as the signed one a size
wider, views, large and fixed types as the plain ones, date64 as date32, decimal32/64 as
decimal128, and a dictionary as its values. Delta has no type for the rest (`held`: float16,
time, duration, interval, a decimal of more than 38 digits, unions and others), so a column
of one is refused before deltalake sees it (TYPE_NOT_IN_DELTA).

An append takes the rows a first write took, and the lossless widenings of them (`fits`):
deltalake would cast an appended column to the table's type, also when that changes the
value (1.5 into int64 is 1, a number into text is text).

A day outside Python's calendar goes into no table: one such day in a file, and deltalake can't
read the statistics of the whole table. Nor does a moment that the Delta log can't say, outside the
years 0 to 9999 (`Side`): a reader that filters by the log then passes over its whole file.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Iterator, Sequence
from enum import StrEnum
from typing import TYPE_CHECKING

from toft.core.arrow import holds, is_list, is_list_view, retyped, structs
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.sql import ident

if TYPE_CHECKING:
    import pyarrow as pa

MAX_DIGITS = 38  # decimal128's most digits, and Delta's: such a column cannot widen
_SIGNED_BITS = {8: 16, 16: 32, 32: 64, 64: 64}  # an unsigned integer's bits: Delta's signed


def stored(type_: pa.DataType) -> pa.DataType:
    """The type Delta keeps for a column of `type_`, as a first write makes it; `type_`
    itself when Delta keeps it as it is, or has none for it (see `held`)."""
    return retyped(type_, _kept)


def held(type_: pa.DataType) -> bool:
    """Whether Delta has a type for `type_`, a type `stored` gives: null, bool, a signed
    integer, float32/64, string, binary, date32, a timestamp in microseconds, a decimal of at
    most 38 digits, and lists, maps and structs of those. deltalake refuses any other
    (float16, time, duration, interval, decimal256(76, 2), a union) with an error that names
    no column, so `Fit` refuses it first."""
    import pyarrow as pa

    t = pa.types
    if t.is_struct(type_):
        return all(held(field.type) for field in type_)
    if t.is_map(type_):
        return held(type_.key_type) and held(type_.item_type)
    if t.is_list(type_):
        return held(type_.value_type)
    if t.is_timestamp(type_):
        return type_.unit == "us"
    if t.is_decimal128(type_):
        return type_.precision <= MAX_DIGITS
    leaves = (t.is_null, t.is_boolean, t.is_signed_integer, t.is_float32, t.is_float64)
    plain = (t.is_string, t.is_binary, t.is_date32)
    return any(kind(type_) for kind in (*leaves, *plain))


def _kept(type_: pa.DataType) -> pa.DataType:
    """`stored` for a type outside lists, maps, structs and dictionaries."""
    import pyarrow as pa

    t = pa.types
    if t.is_timestamp(type_):
        return pa.timestamp("us", "UTC" if type_.tz else None)
    if t.is_unsigned_integer(type_):
        return pa.type_for_alias(f"int{_SIGNED_BITS[type_.bit_width]}")
    if t.is_large_string(type_) or t.is_string_view(type_):
        return pa.string()
    if t.is_large_binary(type_) or t.is_binary_view(type_) or t.is_fixed_size_binary(type_):
        return pa.binary()
    if t.is_date64(type_):
        return pa.date32()
    if t.is_decimal(type_) and not t.is_decimal128(type_) and type_.precision <= MAX_DIGITS:
        return pa.decimal128(type_.precision, type_.scale)
    return type_


def fits(given: pa.DataType, column: pa.DataType) -> bool:
    """Whether an appended column of type `given` goes into a table's column of type
    `column` with every value kept: the type Delta keeps for it (`stored`) is the column's,
    or widens into it without loss.

    A widening is an integer into a wider one of its sign; a float into one as wide or
    wider; a decimal into one with at least its scale and its whole digits (an integer is a
    decimal of its whole digits: int64 has 19); a timestamp into one of its zone, or of any
    zone when both have one (the same instant); dictionaries, lists, maps and structs whose
    parts fit; and an all-null column into any. No integer fits a float (a float holds 24 or
    53 bits of one), and number and text never mix.

    A decimal column of `MAX_DIGITS` cannot be widened, so it takes a decimal of a smaller
    scale or an integer even when its whole digits are fewer; an unsigned integer also fits
    a signed column of its own width (tables made before Delta's types were chosen here hold
    such columns). The write's cast refuses a value too large for the column in both."""
    import pyarrow as pa

    t = pa.types
    if t.is_dictionary(given):
        return fits(given.value_type, column)
    if t.is_struct(given) and t.is_struct(column):
        theirs = {field.name: field.type for field in column}
        names = {field.name for field in given}
        return names == set(theirs) and all(fits(f.type, theirs[f.name]) for f in given)
    if t.is_map(given) and t.is_map(column):
        return fits(given.key_type, column.key_type) and fits(given.item_type, column.item_type)
    if is_list(given) and is_list(column):
        return fits(given.value_type, column.value_type)
    if t.is_unsigned_integer(given) and t.is_signed_integer(column):
        return column.bit_width >= given.bit_width
    return _widens(stored(given), column)


def _widens(given: pa.DataType, column: pa.DataType) -> bool:
    """`fits` for a type Delta keeps, outside lists, maps and structs."""
    import pyarrow as pa

    t = pa.types
    if given.equals(column) or t.is_null(given):
        return True
    if t.is_integer(given) and t.is_integer(column):
        if t.is_signed_integer(given) == t.is_signed_integer(column):
            return column.bit_width >= given.bit_width
        return t.is_signed_integer(column) and column.bit_width > given.bit_width
    if t.is_floating(given) and t.is_floating(column):
        return column.bit_width >= given.bit_width
    if t.is_decimal128(column) and (t.is_decimal128(given) or t.is_integer(given)):
        whole, scale = _digits(given)
        room = column.precision - column.scale >= whole or column.precision == MAX_DIGITS
        return column.scale >= scale and room
    if t.is_timestamp(given) and t.is_timestamp(column):
        zones = given.tz == column.tz or bool(given.tz and column.tz)
        return given.unit == column.unit and zones
    return False


def _digits(type_: pa.DataType) -> tuple[int, int]:
    """A decimal's whole digits and scale; an integer's whole digits (the most its values
    have) and 0."""
    import pyarrow as pa

    if pa.types.is_integer(type_):
        signed = pa.types.is_signed_integer(type_)
        return len(str(2 ** (type_.bit_width - signed))), 0
    return type_.precision - type_.scale, type_.scale


def repeated_names(fields: Iterable[pa.Field], path: str = "") -> list[str]:
    """Each name given more than once among `fields`, ignoring case (Delta takes `a` and `A`
    as one column), by its path, in the order first given (`id twice`, or `a and A` when the
    cases differ); then those of each struct a field is or holds, in a list, map (its key
    too) or dictionary (`s.a and s.A`)."""
    groups: dict[str, list[str]] = {}
    for field in fields:
        groups.setdefault(field.name.casefold(), []).append(path + field.name)
    said: list[str] = []
    for group in (group for group in groups.values() if len(group) > 1):
        if len(set(group)) == 1:
            times = "twice" if len(group) == 2 else f"{len(group)} times"
            said.append(f"{group[0]} {times}")
        else:
            said.append(f"{', '.join(group[:-1])} and {group[-1]}")
    for field in fields:
        for struct in structs(field.type):
            said += repeated_names(struct, f"{path}{field.name}.")
    return said


def key_columns(
    table: str, keys: Sequence[str], given: pa.Schema, current: pa.Schema | None
) -> tuple[str, ...]:
    """The columns a merge's `keys` name, in whatever case, as the new rows (`given`) have them.
    INVALID_PARAMS for one that the rows or the table (`current`; None: there is none yet)
    lack, for one named twice, and for one of lists, maps or structs, which have no equal that
    both the merge and its contract's test would find."""
    import pyarrow as pa

    columns = {field.name.lower(): field for field in given}
    for schema, side in ((given, "the new rows have"), (current, f"{table} has")):
        names = [] if schema is None else schema.names
        lower = {name.lower() for name in names}
        if schema is not None and (missing := [k for k in keys if k.lower() not in lower]):
            near = "".join(f"{did_you_mean(key, names)} " for key in missing).lstrip()
            raise _bad_keys(
                f"names what is not among the columns {side}: {', '.join(missing)}",
                f"{near}`keys` are columns of both the new rows and the table; {side}: "
                f"{', '.join(names)}.",
            )
    found = [columns[key.lower()] for key in keys]
    names = [field.name for field in found]
    if twice := [name for name in dict.fromkeys(names) if names.count(name) > 1]:
        raise _bad_keys(
            f"names a column twice: {', '.join(twice)}",
            "Name each column in `keys` once; its case does not matter.",
        )
    if nested := [f"{f.name} ({f.type})" for f in found if pa.types.is_nested(stored(f.type))]:
        raise _bad_keys(
            f"names a column whose values are not single ones: {', '.join(nested)}",
            "Name columns of numbers, text, dates and the like in `keys`.",
        )
    return tuple(names)


def _bad_keys(problem: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", f"`keys` {problem}", hint)


def _unview(values: pa.Array) -> pa.Array:
    """`values` with every list view in it made a plain list, and every dictionary decoded,
    values kept. pyarrow casts a list view wrong (26.0.1: an invalid offsets buffer, or
    `[[1]]` read back as `[[]]`), and decodes no dictionary of string or binary views (no
    `take` kernel), so neither reaches a cast."""
    import pyarrow as pa
    import pyarrow.compute as pc

    type_ = values.type
    if not holds(type_, _view_or_dictionary):
        return values
    if pa.types.is_dictionary(type_):
        return _decoded(values)
    mask = values.is_null()
    if pa.types.is_struct(type_):
        children = [_unview(child) for child in values.flatten()]
        fields = [field.with_type(child.type) for field, child in zip(type_, children, strict=True)]
        return pa.StructArray.from_arrays(children, fields=fields, mask=mask)
    if pa.types.is_map(type_):
        offsets, keys, items = _map_parts(values)
        return pa.MapArray.from_arrays(offsets, _unview(keys), _unview(items), mask=mask)
    lengths = pc.fill_null(pc.list_value_length(values), 0)
    zero = pa.array([0], pa.int32())
    offsets = pa.concat_arrays([zero, pc.cumulative_sum(lengths).cast(pa.int32())])
    inner = _unview(values.flatten())  # the slice's values, without those behind a null
    listed = pa.list_(type_.value_field.with_type(inner.type))
    return pa.ListArray.from_arrays(offsets, inner, type=listed, mask=mask)


def _decoded(values: pa.DictionaryArray) -> pa.Array:
    """A dictionary column's values, row by row: the dictionary's own values are made plain
    first (views cast to string and binary), then looked up by the indices, so a null in
    either, and a slice's offset, are kept."""
    import pyarrow as pa

    words = _unview(values.dictionary)
    words = words.cast(retyped(words.type, _unviewed), safe=True)
    return pa.DictionaryArray.from_arrays(values.indices, words).dictionary_decode()


def _view_or_dictionary(type_: pa.DataType) -> bool:
    import pyarrow as pa

    return is_list_view(type_) or pa.types.is_dictionary(type_)


def _unviewed(type_: pa.DataType) -> pa.DataType:
    import pyarrow as pa

    if pa.types.is_string_view(type_):
        return pa.string()
    return pa.binary() if pa.types.is_binary_view(type_) else type_


def _map_parts(values: pa.MapArray) -> tuple[pa.Array, pa.Array, pa.Array]:
    """A map array's offsets (from 0), keys and items: no kernel flattens a map."""
    import pyarrow.compute as pc

    ends = values.offsets
    first, last = ends[0].as_py(), ends[-1].as_py()
    entries = values.values.slice(first, last - first)
    return pc.subtract(ends, first), entries.field(0), entries.field(1)


def _nanos(type_: pa.DataType) -> bool:
    import pyarrow as pa

    return pa.types.is_timestamp(type_) and type_.unit == "ns"


def _micros(type_: pa.DataType) -> pa.DataType:
    import pyarrow as pa

    return pa.timestamp("us", type_.tz) if _nanos(type_) else type_


def _as_decimal(type_: pa.DataType) -> pa.DataType:
    import pyarrow as pa

    return pa.decimal128(MAX_DIGITS, 0) if pa.types.is_integer(type_) else type_


def _sub_micros(values: pa.Array) -> int:
    """How many ns timestamps in `values` (also in its lists, maps and structs) have a part
    below the microsecond."""
    import pyarrow as pa
    import pyarrow.compute as pc

    type_ = values.type
    if _nanos(type_):
        ns = values.cast(pa.int64())
        whole = pc.multiply(pc.divide(ns, 1000), 1000)
        return pc.sum(pc.not_equal(ns, whole)).as_py() or 0
    if pa.types.is_struct(type_):
        return sum(_sub_micros(child) for child in values.flatten())
    if pa.types.is_map(type_):
        _, keys, items = _map_parts(values)
        return _sub_micros(keys) + _sub_micros(items)
    return _sub_micros(values.flatten()) if is_list(type_) else 0


class Fit:
    """The types new rows are written as, and each batch cast to them: for a column the
    table has (an append), the table's own type; otherwise the type Delta keeps for it
    (`stored`). Nothing changes on the way in, unseen:

    - a null in a column the table requires, or in a struct field it requires where the
      struct is there, is NULL_IN_REQUIRED_COLUMN, named by its path (`s.t.x`); with no
      table to append to (a first write, an overwrite), what the rows' own schema requires,
      as the table will (deltalake would keep such a struct as a null one, its other
      fields lost);
    - a timestamp's part below the microsecond is cut, as Delta keeps no less, and counted
      in `truncated` (TIMESTAMP_TRUNCATED), the one change a write makes;
    - any other value the safe cast would change is VALUE_DOES_NOT_FIT, and so is a day or a
      moment that a lake table can't hold (`outside_calendar`), wherever it stands in a column.

    A column of a type Delta has none for is TYPE_NOT_IN_DELTA, here, before a row is read;
    so is a cast pyarrow has no kernel for. No error holds a value: pyarrow's message does, so
    it is never used.

    `partitions` are the columns another tool partitioned the table by. Delta keeps their values
    as text, with none for an empty one: it is made the null it becomes, so that a contract and
    a merge's keys see that too. Bytes can't be kept so: BINARY_PARTITION."""

    def __init__(
        self,
        table: str,
        given: pa.Schema,
        current: pa.Schema | None,
        partitions: Collection[str] = (),
    ) -> None:
        import pyarrow as pa

        unheld = [(field.name, field.type) for field in given if not held(stored(field.type))]
        if unheld:  # all at once: one retry can cast them all
            raise _not_in_delta(unheld)
        theirs = {} if current is None else {field.name: field.type for field in current}
        fields = [
            field.with_type(theirs[field.name] if field.name in theirs else stored(field.type))
            for field in given
        ]
        self.schema: pa.Schema = pa.schema(fields, metadata=given.metadata)
        self.table = table
        parts = [field for field in fields if field.name in partitions]
        if binary := [field.name for field in parts if pa.types.is_binary(field.type)]:
            raise _binary_partition(table, binary)
        self.no_empty = {field.name for field in parts if pa.types.is_string(field.type)}
        self.own = current is None  # the rows' own schema is the table's
        required = _required(given if current is None else current)
        self.required: tuple[tuple[str, ...], ...] = tuple(sorted(required))
        self.dated = [n for n, field in enumerate(fields) if holds(field.type, _is_dated)]
        self.truncated: dict[str, int] = {}

    def require(self, rows: pa.Table | pa.RecordBatch, *, every: bool) -> None:
        """NULL_IN_REQUIRED_COLUMN when a column or struct field the table requires has a
        null in `rows` (with no table, their own schema's); `every` when they are all the
        rows, so the count is theirs."""
        for path in self.required:
            indices = rows.schema.get_all_field_indices(path[0])
            nulls = sum(_missing(rows.column(i), path[1:]) for i in indices)
            if nulls:
                raise _null_in_required(self.table, path, nulls, every=every, own=self.own)

    def __call__(self, batch: pa.RecordBatch) -> pa.RecordBatch:
        import pyarrow as pa

        self.require(batch, every=False)
        if not batch.schema.equals(self.schema):
            columns = [
                self.column(field.name, values, to.type)
                for values, field, to in zip(batch.columns, batch.schema, self.schema, strict=True)
            ]
            batch = pa.RecordBatch.from_arrays(columns, schema=self.schema)
        for n in self.dated:
            if sides := outside_calendar(batch.column(n)):
                raise OutsideCalendar(self.table, batch.schema.field(n), sides[0])
        return self._with_nulls(batch) if self.no_empty else batch

    def _with_nulls(self, batch: pa.RecordBatch) -> pa.RecordBatch:
        """`batch` with a null for each empty text in a partition column."""
        import pyarrow as pa
        import pyarrow.compute as pc

        columns = [
            pc.if_else(pc.equal(values, ""), pa.scalar(None, values.type), values)
            if name in self.no_empty
            else values
            for name, values in zip(batch.schema.names, batch.columns, strict=True)
        ]
        # of no schema, which could require the column: then it is refused by its name
        self.require(pa.RecordBatch.from_arrays(columns, self.schema.names), every=False)
        return pa.RecordBatch.from_arrays(columns, schema=self.schema)

    def column(self, name: str, values: pa.Array, to: pa.DataType) -> pa.Array:
        """Column `name`'s `values` cast to `to`, as a batch's columns are: timestamps cut to
        microseconds (counted), integers widened into a decimal, every other value cast
        safely. VALUE_DOES_NOT_FIT for a value the cast would change; TYPE_NOT_IN_DELTA when
        pyarrow has no kernel for the cast. Never pyarrow's message, which holds values."""
        import pyarrow as pa

        given = values.type
        if given.equals(to):
            return values
        try:
            values = _unview(values)
            if holds(values.type, _nanos):
                cut = _sub_micros(values)
                if cut:
                    self.truncated[name] = self.truncated.get(name, 0) + cut
                values = values.cast(retyped(values.type, _micros), safe=False)
            if holds(values.type, pa.types.is_integer) and holds(to, pa.types.is_decimal):
                # pyarrow refuses int64 into decimal128(38, 20) outright, even for 5
                values = values.cast(retyped(values.type, _as_decimal), safe=True)
            return _cast(values, to)
        except pa.ArrowInvalid:
            if pa.types.is_timestamp(given) and pa.types.is_timestamp(to):
                # more seconds than an int64 of microseconds has room for
                raise OutsideCalendar(self.table, pa.field(name, to), _far(values)) from None
            raise _does_not_fit(self.table, name, given, to) from None
        except pa.ArrowNotImplementedError:  # the type, not a value: no kernel casts it
            raise _not_in_delta([(name, given)]) from None


def _cast(values: pa.Array, to: pa.DataType) -> pa.Array:
    """`values` cast to `to` with a safe cast; a struct field by field, into `to`'s fields
    with its own nulls kept. A field `to` requires can hold a null under a null struct
    (Parquet puts one there), where nothing is missing; pyarrow's cast, and its view,
    refuse such a field, and `Fit.require` has already refused one that is missing."""
    import pyarrow as pa

    if not (pa.types.is_struct(values.type) and pa.types.is_struct(to)):
        return values.cast(to, safe=True)
    children = [_cast(values.field(field.name), field.type) for field in to]
    return pa.StructArray.from_arrays(children, fields=list(to), mask=values.is_null())


# -- days and moments that Python's calendar has not ----------------------------------------------


class Side(StrEnum):
    """Where a day or a moment is that a lake table can't hold. DuckDB, Arrow and a Parquet file
    have it: `date '9999-12-31' + 1`, or 'infinity'.

    A moment of the year 0 is let in: .NET writes an empty DateTime as 0001-01-01T00:00:00 with the
    local zone's offset, which in UTC may be the evening before, and every reader takes it."""

    AFTER = "after 9999-12-31"
    BEFORE = "before 0001-01-01"  # a day
    LONG_BEFORE = "before the year 0"  # a moment


_FIRST, _LAST = -719_162, 2_932_896  # 0001-01-01 and 9999-12-31, in days since 1970
_YEAR_0 = _FIRST - 366
_A_DAY = 86_400 * 10**6  # in microseconds


def _is_dated(type_: pa.DataType) -> bool:
    import pyarrow as pa

    return pa.types.is_date32(type_) or pa.types.is_timestamp(type_)


def outside_calendar(values: pa.Array) -> tuple[Side, ...]:
    """The sides on which a day or a moment of `values`, of a type that Delta keeps, is outside
    the calendar, also in their lists, maps and structs: none of them, in most columns. What
    stands behind a null is no value."""
    import pyarrow as pa
    import pyarrow.compute as pc

    type_ = values.type
    if not holds(type_, _is_dated):
        return ()
    if pa.types.is_struct(type_):
        parts = values.flatten()
    elif pa.types.is_map(type_):
        parts = list(_map_parts(values)[1:])
    elif is_list(type_):
        parts = [values.flatten()]
    else:
        day = pa.types.is_date32(type_)
        # as numbers: Python has no value for a day that is outside
        ends = pc.min_max(values.view(pa.int32() if day else pa.int64())).as_py()
        if ends["min"] is None:
            return ()
        first, last = (_FIRST, _LAST) if day else (_YEAR_0 * _A_DAY, (_LAST + 1) * _A_DAY - 1)
        before = Side.BEFORE if day else Side.LONG_BEFORE
        there = {Side.AFTER: ends["max"] > last, before: ends["min"] < first}
        return tuple(side for side, is_so in there.items() if is_so)
    found = {side for part in parts for side in outside_calendar(part)}
    return tuple(side for side in Side if side in found)


def _far(values: pa.Array) -> Side:
    """The side of moments of which one is too far for microseconds."""
    import pyarrow as pa
    import pyarrow.compute as pc

    ends = pc.min_max(values.view(pa.int64())).as_py()
    return Side.AFTER if ends["max"] > -ends["min"] else Side.LONG_BEFORE


def within_calendar(column: str, type_: pa.DataType, sides: Iterable[Side]) -> str:
    """A column (as SQL has it) of days or moments in SQL, each one outside the calendar made the
    first or the last there is. Not by `least`, which gives that one for a null too; and with no
    single quote in it, so that it goes into a command."""
    import pyarrow as pa

    said = column
    for side in sides:
        last = side is Side.AFTER
        day = "9999, 12, 31" if last else "1, 1, 1"
        end = f"make_date({day})"
        if pa.types.is_timestamp(type_):
            made = "make_timestamptz" if type_.tz else "make_timestamp"
            end = f"{made}({day}, {'23, 59, 59.999999' if last else '0, 0, 0'})"
        said = f"if({column} {'>' if last else '<'} {end}, {end}, {said})"
    return said


class OutsideCalendar(HandlerError):
    """VALUE_DOES_NOT_FIT for a day or a moment on `side` of the calendar in the column `field`."""

    def __init__(self, table: str, field: pa.Field, side: Side) -> None:
        import pyarrow as pa

        what = "a day" if holds(field.type, pa.types.is_date32) else "a moment"
        if pa.types.is_nested(field.type):
            why = ", which Python has no value for"
        elif what == "a day":
            why = ", which a lake table can't give back"
        else:
            why = ": a filter could then pass over good rows beside it"
        super().__init__(
            ErrorCategory.INVALID_INPUT,
            "VALUE_DOES_NOT_FIT",
            f"{field.name} ({field.type}) has {what} {side}{why}; nothing was written to {table}",
        )
        self.field, self.side = field, side
        self.say_the_way_out(None)

    def say_the_way_out(self, caller: str | None) -> None:
        """Set the hint, for rows that `caller` gave (a module; None: a person's own)."""
        import pyarrow as pa

        last = self.side is Side.AFTER
        end = "9999-12-31" if last else "0001-01-01"
        nested = pa.types.is_nested(self.field.type)
        column = ident(self.field.name)
        kept = "" if nested else within_calendar(column, self.field.type, [self.side])
        if caller == "files" and not nested:
            types = json.dumps({"types": {self.field.name: "string"}}, ensure_ascii=False)
            how = (
                f"Read the column as text, by the options of the file's format: csv={types}, or "
                f"--csv '{types}' in a terminal (JSON: json= and --json-opts; Excel and XML have "
                "`types` too; Parquet has not: read it in a pipeline, with a `sql` step)"
            )
        elif caller == "pipeline" and not nested:
            how = (
                f"Keep it at the {'last' if last else 'first'} there is, in a `sql` step before "
                f"the write: `select * replace ({kept} as {column}) from input`"
            )
        elif caller in (None, "dataset") and not nested:
            how = f"Keep it at the {'last' if last else 'first'} there is, in SQL: `{kept}`"
        else:
            how = f"Put {end} in its place where the rows are made"
        self.hint = f"{how}; or leave it empty (null)."


def _does_not_fit(table: str, column: str, given: pa.DataType, to: pa.DataType) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "VALUE_DOES_NOT_FIT",
        f"a value in {column} ({given}) doesn't fit {table}'s {to} column; nothing was written",
        "Write it as a wider type (for a file, its `types` option), or replace the table with "
        "--mode overwrite.",
    )


def _binary_partition(table: str, columns: list[str]) -> HandlerError:
    named = ", ".join(columns)
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "BINARY_PARTITION",
        f"{table} is partitioned by {named}, of bytes: Delta would keep them as text, and other "
        "bytes would be read back; nothing was written",
        f"Write {named} as text (hex, say) with --mode overwrite, which keeps the partitions; "
        "or write a new table: toft partitions none.",
    )


def _not_in_delta(columns: list[tuple[str, pa.DataType]]) -> HandlerError:
    """TYPE_NOT_IN_DELTA naming every column and its type: `t is time64[us] and d is
    duration[us]`."""
    said = [f"{name} is {type_}" for name, type_ in columns]
    listed = said[0] if len(said) == 1 else f"{', '.join(said[:-1])} and {said[-1]}"
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "TYPE_NOT_IN_DELTA",
        f"{listed}, which a lake table can't hold",
        "Cast them first: for a CSV, Excel, JSON or XML file, its `types` option (e.g. a time "
        "of day as `string`); for a Parquet file or a table you pass, cast the columns before "
        "you write them; or leave them out.",
    )


def _required(fields: Iterable[pa.Field], path: tuple[str, ...] = ()) -> Iterator[tuple[str, ...]]:
    """The path of each column the table requires, and of each field it requires inside a
    struct, at any depth: `("s", "t", "x")`."""
    import pyarrow as pa

    for field in fields:
        here = (*path, field.name)
        if not field.nullable:
            yield here
        if pa.types.is_struct(field.type):
            yield from _required(field.type, here)


def _missing(values: pa.Array | pa.ChunkedArray, path: tuple[str, ...]) -> int:
    """How many rows of a column have no value at `path` (struct fields in it; none: the
    column itself) where every struct on the way is there: a null struct misses nothing.
    A column that is no struct there is left to the cast."""
    import pyarrow as pa
    import pyarrow.compute as pc

    if not path:
        return values.null_count
    parent = values
    for name in path[:-1]:
        if not pa.types.is_struct(parent.type):
            return 0
        parent = pc.struct_field(parent, name)  # null where a struct on the way is
    if not pa.types.is_struct(parent.type):
        return 0
    child = pc.struct_field(parent, path[-1])
    return pc.sum(pc.and_(pc.is_null(child), pc.is_valid(parent))).as_py() or 0


def _null_in_required(
    table: str, path: tuple[str, ...], nulls: int, *, every: bool, own: bool
) -> HandlerError:
    """`own` when the rows' own schema requires the value (a first write, an overwrite):
    replacing the table would not help, the schema would."""
    rows = f"{nulls} row has" if nulls == 1 else f"{nulls} rows have"
    counted = f"{'' if every else 'at least '}{rows} none"
    name = ".".join(path)
    kind = "column" if len(path) == 1 else "field"
    if own:
        return HandlerError(
            ErrorCategory.INVALID_INPUT,
            "NULL_IN_REQUIRED_COLUMN",
            f"the rows' own schema requires their {name} {kind}, and {counted}; nothing was "
            f"written to {table}",
            f"Fill or drop the rows with no {name}, or make {name} nullable in the schema of "
            "the rows you write.",
        )
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "NULL_IN_REQUIRED_COLUMN",
        f"{table}'s {name} {kind} is required, and {counted}; nothing was written",
        f"Fill or drop the rows with no {name}, or replace the table with --mode overwrite.",
    )
