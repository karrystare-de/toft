"""JSON and JSON Lines files into Arrow, in pure Python: numbers never pass through float
(ported from main's old reader). The shaping of records into rows is `toft.dispatch.jsonrows`,
which reads a JSON response the same way; the files, their lines and a pattern's rule are here.

Values are parsed with `parse_float=Decimal` and Python's exact integers. The records are the
document's top-level list, or the list at `records` (`data.items`); in JSON Lines each line is
one, read a line at a time.

`flatten`: `dotted` (nested objects become `a.b.c` columns, lists and empty objects JSON
text; a key `a.b` beside a nested `a: {b}` is JSON_KEY_COLLISION), `struct` (Arrow structs,
their types inferred by Arrow) or `none` (one `json` text column).

The columns are the keys of the first file with records; every other file of a pattern has
the same keys (SCHEMA_MISMATCH otherwise). The types come from the first `sample_rows`
records (of every file read, in order); `types` sets a column's instead. Widening warns
JSON_TYPE_WIDENED naming the column: whole numbers and decimals mixed become decimal, a whole
number past int64 decimal, other mixes text. Decimals are decimal128(38, the widest scale),
as CSV's. A key first seen after the sample fails with SCHEMA_DRIFT rather than being dropped,
and so does a value the sample's type cannot hold exactly: text in a column the sample made
numeric is never cast ("0012" is not 12; text is cast only into a column `types` sets), and
10.75 is not 10. A key twice in one object warns JSON_DUPLICATE_KEY (the last value is kept).
A document or line nested deeper than MAX_DEPTH is JSON_TOO_DEEP, found before it is parsed
(parsing recurses once a level). Messages name the file, the line or record and the column,
never a value.
"""

from __future__ import annotations

import codecs
import itertools
import json
from collections.abc import Callable, Iterator, Sequence

from toft.dispatch import JsonOptions
from toft.dispatch.jsonrows import JsonRows, Record, bad, deep, too_deep
from toft_files.configs import FilesConfig
from toft_files.reading import Tagged, Warn, chunks, opened, same_columns
from toft_files.sources import Input

CODE = "JSON_UNREADABLE"  # a JSON or JSON Lines file that can't be read as JSON, or opened


def read(inputs: Sequence[Input], options: JsonOptions, config: FilesConfig, warn: Warn) -> Tagged:
    """The records of JSON documents."""
    return _read(inputs, options, config.fetch_size, warn, _document)


def read_lines(
    inputs: Sequence[Input], options: JsonOptions, config: FilesConfig, warn: Warn
) -> Tagged:
    """The records of JSON Lines files, one per line."""
    return _read(inputs, options, config.fetch_size, warn, _lines)


Records = Callable[[int, Input, JsonRows], Iterator[Record]]


def _read(
    inputs: Sequence[Input], options: JsonOptions, size: int, warn: Warn, records: Records
) -> Tagged:
    import pyarrow as pa

    def same(first: int, index: int, want: Sequence[str], got: Sequence[str]) -> None:
        same_columns(inputs[first], inputs[index], want, got)

    plan = JsonRows(options, warn, [i.label for i in inputs], same_columns=same)
    found = itertools.chain.from_iterable(records(i, item, plan) for i, item in enumerate(inputs))
    sample = list(itertools.islice(found, options.sample_rows))
    schema = plan.infer(sample)
    last: int | None = None  # the input read last
    for chunk in chunks(itertools.chain(sample, found), size):
        index = chunk[0].index
        if last is not None and index != last:
            plan.ended(last)
        last = index
        yield index, plan.batch(chunk, schema)
    if last is None:
        yield 0, pa.RecordBatch.from_pylist([], schema=schema)
    else:
        plan.ended(last)


def _lines(index: int, item: Input, plan: JsonRows) -> Iterator[Record]:
    with opened(item, CODE, whole=True) as file:
        for number, raw in enumerate(file, 1):
            line = raw.removeprefix(codecs.BOM_UTF8) if number == 1 else raw
            if too_deep(line) is not None:
                raise deep(item.label, number)
            try:
                text = line.decode("utf-8")
                if not text.strip():
                    continue
                value = plan.loads(text, f"{item.label}, line {number}")
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise bad(
                    "JSON_BAD_LINE",
                    f"{item.label}: line {number} is not one JSON value in UTF-8",
                    "Check the line: JSON Lines holds one complete JSON object per line.",
                ) from None
            yield Record(index, f"line {number}", value)


def _document(index: int, item: Input, plan: JsonRows) -> Iterator[Record]:
    with opened(item, CODE, whole=True) as file:
        data = file.read()
    if (line := too_deep(data)) is not None:
        raise deep(item.label, line)
    try:
        document = plan.loads(data.decode("utf-8-sig"), item.label)
    except UnicodeDecodeError:
        raise bad(
            CODE,
            f"{item.label} is not UTF-8 text",
            "JSON files are UTF-8: save it as UTF-8 and read it again.",
        ) from None
    except json.JSONDecodeError as exc:
        raise bad(
            CODE,
            f"{item.label} is not JSON: line {exc.lineno}, column {exc.colno} breaks it",
            "Check the file is complete; a JSON Lines file is read with format='jsonl'.",
        ) from None
    for number, value in enumerate(plan.records(document, item.label), 1):
        yield Record(index, f"record {number}", value)
