"""JSON records as Arrow rows, in pure Python: what reads a JSON file (the files plugin) and a
JSON response (httpapi) share, so a document gives the same table from either.

`JsonRows` turns records into batches of one schema. `flatten` is `dotted` (nested objects
become `a.b.c` columns, lists and empty objects JSON text), `struct` (Arrow structs) or `none`
(one `json` text column). The types come from the sample its caller gives `infer`; `types`
sets a column's instead. Numbers never pass through float: `loads` parses with `Decimal` and
Python's exact integers, and a number neither holds (thousands of digits, an exponent of
billions) stays text. Half a character is read as the replacement character, with a
JSON_BROKEN_TEXT warning. A record after the sample is held to its types: a value one of them would
change, or a key the sample had not at any depth, is SCHEMA_DRIFT (`toft.dispatch.jsonvalues`
says which pyarrow would change quietly); a text column takes another kind's text, with the
JSON_TYPE_WIDENED warning the sample would have given.

An answer from outside may be made to hurt its reader. `too_deep` finds a document nested past
MAX_DEPTH before it is parsed (parsing recurses once a level), and `Limits` caps how many
columns records may make and how long a column's name may be.

A refusal names the place (the label, the record) and the column, never a value. With
`name_keys=False` it does not name a key either (`column 3`): the keys of a server's answer
are the server's words.
"""

from __future__ import annotations

import itertools
import json
import re
from collections.abc import Callable, Iterable, Iterator, Sequence, Set
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any, Protocol

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.dispatch.files import JsonOptions, arrow_type
from toft.dispatch.jsonvalues import ANY_KIND, DIGITS, Unfit, array, fitting, kind, kinds, unfit

if TYPE_CHECKING:
    import pyarrow as pa

Warn = Callable[[Issue], None]
# (the first input, this one, the first's columns, this one's): refuses columns that differ
SameColumns = Callable[[int, int, Sequence[str], Sequence[str]], None]
INT64 = (-(2**63), 2**63 - 1)  # the whole numbers int64 holds
MAX_DEPTH = 256  # no data nests deeper; a document that does would cost time and stack per level
_DIGITS = 4000  # a whole number longer is a Decimal: int() refuses one past 4300 digits
# half of a character JSON writes as two (`\ud83d\ude00`), or either half of a whole one; then
# every escape, a whole character's pair as one, `half` for a half alone
_MAY_BE_HALF = re.compile(r"\\u[dD][89a-fA-F]")
_HEX = "[0-9a-fA-F]"
_ESCAPES = re.compile(
    rf"\\(?:u[dD][89abAB]{_HEX}{{2}}\\u[dD][c-fC-F]{_HEX}{{2}}"
    rf"|(?P<half>u[dD][89a-fA-F]{_HEX}{{2}})|.)",
    re.DOTALL,
)
_LOOK = 64 * 1024  # bytes of a document looked at at a time
_NOT_BRACKETS = bytes(b for b in range(256) if b not in b"[]{}")
_STEP = {ord("["): 1, ord("{"): 1, ord("]"): -1, ord("}"): -1}


@dataclass(frozen=True)
class Record:
    index: int  # the input it came from
    where: str  # its place there: "line 3", "record 3"
    value: Any


@dataclass(frozen=True, kw_only=True)
class Limits:
    """How wide records may be: the columns they make together, and a column's name (a path
    of nested keys counts whole)."""

    columns: int
    name: int = 1_000


class FromInput(Protocol):
    """A record or a row a reader made, and the input it came from."""

    @property
    def index(self) -> int: ...


def chunks[Item: FromInput](items: Iterable[Item], size: int) -> Iterator[list[Item]]:
    """`items` in lists of `size` at most, each from one input: a batch names one file."""
    chunk: list[Item] = []
    for item in items:
        if chunk and (len(chunk) >= size or item.index != chunk[0].index):
            yield chunk
            chunk = []
        chunk.append(item)
    if chunk:
        yield chunk


def near_name(name: str, names: Iterable[str]) -> str:
    """The hint's "Did you mean `amount`? " (`did_you_mean`, with the space before the hint's
    next sentence), else "". Only a close name is ever given: a file with no header row read
    with one takes its first row for the column names, so they could be values (card
    numbers)."""
    near = did_you_mean(name, names)
    return f"{near} " if near else ""


def too_deep(data: bytes) -> int | None:
    """The line where `data`'s JSON first nests deeper than MAX_DEPTH, or None: brackets
    counted outside text, without recursing (UTF-8 never puts a bracket's byte inside another
    character). Whatever `data` holds, each byte is gone through a fixed number of times, and
    memory is a copy of it: with its escapes gone, every quote left opens or closes a text, so
    a piece of any length tells which of its parts are text."""
    plain = data.replace(b"\\\\", b"").replace(b'\\"', b"")
    depth, in_text = 0, False
    for start in range(0, len(plain), _LOOK):
        parts = plain[start : start + _LOOK].split(b'"')
        brackets = b"".join(parts[in_text::2]).translate(None, _NOT_BRACKETS)
        deepest = max(itertools.accumulate(map(_STEP.__getitem__, brackets)), default=0)
        if depth + deepest > MAX_DEPTH:
            return _line_too_deep(plain, start, depth, in_text)
        depth += sum(step * brackets.count(byte) for byte, step in _STEP.items())
        in_text ^= len(parts) % 2 == 0
    return None


def _line_too_deep(plain: bytes, start: int, depth: int, in_text: bool) -> int:
    """The line in which the look from `start` first nests too deep."""
    for at in range(start, start + _LOOK):
        byte = plain[at]
        if byte == ord('"'):
            in_text = not in_text
        elif not in_text:
            depth += _STEP.get(byte, 0)
        if depth > MAX_DEPTH:
            return plain.count(b"\n", 0, at) + 1
    raise AssertionError("unreachable: this look nests deeper than MAX_DEPTH")


def deep(label: str, line: int) -> HandlerError:
    return bad(
        "JSON_TOO_DEEP",
        f"{label}: line {line} nests more than {MAX_DEPTH} deep, which toft does not read",
        "Data never nests that deep: check that it is the file you meant, or flatten it "
        "before reading.",
    )


class JsonRows:
    """How records become rows and rows a schema, for one read. `labels` name its inputs (a
    file each; one for a whole answer) in refusals. The columns are the keys of the first
    input with records: a later one with a key it lacks, or without one of its keys in any
    record, is what `same_columns` refuses; an input of no records has nothing to compare.
    The types come from every input's records in the sample."""

    def __init__(
        self,
        options: JsonOptions,
        warn: Warn,
        labels: Sequence[str],
        *,
        same_columns: SameColumns | None = None,
        limits: Limits | None = None,
        name_keys: bool = True,
    ) -> None:
        self.options, self.warn, self.labels = options, warn, labels
        self.flatten = options.flatten
        self._same_columns, self._limits, self._name_keys = same_columns, limits, name_keys
        self._broken_text = False  # half a character was told of
        self._twice: set[str] = set()  # duplicate keys warned about, once each
        self.first = 0  # the input the columns come from: the first with records
        self.names: list[str] = []
        self._place: dict[str, int] = {}  # each column's place, from 1
        self._keys: dict[int, dict[str, None]] = {}  # each input's keys, in order seen
        self._seen: dict[str, str] = {}  # every column's name, one text for all the records
        self._fields: dict[str, Any] = {}  # struct records' fields, nested as they nest
        self._field_count = 0
        self._text: dict[str, Set[str]] = {}  # the kinds each text column takes unsaid
        self._sampled = 0  # the records the types came from

    def loads(self, text: str, where: str) -> Any:
        """The JSON value `text` is; `where` names its place in a warning. Text cut in the
        middle of a character holds the replacement character there: no Arrow text can hold
        half of one, and one cut name is no reason to lose the rest."""
        if _MAY_BE_HALF.search(text):
            text = self._whole_characters(text, where)
        # NaN and Infinity (not JSON, yet written by some tools) stay text, never a float
        hooks: dict[str, Any] = {"parse_constant": str, "object_pairs_hook": self._pairs}
        try:
            return json.loads(text, parse_float=Decimal, **hooks)
        except json.JSONDecodeError:
            raise
        except (ValueError, InvalidOperation):  # a number int or Decimal can't hold
            return json.loads(text, parse_float=_decimal, parse_int=_whole, **hooks)

    def _whole_characters(self, text: str, where: str) -> str:
        halves = 0

        def escape(found: re.Match[str]) -> str:
            nonlocal halves
            if found["half"] is None:
                return found[0]
            halves += 1
            return r"\ufffd"

        text = _ESCAPES.sub(escape, text)
        if halves and not self._broken_text:
            self._broken_text = True
            self.warn(
                Issue(
                    "JSON_BROKEN_TEXT",
                    f"{where}: a text holds half of a character, read as the replacement "
                    "character (U+FFFD)",
                    "It was cut in the middle of a character (an emoji, often) where the JSON "
                    "was made: fix it there if that text matters. Said once for a read.",
                )
            )
        return text

    def records(self, document: Any, label: str) -> list[Any]:
        """The records of a whole document: its top-level list, or the list at `records`."""
        path = self.options.records.split(".") if self.options.records else []
        for depth, key in enumerate(path):
            if not isinstance(document, dict) or key not in document:
                raise self._no_path(label, path, depth, document)
            document = document[key]
        if not isinstance(document, list):
            raise self._not_records(label, document, bool(path))
        return document

    def _pairs(self, pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, value in pairs:
            if key in out and key not in self._twice:
                self._twice.add(key)
                if self._name_keys or len(self._twice) == 1:  # without its name, said once
                    named = f"key `{key}`" if self._name_keys else "a key"
                    self.warn(
                        Issue(
                            "JSON_DUPLICATE_KEY",
                            f"{named} appears twice in one object; the last value is kept",
                            "If the first value was the one meant, it is lost: it has to be put "
                            "right where the JSON is made.",
                        )
                    )
            out[key] = value
        return out

    def row(self, record: Record) -> dict[str, Any]:
        value, label = record.value, self.labels[record.index]
        if self.flatten == "none":
            return {"json": json.dumps(value, ensure_ascii=False, default=str)}
        if not isinstance(value, dict):
            raise bad(
                "NOT_RECORDS",
                f"{label}: {record.where} is not a JSON object",
                "Each record must be an object ({...}); read anything else with "
                "json={'flatten': 'none'}, one `json` text column.",
            )
        if self.flatten == "struct":
            if self._limits is not None:
                self._measure(value, record, self._limits)
            return value
        out: dict[str, Any] = {}

        def walk(prefix: str, inner: Any) -> None:
            if isinstance(inner, dict) and inner:
                for key, nested in inner.items():
                    path = f"{prefix}.{key}" if prefix else key
                    if self._limits is not None and len(path) > self._limits.name:
                        raise self._too_wide(record)
                    walk(path, nested)
            elif prefix in out:  # {"a.b": 1, "a": {"b": 2}}: one column, two values
                named = f"`{prefix}`" if self._name_keys else "a name"
                raise bad(
                    "JSON_KEY_COLLISION",
                    f"{label}, {record.where}: {named} is both a key and a path of nested keys",
                    "Read the nested objects as structs: json={'flatten': 'struct'}.",
                )
            else:  # each name kept once: a thousand records share their columns' names
                out[self._seen.setdefault(prefix, prefix)] = inner
                if self._limits is not None and len(self._seen) > self._limits.columns:
                    raise self._too_wide(record)

        walk("", value)
        return out

    def _measure(self, value: dict[str, Any], record: Record, limits: Limits) -> None:
        """JSON_TOO_WIDE once struct records make more fields together, at any depth and in
        their lists' objects too (Arrow infers a struct for each), than a schema may have."""
        waiting: list[tuple[Any, dict[str, Any]]] = [(value, self._fields)]
        while waiting:
            inner, seen = waiting.pop()
            if isinstance(inner, list):
                waiting.extend((v, seen) for v in inner if isinstance(v, dict | list))
                continue
            for key, nested in inner.items():
                if key not in seen:
                    seen[key] = {}
                    self._field_count += 1
                    if self._field_count > limits.columns or len(key) > limits.name:
                        raise self._too_wide(record)
                if isinstance(nested, dict | list):
                    waiting.append((nested, seen[key]))

    def infer(self, sample: Sequence[Record]) -> pa.Schema:
        import pyarrow as pa

        if not sample:  # no records: no columns
            return pa.schema([])
        self.first = sample[0].index
        self._sampled = len(sample)
        label = self.labels[self.first]
        rows = [self.row(r) for r in sample]
        pairs = list(zip(sample, rows, strict=True))
        names = list(dict.fromkeys(k for r, row in pairs if r.index == self.first for k in row))
        self._place = {name: n for n, name in enumerate(names, 1)}
        for record, row in pairs:
            self._same_keys(record.index, row, names)
        if self.flatten == "none":
            schema = pa.schema([("json", pa.string())])
        elif self.flatten == "struct":
            try:  # every record's keys (a table from a list takes the first record's only)
                inferred = pa.array(rows).type
                schema = pa.schema([inferred.field(n) for n in names])
            except (pa.ArrowInvalid, pa.ArrowTypeError, OverflowError):
                raise bad(
                    "JSON_TYPE_CONFLICT",
                    f"{label}: the values of a field do not share one type",
                    "Read it with json={'flatten': 'dotted'} (a column of mixed values becomes "
                    "text), or set the types with json={'types': {...}}.",
                ) from None
        else:
            types = [self._column_type(n, [r.get(n) for r in rows]) for n in names]
            schema = pa.schema(list(zip(names, types, strict=True)))
        self.names = schema.names
        typed = self._typed(schema, label)
        for field in typed:
            if pa.types.is_string(field.type) and field.name not in self.options.types:
                found = kinds([r.get(field.name) for r in rows])
                # mixed: said already; with no value: text, or a nested value's, is no surprise
                self._text[field.name] = ANY_KIND if len(found) > 1 else found or {"str", "nested"}
        return typed

    def _same_keys(self, index: int, row: dict[str, Any], names: Sequence[str]) -> None:
        """A later input's record may not have a key the first one lacks."""
        if index == self.first or self._same_columns is None:
            return
        extra = [k for k in row if k not in names]
        if extra:
            self._same_columns(self.first, index, names, [*names, *extra])

    def ended(self, index: int) -> None:
        """After an input's last record: a later one of a pattern has every key the first
        has, in some record."""
        if index != self.first and self._same_columns is not None:
            got = list(self._keys.get(index, {}))
            self._same_columns(self.first, index, self.names, got)

    def _typed(self, schema: pa.Schema, label: str) -> pa.Schema:
        """`schema` with the columns `types` names set to their types."""
        import pyarrow as pa

        names = set(schema.names)
        for name in self.options.types:
            if name not in names:
                raise bad(
                    "COLUMN_NOT_FOUND",
                    f"{label} has no column `{name}`, which json types names",
                    (near_name(name, schema.names) if self._name_keys else "")
                    + f"The first {self.options.sample_rows:_} records have {len(names)} "
                    "keys (a key first seen later needs a larger sample_rows).",
                )
        types = {n: arrow_type(t) for n, t in self.options.types.items()}
        return pa.schema([pa.field(f.name, types.get(f.name, f.type)) for f in schema])

    def _column_type(self, name: str, values: list[Any]) -> pa.DataType:
        import pyarrow as pa

        found = kinds(values)
        if not found:
            return pa.string()
        if found == {"bool"}:
            return pa.bool_()
        if found <= {"int", "decimal"}:
            ints = [v for v in values if kind(v) == "int"]
            if found == {"int"} and all(INT64[0] <= v <= INT64[1] for v in ints):
                return pa.int64()
            # 38 digits, as CSV's: only the scale comes from the values, so one recurring
            # load's days give one type (a precision from the day's values would not append)
            decimals = [Decimal(v) for v in values if v is not None]
            scale = max(0, max(-d.as_tuple().exponent for d in decimals))
            digits = max(len(d.as_tuple().digits) + d.as_tuple().exponent for d in decimals)
            if max(digits, 1) + scale > DIGITS:
                self._widened(name, f"more than {DIGITS} digits; read as text")
                return pa.string()
            if found != {"decimal"}:
                self._widened(
                    name,
                    "whole numbers and decimals (or whole numbers past int64); read as "
                    f"decimal128({DIGITS}, {scale})",
                )
            return pa.decimal128(DIGITS, scale)
        if found not in ({"str"}, {"nested"}):  # lists and objects are read as JSON text
            self._widened(name, f"mixed {', '.join(sorted(found))}; read as text")
        return pa.string()

    def _widened(self, name: str, what: str) -> None:
        example = repr(name) if self._name_keys else "NAME"
        self.warn(
            Issue(
                "JSON_TYPE_WIDENED",
                f"{self._column(name)}: {what}",
                f"Set its type with json={{'types': {{{example}: '...'}}}} if another fits.",
            )
        )

    def batch(self, records: Sequence[Record], schema: pa.Schema) -> pa.RecordBatch:
        """The records of one input as a batch of `schema`."""
        import pyarrow as pa

        index = records[0].index
        label = self.labels[index]
        rows = [self.row(r) for r in records]
        names = set(schema.names)
        keys = self._keys.setdefault(index, {})
        for record, row in zip(records, rows, strict=True):
            self._same_keys(index, row, schema.names)
            keys.update(dict.fromkeys(row))
            extra = sorted(set(row) - names)
            if extra:
                raise self._new_key(label, record, extra)
        arrays = []
        for field in schema:
            values = [row.get(field.name) for row in rows]
            try:  # only a type set by the caller is cast from text
                arrays.append(array(values, field.type, text=field.name in self.options.types))
            except Unfit:
                raise self._drift(label, records, values, field) from None
            self._still_text(field.name, values)
        return pa.RecordBatch.from_arrays(arrays, schema=schema)

    def _still_text(self, name: str, values: Sequence[Any]) -> None:
        """Say once that a text column took another kind of value than the sample had. One of
        another type, or text by the caller's own `types`, takes what it holds."""
        if new := kinds(values) - self._text.get(name, ANY_KIND):
            self._widened(name, f"{', '.join(sorted(new))} after the sample; read as text")
            self._text[name] = ANY_KIND

    # -- words ---------------------------------------------------------------------------

    def _column(self, name: str) -> str:
        """A column in a message: its name, or its place where keys are not named."""
        return f"`{name}`" if self._name_keys else f"column {self._place.get(name, 0)}"

    def _strange(self, extra: Sequence[str]) -> str:
        """The keys the sample had not, and their verb."""
        verb = "is" if len(extra) == 1 else "are"
        if self._name_keys:
            return ", ".join(f"`{k}`" for k in extra[:10]) + f" {verb}"
        return f"a key {verb}" if len(extra) == 1 else f"{len(extra)} keys {verb}"

    def _drift(
        self, label: str, records: Sequence[Record], values: Sequence[Any], field: pa.Field
    ) -> HandlerError:
        """The first of `values` that does not fit the column, and how to read it."""
        text = field.name in self.options.types
        pairs = zip(records, values, strict=True)
        record, value, why = next(
            (record, value, why)
            for record, value in pairs
            if (why := unfit(value, field.type, text=text)) is not None
        )
        if why.key is not None:
            return self._new_key(label, record, [f"{field.name}.{why.key}"])
        source = "json types names" if text else "taken from the sample"
        named = repr(field.name) if self._name_keys else "NAME"
        return bad(
            "SCHEMA_DRIFT",
            f"{label}, {record.where}: {self._column(field.name)} does not fit the type {source}"
            f" ({_short(field.type)})",
            f"Set its type: json={{'types': {{{named}: '{fitting(value, field.type)}'}}}} "
            "('string' reads anything)"
            + (
                "."
                if text
                else f", or raise json={{'sample_rows': ...}}: the types came from the first "
                f"{self._sampled:_} records."
            ),
        )

    def _new_key(self, label: str, record: Record, keys: Sequence[str]) -> HandlerError:
        return bad(
            "SCHEMA_DRIFT",
            f"{label}, {record.where}: {self._strange(keys)} not in the records the types were "
            "taken from",
            f"Raise json={{'sample_rows': ...}} so the sample holds every key: the types came "
            f"from the first {self._sampled:_} records.",
        )

    def _too_wide(self, record: Record) -> HandlerError:
        limits = self._limits
        assert limits is not None
        return bad(
            "JSON_TOO_WIDE",
            f"{self.labels[record.index]}, {record.where}: the records make more than "
            f"{limits.columns:_} columns, or a column's name is over {limits.name:_} characters",
            "Read each record as text in one column: json={'flatten': 'none'}.",
        )

    def _no_path(self, label: str, path: list[str], depth: int, document: Any) -> HandlerError:
        where = ".".join(path[:depth]) or "the top"
        keys = list(document) if isinstance(document, dict) else []
        if not keys:
            hint = f"There is no object at {where} to look in."
        elif self._name_keys:
            listed = ", ".join(f"`{k}`" for k in keys[:20])
            hint = f"{near_name(path[depth], keys)}Keys at {where}: {listed}."
        else:
            hint = f"The object at {where} has {len(keys)} other keys: fix json={{'records': ...}}."
        return bad(
            "RECORD_PATH_NOT_FOUND",
            f"{label}: no `{path[depth]}` at {where} (records={'.'.join(path)!r})",
            hint,
        )

    def _not_records(self, label: str, document: Any, named: bool) -> HandlerError:
        lists = _lists(document)
        if not lists:
            hint = "It must be a list of objects, or an object with one inside (records=)."
        elif self._name_keys:
            hint = f"Name the list of records: json={{'records': {lists[0]!r}}}" + (
                f" (lists: {', '.join(lists[:5])})." if len(lists) > 1 else "."
            )
        else:
            inside = "a list" if len(lists) == 1 else f"{len(lists)} lists"
            hint = f"It holds {inside}: name the one of the records, json={{'records': 'data'}}."
        where = "records names" if named else "it holds"
        return bad("NOT_RECORDS", f"{label}: {where} no list of records", hint)


def _decimal(text: str) -> Decimal | str:
    try:
        return Decimal(text)
    except InvalidOperation:  # an exponent past what Decimal holds
        return text


def _whole(text: str) -> int | Decimal:
    return int(text) if len(text) <= _DIGITS else Decimal(text)


def _short(type_: pa.DataType) -> str:
    """A type in a message: a nested one by its kind alone, for its fields are keys."""
    import pyarrow as pa

    if pa.types.is_struct(type_):
        return "an object"
    return "a list" if pa.types.is_list(type_) else str(type_)


def _lists(document: Any, prefix: str = "", depth: int = 0) -> list[str]:
    """The dotted paths of the lists inside `document`, three objects deep at most."""
    found: list[str] = []
    if isinstance(document, dict) and depth < 3:
        for key, value in document.items():
            path = f"{prefix}.{key}" if prefix else key
            if isinstance(value, list):
                found.append(path)
            else:
                found.extend(_lists(value, path, depth + 1))
    return found


def bad(code: str, message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, code, message, hint)
