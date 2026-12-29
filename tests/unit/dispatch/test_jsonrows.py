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
from toft.dispatch.readers import MAX_DEPTH


def table(
    document: str, warnings: list[Issue] | None = None, *, sample: int | None = None, **more: Any
) -> pa.Table:
    """`document`'s records as a table, as httpapi reads an answer: one input, its types from
    the first `sample` records."""
    options = JsonOptions(**more.pop("options", {}))
    found = [] if warnings is None else warnings
    rows = JsonRows(options, found.append, ["the answer"], **more)
    values = rows.records(rows.loads(document, "the answer"), "the answer")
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


# as a document writes a number, and as toft does in a text: the same digits
FRACTIONS = {
    "1.5": "1.5",
    "0.10": "0.10",
    "-0.0": "-0.0",
    "9.90": "9.90",
    "0.0000000": "0.0000000",
    "-0.00000001": "-0.00000001",
    "1234567890123456789012345.12": "1234567890123456789012345.12",
    "0.1234567890123456789012345678901234567890": "0.1234567890123456789012345678901234567890",
    "1e400": "1E+400",
    "1.5e3": "1.5E+3",
    "2.50E-3": "0.00250",
    "1e-400": "1E-400",
    "1E-999999999": "1E-999999999",
    "7" * 4301: "7" * 4301,
}


@pytest.mark.parametrize("number", FRACTIONS, ids=lambda number: number[:16])
@pytest.mark.parametrize("flatten", ["dotted", "none"])
def test_a_fraction_in_a_list_or_an_object_stays_a_number_with_its_digits(number, flatten):
    inner = f'[{number}, 2, "{number}", {{"net": {number}, "of": [{number}]}}]'
    kept = table(f'[{{"n": {inner}}}]', options={"flatten": flatten}).column(0).to_pylist()
    said = FRACTIONS[number]
    whole = f'[{said}, 2, "{number}", {{"net": {said}, "of": [{said}]}}]'
    assert kept == [whole if flatten == "dotted" else f'{{"n": {whole}}}']


@pytest.mark.parametrize("escaped", [True, False])
def test_no_text_beside_a_fraction_is_changed(escaped):
    """toft marks a number by half a character while it writes the text, which no text may hold."""
    texts = ["\ud800", "\ud8001.5\ud800", '\ud800"', "0.10", "", "é", "\x00", '"1.5"']
    raw = json.dumps([texts, "x"], ensure_ascii=escaped)[:-6]
    warnings: list[Issue] = []
    kept = table(f'[{{"n": {raw}, 0.10]}}]', warnings).column("n").to_pylist()
    read = [text.replace("\ud800", "\ufffd") for text in texts]
    assert json.loads(kept[0], parse_float=str) == [read, "0.10"]
    assert [one.code for one in warnings] == ["JSON_BROKEN_TEXT"]


@pytest.mark.parametrize("number", ["0.0000000", "-0.00000001", "0.10", "1E+400"])
def test_a_number_read_as_text_has_the_document_s_digits(number):
    got = table(f'[{{"n": "a"}}, {{"n": {number}}}]').column("n").to_pylist()
    assert got == ["a", number]


# -- values after the sample: read unchanged, or refused ------------------------------------------


def later(first: str, value: str, **more: Any) -> pa.Table:
    """A column whose type the sample took from `first`, then a record with `value`."""
    return table(f'[{{"id": 1, "v": {first}}}, {{"id": 2, "v": {value}}}]', sample=1, **more)


@pytest.mark.parametrize(
    ("first", "value"),
    [
        ("10", "10.75"),  # pyarrow alone makes these 10, 0 and -1
        ("10", "0.99"),
        ("10", "-1.5"),
        ("10", "12345678901234567.89"),
        ("10", "1e30"),
        ("10", "1e999999999"),  # never made an int of a billion digits
        ("10", "9223372036854775808"),
        ("10", "true"),
        ("10", '"0012"'),
        ("1.5", "1.25"),
        ("1.5", "true"),
        ("true", "1"),
        ("true", "0.5"),
        ("true", '"yes"'),
    ],
)
def test_a_value_its_column_s_type_would_change_is_refused(first, value):
    for flatten in ("dotted", "struct"):
        with pytest.raises(HandlerError) as caught:
            later(first, value, options={"flatten": flatten})
        error = caught.value
        assert error.code == "SCHEMA_DRIFT" and "record 2: `v` does not fit" in error.message
        assert "json={'types': {'v': " in error.hint


@pytest.mark.parametrize(
    ("first", "value", "type_"),
    [("10", "10.75", "decimal128(38, 2)"), ("1.5", "1.12345", "decimal128(38, 5)")]
    + [("10", '"x"', "string"), ("true", "2", "string"), ("10", "1e30", "decimal128(38, 2)")],
)
def test_the_type_a_drift_names_reads_the_value(first, value, type_):
    with pytest.raises(HandlerError) as caught:
        later(first, value)
    assert f"json={{'types': {{'v': '{type_}'}}}}" in caught.value.hint
    got = later(first, value, options={"types": {"v": type_}})
    assert got.num_rows == 2 and str(got.schema.field("v").type) == type_


@pytest.mark.parametrize(
    ("first", "value", "got"),
    [("10", "11.0", 11), ("10", "1e3", 1000), ("1.5", "2", 2), ("10", "null", None)],
)
def test_a_value_the_type_holds_unchanged_is_read(first, value, got):
    assert later(first, value).column("v").to_pylist()[1] == got


@pytest.mark.parametrize(
    ("first", "value"),
    [
        ('{"b": 1}', '{"b": 2, "c": "lost"}'),  # a key pyarrow leaves out
        ('{"b": {"c": 1}}', '{"b": {"c": 1, "d": 2}}'),
        ('[{"b": 1}]', '[{"b": 1}, {"c": 2}]'),
        ('{"b": 1}', '{"b": 1.5}'),
        ("[1]", "[1, 2.5]"),
        ('["ab"]', '"ab"'),  # a list of letters
        ('{"b": 1}', "[]"),  # an object of nulls
        ('{"b": 1}', "7"),
        ('{"b": "x"}', '{"b": 5}'),
    ],
)
def test_what_a_struct_s_type_would_lose_is_refused(first, value):
    with pytest.raises(HandlerError) as caught:
        later(first, value, options={"flatten": "struct"})
    error = caught.value
    assert error.code == "SCHEMA_DRIFT" and "record 2: `v" in error.message and error.hint
    assert "lost" not in f"{error.message} {error.hint}"


def test_a_nested_key_the_sample_had_not_is_named():
    error = refused(
        '[{"a": {"b": {"x": 1}}}, {"a": {"b": {"x": 1, "late": 2}}}]',
        sample=1,
        options={"flatten": "struct"},
    )
    assert "record 2: `a.b.late` is not in the records" in error.message
    assert "sample_rows" in error.hint
    unnamed = refused(
        '[{"a": {"b": 1}}, {"a": {"b": 1, "late": 2}}]',
        sample=1,
        options={"flatten": "struct"},
        name_keys=False,
    )
    assert unnamed.code == "SCHEMA_DRIFT" and "late" not in f"{unnamed.message} {unnamed.hint}"


@pytest.mark.parametrize("value", ["5", "true", "[1]", "2.50"])
def test_another_kind_in_a_text_column_is_text_with_a_warning(value):
    """A text column holds it unchanged, as text; the sample would have said it is mixed."""
    warnings: list[Issue] = []
    got = later('"x"', value, warnings=warnings)
    assert got.column("v").to_pylist() == ["x", value]
    assert [w.code for w in warnings] == ["JSON_TYPE_WIDENED"] and "`v`" in warnings[0].message
    warnings.clear()  # set as text, it is what was asked for
    assert later('"x"', value, warnings=warnings, options={"types": {"v": "string"}}).num_rows == 2
    assert warnings == []


def test_a_text_column_warns_once_and_not_for_what_the_sample_said():
    warnings: list[Issue] = []
    table('[{"v": "x"}, {"v": 1}, {"v": 2}, {"v": 3}]', warnings, sample=1)
    table('[{"v": null}, {"v": 1}]', warnings, sample=1)  # no value to type it by
    table('[{"v": "x"}, {"v": 1}, {"v": 2.5}, {"v": 3}]', warnings, sample=2)  # mixed: said
    table('[{"v": null}, {"v": "x"}, {"v": [1]}]', warnings, sample=1)
    assert [w.code for w in warnings] == ["JSON_TYPE_WIDENED"] * 3


@pytest.mark.parametrize(
    ("type_", "value", "got"),
    [
        ("double", "0.1", 0.1),  # the nearest double, which is what the type means
        ("double", "3.3333333333333333", 10 / 3),
        ("double", "1e400", None),
        ("double", "9007199254740993", None),
        ("double", "true", None),
        ("float", "0.5", 0.5),
        ("float", "1e39", None),
        ("int32", "7.0", 7),
        ("int32", "7.5", None),
        ("int32", "4294967296", None),
        ("timestamp[ms]", "0.5", None),
        ("date32", "1.5", None),
        ("time64[us]", "1.5", None),
        ("time64[us]", "-1", None),
        ("time64[us]", "86400000000", None),
        ("decimal128(38, 2)", "1.555", None),
        ("bool", "1", None),
    ],
)
def test_a_type_set_by_the_caller_holds_a_number_or_refuses_it(type_, value, got):
    document = f'[{{"v": {value}}}]'
    if got is None:
        assert refused(document, options={"types": {"v": type_}}).code == "SCHEMA_DRIFT"
    else:
        column = table(document, options={"types": {"v": type_}}).column("v")
        assert column.to_pylist() == [got]


# -- text cut in the middle of a character -------------------------------------------------------


@pytest.mark.parametrize(
    ("escaped", "read"),
    [
        (r"cut \ud83d", "cut \ufffd"),  # half of an emoji: Arrow takes no such text
        (r"\uDE00 cut", "\ufffd cut"),
        (r"\ud83d\ud83d\ude00", "\ufffd\U0001f600"),
        (r"\ud83dx\ude00", "\ufffdx\ufffd"),
        (r"\ud83d\ude00", "\U0001f600"),  # whole
        (r"C:\\ud83d", r"C:\ud83d"),  # an escaped backslash, and letters
    ],
)
def test_half_a_character_is_read_as_the_replacement_character(escaped, read):
    for document in (f'[{{"v": "{escaped}"}}]', f'[{{"{escaped}": "x"}}]'):
        for flatten in ("dotted", "struct", "none"):
            warnings: list[Issue] = []
            got = str(table(document, warnings, options={"flatten": flatten}).to_pylist()[0])
            assert read.replace("\\", "") in got.replace("\\", "")
            told = [w.code for w in warnings]
            assert told == (["JSON_BROKEN_TEXT"] if "\ufffd" in read else [])


def test_broken_text_is_told_once_with_its_place_and_never_shown():
    warnings: list[Issue] = []
    rows = JsonRows(JsonOptions(), warnings.append, ["a.jsonl"])
    for number in (4, 5):
        assert rows.loads(r'"secret \ud83d"', f"a.jsonl, line {number}") == "secret \ufffd"
    (told,) = warnings
    assert told.message.startswith("a.jsonl, line 4: ") and told.hint
    assert "secret" not in f"{told.message} {told.hint}"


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


DEEP = b"[" * (MAX_DEPTH + 1)


@pytest.mark.parametrize(
    ("data", "line"),
    [
        (b"[" * MAX_DEPTH + b"]" * MAX_DEPTH, None),
        (b"[]" * 5_000, None),
        (b'["a",\n"b",\n' + DEEP, 3),
        (b'["\\"' + DEEP + b'"]', None),  # an escaped quote ends no text
        (b'["\\\\"' + DEEP + b'"', 1),  # an escaped backslash escapes no quote
        (b'["\\\\\\"' + DEEP + b'"]', None),
        (b'["' + b"x" * 200_000 + b'",\n' + DEEP, 2),  # text longer than one look
        (b'["' + b"x" * 200_000 + b'\\"' + DEEP + b'"]', None),
        (b'["' + DEEP, None),  # text with no end: no nesting, and no JSON
    ],
)
def test_brackets_count_outside_text_alone(data, line):
    for before in (b"", b" " * 65_530, b" " * 65_535):  # wherever the look at a time ends
        assert too_deep(before + data) == line


class _Counted(bytes):
    """Bytes that count how many of them are gone through: the work done, which a busy machine
    cannot change, as it changes the time taken."""

    work: list[int]

    def replace(self, *args: Any) -> bytes:
        self.work.append(len(self))
        out = _Counted(super().replace(*args))
        out.work = self.work
        return out

    def __getitem__(self, at: Any) -> Any:
        part = super().__getitem__(at)
        self.work.append(len(part))
        return part


@pytest.mark.parametrize("piece", [b'"\\', b'\\"', b'"', b'""', b"\\", b"[]", b'"x",', b'"\\n\\"'])
def test_a_hostile_document_is_gone_through_a_fixed_number_of_times(piece):
    """64 KB of `"\\` took 26 s: a text with no end was looked for from each of its quotes."""
    data = _Counted(piece * (400_000 // len(piece)))
    data.work = []
    assert too_deep(data) is None
    assert len(data) <= sum(data.work) <= 3 * len(data)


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
