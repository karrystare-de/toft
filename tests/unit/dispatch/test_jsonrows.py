"""`toft.dispatch.jsonrows`: JSON records as Arrow rows. What a file gives is tested through
the files plugin (plugins/files/tests/test_json.py); here are the numbers no reader can hold,
the limits for an answer from outside, and the messages that name no key."""

from __future__ import annotations

import json
from typing import Any

import pyarrow as pa
import pytest

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.dispatch import JsonOptions
from toft.dispatch.jsonrows import JsonRows, Limits, Record, too_deep


def table(
    document: str, warnings: list[Issue] | None = None, *, sample: int | None = None, **more: Any
) -> pa.Table:
    """`document`'s records as a table, as httpapi reads an answer: one input, its types from
    the first `sample` records."""
    options = JsonOptions(**more.pop("options", {}))
    found = [] if warnings is None else warnings
    rows = JsonRows(options, found.append, ["the answer"], **more)
    values = rows.records(rows.loads(document), "the answer")
    records = [Record(0, f"record {n}", v) for n, v in enumerate(values, 1)]
    schema = rows.infer(records[:sample])
    return pa.Table.from_batches([rows.batch(records, schema)] if records else [], schema=schema)


def refused(document: str, **more: Any) -> HandlerError:
    with pytest.raises(HandlerError) as caught:
        table(document, **more)
    return caught.value


# -- numbers -----------------------------------------------------------------------------------


@pytest.mark.parametrize("number", ["9" * 5000, "1e99999999999999999999", "-" + "7" * 4301])
def test_a_number_no_type_holds_is_read_as_text(number):
    column = table(f'[{{"n": {number}, "ok": 1}}]')
    assert column.column("n").type == pa.string() and column.column("ok").to_pylist() == [1]
    assert column.column("n").to_pylist() == [number]


def test_an_ordinary_number_is_exact_beside_one_no_type_holds():
    got = table(f'[{{"big": {"9" * 5000}, "amount": 0.1, "id": 7}}]').to_pylist()[0]
    assert str(got["amount"]) == "0.1" and got["id"] == 7


# -- the limits --------------------------------------------------------------------------------

LIMITS = Limits(columns=10, name=20)


def wide(keys: int, *, records: int = 1) -> str:
    """`records` records whose keys all differ, `keys` in all."""
    each = keys // records
    return json.dumps([{f"k{r}_{i}": 1 for i in range(each)} for r in range(records)])


@pytest.mark.parametrize("flatten", ["dotted", "struct"])
def test_as_many_columns_as_the_limit_are_read_and_one_more_is_too_wide(flatten):
    options = {"flatten": flatten}
    assert table(wide(10, records=5), options=options, limits=LIMITS).num_columns == 10
    error = refused(wide(12, records=6), options=options, limits=LIMITS)
    assert error.code == "JSON_TOO_WIDE" and "record 6" in error.message
    assert "'flatten': 'none'" in error.hint


@pytest.mark.parametrize(
    "document",
    [
        json.dumps([{"a": {"b": {f"k{i}": 1 for i in range(11)}}}]),
        json.dumps([{"a": [{f"k{i}": 1} for i in range(11)]}]),
        json.dumps([{"a": [[{f"k{i}": 1} for i in range(11)]]}]),
    ],
)
def test_nested_fields_count_in_a_struct(document):
    error = refused(document, options={"flatten": "struct"}, limits=LIMITS)
    assert error.code == "JSON_TOO_WIDE"


def test_a_long_list_of_like_objects_is_not_wide():
    document = json.dumps([{"lines": [{"sku": i, "n": 1} for i in range(500)]}])
    got = table(document, options={"flatten": "struct"}, limits=LIMITS)
    assert got.num_columns == 1 and len(got.to_pylist()[0]["lines"]) == 500


@pytest.mark.parametrize(
    ("document", "flatten"),
    [
        (json.dumps([{"n" * 21: 1}]), "dotted"),
        (json.dumps([{"n" * 12: {"m" * 12: 1}}]), "dotted"),  # the path is the name
        (json.dumps([{"n" * 21: 1}]), "struct"),
    ],
)
def test_a_column_s_name_has_a_limit(document, flatten):
    assert refused(document, options={"flatten": flatten}, limits=LIMITS).code == "JSON_TOO_WIDE"


def test_one_text_column_reads_what_is_too_wide():
    assert table(wide(50), options={"flatten": "none"}, limits=LIMITS).column_names == ["json"]


def test_a_document_nested_too_deep_is_found_without_parsing_it():
    assert too_deep(b"[" * 200_000) == 1
    assert too_deep(b'[\n{"a": "' + b"[" * 5000 + b'"}]') is None  # text is no nesting


# -- messages that name no key -----------------------------------------------------------------

KEY = "acct-4417-1234"


@pytest.mark.parametrize(
    ("document", "more", "code"),
    [
        (f'[{{"{KEY}": {{"a": 1}}, "{KEY}.a": 2}}]', {}, "JSON_KEY_COLLISION"),
        (f'{{"{KEY}": [{{"a": 1}}]}}', {}, "NOT_RECORDS"),
        (f'{{"{KEY}": [], "b": []}}', {}, "NOT_RECORDS"),
        (f'{{"{KEY}": [{{"a": 1}}]}}', {"options": {"records": "acct"}}, "RECORD_PATH_NOT_FOUND"),
        (f'[{{"{KEY}": 1}}]', {"options": {"types": {"acct-4417": "string"}}}, "COLUMN_NOT_FOUND"),
        (f'[{{"a": 1}}, {{"a": 2, "{KEY}": 1}}]', {"sample": 1}, "SCHEMA_DRIFT"),
        (f'[{{"a": 1, "{KEY}": 1}}, {{"{KEY}": "secret"}}]', {"sample": 1}, "SCHEMA_DRIFT"),
        ('["secret"]', {}, "NOT_RECORDS"),
    ],
)
def test_a_refusal_names_no_key_of_the_answer(document, more, code):
    error = refused(document, name_keys=False, **more)
    said = f"{error.message} {error.hint}"
    assert error.code == code and error.hint
    assert KEY not in said and "secret" not in said


def test_a_column_that_does_not_fit_is_named_by_its_place():
    error = refused('[{"a": 1, "b": 1}, {"a": 2, "b": "x"}]', name_keys=False, sample=1)
    assert "record 2: column 2 does not fit" in error.message


def test_a_warning_names_no_key_of_the_answer():
    warnings: list[Issue] = []
    table(f'[{{"a": 1, "{KEY}": 1, "{KEY}": 2.5}}, {{"{KEY}": 1}}]', warnings, name_keys=False)
    assert [w.code for w in warnings] == ["JSON_DUPLICATE_KEY", "JSON_TYPE_WIDENED"]
    assert warnings[1].message.startswith("column 2: ")
    assert KEY not in str(warnings)
