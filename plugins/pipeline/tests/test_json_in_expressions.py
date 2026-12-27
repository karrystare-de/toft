"""`json_get`, `parse_json` and `json_valid` in an expression: a value keeps every digit of the
text, and a text from which none can be taken for sure ends the step with a cause, or is guarded by
a `case`.

What is right is what Python's own `json` reads, with each number as the text it is written as."""

from __future__ import annotations

import json
import os
import random
import re
import time
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pyarrow as pa
import pytest

from toft.core.errors import HandlerError
from toft.core.rules import evaluate, load_rules
from toft_pipeline.configs import PipelineConfig

from .conftest import real_session
from .running import run_over
from .stepping import SECRET, both_refuse, refusal, same
from .test_in_a_list import seen, step

LONG = "19.990000000000000000001"


def bodies(*texts: str | None) -> pa.Table:
    return pa.table({"id": range(len(texts)), "body": pa.array(texts, pa.string())})


def taken(s: Any, table: pa.Table, expr: str) -> list[Any]:
    """What `expr` gives for each row, the same in a direct function and in a run."""
    return same(s, table, "map", columns={"x": expr})["x"].to_pylist()


AT = "pipeline.map: `columns`, `x`: "  # how a refusal of a direct `map` begins


def refused(s: Any, table: pa.Table, expr: str) -> tuple[str, str]:
    """The code and the message of the refusal of `expr`, without where it stands."""
    e = refusal(lambda: s.pipeline.map(table, columns={"x": expr}))
    assert e.message.startswith(AT) and e.hint
    return e.code, e.message.removeprefix(AT)


def test_a_direct_function_and_a_run_refuse_with_the_same_words(lakes):
    table = bodies('{"a": 1}', "{broken", None)
    direct, ran = both_refuse(lakes, table, "map", columns={"x": "json_get(body, '$.a')"})
    assert (ran.code, ran.hint) == (direct.code, direct.hint) == ("JSON_INVALID", direct.hint)
    said = "json_get takes JSON, and a text in `body` is none (1 of 3 rows)"
    assert direct.message == AT + said
    assert ran.message == "step `over` (map): `columns`, `x`: " + said
    assert "case(json_valid(body), json_get(body, '$.a'))" in direct.hint
    assert "`not json_valid(body)`" in direct.hint


# -- the digits -------------------------------------------------------------------------------

NUMBERS = [
    LONG,
    f"-{LONG}",
    "0.12345678901234567890123456789",
    "1234567890123456.5",
    "9007199254740993.0",
    "1.2345678901234567e5",
    "1.234567890123456789E-7",
    "1e-400",  # 0 to a DOUBLE
    "4.9e-324",
    "1E400",
    # whole numbers, which DuckDB never made a DOUBLE of
    "12345678901234567890123456789012345678901234567890",
    "-9223372036854775809",
    "18446744073709551616",
    "9007199254740993",
]


def test_a_number_keeps_every_digit(lakes):
    texts = [f'{{"no": "A-1", "a": {number}, "b": [0.5]}}' for number in NUMBERS]
    assert taken(lakes, bodies(*texts), "json_get(body, '$.a')") == NUMBERS


def test_a_number_that_loses_no_digit_is_written_as_it_always_was(lakes):
    """1.50 is the number 1.5: a contract that compares with '1.5' goes on as it was."""
    written = {"1.50": "1.5", "1e3": "1000.0", "19.99": "19.99", "-0.0": "-0.0", "7": "7"}
    texts = [f'{{"a": {number}, "long": {LONG}}}' for number in written]
    texts += [f'{{"a": {number}}}' for number in written]
    assert taken(lakes, bodies(*texts), "json_get(body, '$.a')") == [*written.values()] * 2


def test_a_number_inside_a_list_or_an_object_keeps_its_digits_and_stands_without_quotes(lakes):
    text = f'{{"a": {{"n": {LONG}, "t": "{LONG}", "l": [{LONG}, 1.50, "x"]}}}}'
    whole = f'{{"n":{LONG},"t":"{LONG}","l":[{LONG},1.5,"x"]}}'
    want = {
        "$.a": whole,
        "$": f'{{"a":{whole}}}',
        "$.a.l": f'[{LONG},1.5,"x"]',
        "$.a.l[0]": LONG,
        "$.a.t": LONG,
    }
    columns = {f"x{n}": f"json_get(body, '{path}')" for n, path in enumerate(want)}
    (row,) = same(lakes, bodies(text), "map", columns=columns).to_pylist()
    assert [row[name] for name in columns] == [*want.values()]


def test_a_text_that_looks_like_a_number_or_like_toft_s_own_mark_stays_as_it_is(lakes):
    values = [f": {LONG}, ", "\u0001toft:5", f'"{LONG}"', "\\1\\2", "NaN, ,]", "d41d8cd98f00b204"]
    texts = [json.dumps({"n": Decimal, "t": value}, default=lambda _: 0) for value in values]
    texts = [text.replace('"n": 0', f'"n": {LONG}') for text in texts]
    assert taken(lakes, bodies(*texts), "json_get(body, '$.t')") == values
    objects = taken(lakes, bodies(*texts), "json_get(body, '$')")
    assert [json.loads(text, parse_float=str) for text in objects] == [
        {"n": LONG, "t": value} for value in values
    ]


def test_the_digits_go_on_into_a_cast_and_a_comparison(lakes):
    table = bodies(f'{{"a": {LONG}}}', '{"a": 19.99}')
    cast = "cast(json_get(body, '$.a'), 'decimal(38,21)')"
    assert taken(lakes, table, cast) == [Decimal(LONG), Decimal("19.99")]
    assert taken(lakes, table, "json_get(body, '$.a') == '19.99'") == [False, True]
    assert taken(lakes, table, "cast(json_get(body, '$.a'), 'decimal(38,21)') * 2") == [
        2 * Decimal(LONG),
        Decimal("39.98"),
    ]


def _number(rng: random.Random) -> str:
    digits = "".join(rng.choices("0123456789", k=rng.choice([1, 3, 15, 16, 17, 30])))
    whole = str(int(digits))
    fraction = rng.choice(["", f".{rng.getrandbits(8)}", f".{rng.getrandbits(90):028}"])
    exponent = rng.choice(["", "", "", "e5", "E-12", "e+301", "e-320"])
    return rng.choice(["", "-"]) + whole + fraction + exponent


def _any_value(rng: random.Random, depth: int = 0) -> str:
    """The text of some JSON, with blanks in odd places, and with numbers and commas in texts."""
    blank = rng.choice(["", " ", "\n", "\t "])
    kind = rng.randrange(4 if depth > 2 else 6)
    if kind == 4:
        inner = f",{blank}".join(_any_value(rng, depth + 1) for _ in range(rng.randrange(4)))
        return f"[{blank}{inner}{blank}]"
    if kind == 5:
        keys = rng.sample(["a", "b", "total", "x y", "é"], rng.randrange(5))
        each = (f"{json.dumps(k)}{blank}:{blank}{_any_value(rng, depth + 1)}" for k in keys)
        return f"{{{blank}{f'{blank},'.join(each)}}}"
    texts = [f"{_number(rng)},", 'say "nan"', "a,]", "\\", "ü\n", f'{{"a": {_number(rng)}}}', ""]
    if kind == 0:
        return json.dumps(rng.choice(texts), ensure_ascii=rng.random() < 0.5)
    return rng.choice(["true", "false", "null"]) if kind == 1 else _number(rng)


def _numbers_exact(value: Any) -> Any:
    """`value` with 1.50 and 1.5 the same."""
    if isinstance(value, dict):
        return {key: _numbers_exact(one) for key, one in value.items()}
    return [_numbers_exact(one) for one in value] if isinstance(value, list) else value


def _read(text: str) -> Any:
    return json.loads(text, parse_float=Decimal, parse_int=Decimal)


def test_any_json_gives_what_python_reads(lakes):
    rng = random.Random(90)
    texts = [f'{{"a": {_any_value(rng)}, "b": {_any_value(rng)}}}' for _ in range(3000)]
    got = lakes.pipeline.map(
        bodies(*texts),
        columns={"a": "json_get(body, '$.a')", "whole": "json_get(body, '$')"},
    ).to_pydict()
    for text, a, whole in zip(texts, got["a"], got["whole"], strict=True):
        want = _read(text)
        assert _read(whole) == want, text
        if isinstance(want["a"], str) or want["a"] is None:
            assert a == want["a"], text
        else:
            assert _read(a) == want["a"], text


# -- texts that are no JSON -------------------------------------------------------------------

NO_JSON = [
    "{broken", "", "  ", "{'a': 1}", '{"a": 01}', '{"a": 1} x', '\ufeff{"a": 1}',
    # what DuckDB takes for JSON, and the standard and Python do not
    '{"a": 1,}', "[1, ]", '{"a": NaN}', '{"a": -Infinity}', '{"a": [inf]}', "nan",
]  # fmt: skip
JSON = [
    '{"a": 1}', "[]", "null", "5", '"x"', ' {"a": [1, 2]} ',
    '{"a": "NaN, ,] inf"}', '{"a": ", }", "nan": 1}', '{"a": ": nan"}', r'{"a": "\", nan ,]"}',
]  # fmt: skip


def _strict(text: str) -> bool:
    def no(word: str) -> None:
        raise ValueError(word)

    try:
        json.loads(text, parse_constant=no)
    except ValueError:
        return False
    return True


def test_json_valid_is_true_for_json_as_the_standard_has_it(lakes):
    texts = [*NO_JSON, *JSON]
    want = [False] * len(NO_JSON) + [True] * len(JSON)
    assert [_strict(text) for text in texts] == want
    assert taken(lakes, bodies(*texts, None), "json_valid(body)") == [*want, None]


def test_a_text_that_is_no_json_ends_the_step_with_its_cause(lakes):
    for text in NO_JSON:
        table = bodies('{"a": 1}', text, None, '{"b": 1}', text)
        assert refused(lakes, table, "json_get(body, '$.a')") == (
            "JSON_INVALID",
            "json_get takes JSON, and a text in `body` is none (2 of 5 rows)",
        ), text


def test_the_way_the_hint_says_goes_on_with_null_and_finds_the_rows(lakes):
    table = bodies(*NO_JSON, '{"a": 7}', None)
    got = taken(lakes, table, "case(json_valid(body), json_get(body, '$.a'))")
    assert got == [None] * len(NO_JSON) + ["7", None]
    kept = same(lakes, table, "filter", expr="not json_valid(body)")
    assert kept["body"].to_pylist() == NO_JSON


def test_a_text_that_is_worked_out_first_is_told_without_a_name(lakes):
    table = bodies('{"a": "{\\"b\\": 5}"}', '{"a": "{b"}')
    inner = "json_get(json_get(body, '$.a'), '$.b')"
    said = "json_get takes JSON, and a text it was given is none"
    assert refused(lakes, table, inner) == ("JSON_INVALID", f"{said} (1 of 2 rows)")
    changed = "json_get(replace(body, ':', ';'), '$.a')"
    assert refused(lakes, table, changed) == ("JSON_INVALID", f"{said} (2 of 2 rows)")
    guarded = f"case(json_valid(json_get(body, '$.a')), {inner}, 'none')"
    assert taken(lakes, table, guarded) == ["5", "none"]


# -- one key twice ----------------------------------------------------------------------------

TWICE = [
    ('{"a": 1, "a": 2}', "$.a"),
    ('{"a": 1, "b": 0, "a": 1}', "$.a"),
    ('{\n  "a": null,\n  "a": 2\n}', "$.a"),
    ('{"a": {"b": 1}, "a": {"c": 2}}', "$.a.c"),
    ('{"o": {"a": 1, "a": 2}}', "$.o.a"),
    ('{"o": [0, {"a": 1, "a": 2}]}', "$.o[1].a"),
    ('{"a": 1, "\\u0061": 2}', "$.a"),
    ('{"x y": 1, "x y": 2}', '$."x y"'),
    ('{"q\\"t": 1, "q\\u0022t": 2}', '$."q\\"t"'),
    ('{"s/l": 1, "s\\/l": 2}', "$.s/l"),
    ('{"a": 1, "a": 2}', "a"),
    # where toft can't tell which keys are on the way, none may be there twice
    ('{"o": {"a": 1, "a": 2}}', "/o/a"),
    ('{"a": null, "a": 2}', "/a"),
    ('{"o": [{"a": 1, "a": 2}]}', "$.o[*].a"),
    ('{"a": 1, "a": 2}', "$.*"),
]


def test_two_equal_keys_on_the_path_are_refused(lakes):
    for text, path in TWICE:
        table = bodies('{"a": 1}', text, None, "{}")
        assert refused(lakes, table, f"json_get(body, {path!r})") == (
            "JSON_KEY_TWICE",
            "json_get takes one value, and an object in `body` has a key twice (1 of 4 rows)",
        ), (text, path)


def test_two_equal_keys_that_the_path_does_not_go_through_are_none_of_its_business(lakes):
    text = '{"a": {"b": 1}, "x": 1, "x": 2, "y": {"a": 1, "a": 2, "b": 0, "b": 3}}'
    assert taken(lakes, bodies(text), "json_get(body, '$.a.b')") == ["1"]
    text = '{"o": {"o": 1, "o": 2, "a": 3}, "a": 4, "a": 5}'  # another object's key is no matter
    assert taken(lakes, bodies(text), "json_get(body, '$.o.a')") == ["3"]
    text = '{"a": "\\"a\\": \\"a\\"", "b": ["a", {"a": "a"}]}'
    assert taken(lakes, bodies(text), "json_get(body, '$.a')") == ['"a": "a"']


def test_json_valid_says_nothing_of_two_equal_keys(lakes):
    assert taken(lakes, bodies('{"a": 1, "a": 2}'), "json_valid(body)") == [True]


# -- the whole of a text ----------------------------------------------------------------------

LOSING = [  # numbers that DuckDB's `json` writes as others
    LONG,
    f"-{LONG}",
    "0.12345678901234567890123456789",
    "0.10000000000000001",
    "9007199254740993.0",
    "12345678901234567890.5",
    "123456789012345678e2",
    "1.234567890123456789E-7",
    "1.2345678901234567e-07",
    "1e-400",
    "1e-99999999999999999999",
]
KEEPING = {  # and those that it only writes in another way, or in no other
    "1.50": "1.5",
    "1e3": "1000.0",
    "19.9900000000000000": "19.99",
    "-0.0000000000000000": "-0.0",
    "0e400": "0.0",
    "0.00000000000000012": "1.2e-16",
    "1E+007": "10000000.0",
    "1.2345678901234567e5": "123456.78901234567",
    "-1.2345678901234567e+20": "-123456789012345670000.0",
    "0.30000000000000004": "0.30000000000000004",
    "1E400": "1E400",
    "1e99999999999999999999": "1e99999999999999999999",
    "12345678901234567890123456789012345678901234567890": "1234567890" * 5,
    "-9223372036854775809": "-9223372036854775809",
}


def test_parse_json_keeps_every_digit(lakes):
    texts = [f'{{ "a": {number},\n"b": [0.50, {{"c" : {number}}}] }}' for number in LOSING]
    want = [f'{{"a":{number},"b":[0.5,{{"c":{number}}}]}}' for number in LOSING]
    assert taken(lakes, bodies(*texts, *LOSING), "parse_json(body)") == [*want, *LOSING]


def test_parse_json_writes_a_number_that_loses_no_digit_as_it_always_did(lakes):
    """A contract that compares or hashes what it gave goes on as it was; beside a number that lost
    digits too, so how one is written hangs on no other."""
    table = bodies(*KEEPING, *[f"[{number}, {LONG}]" for number in KEEPING])
    want = [*KEEPING.values(), *[f"[{written},{LONG}]" for written in KEEPING.values()]]
    assert taken(lakes, table, "parse_json(body)") == want


_PIECE = re.compile(r'"(?:[^"\\]|\\.)*"|(-?[0-9][0-9.eE+-]*)')


def _numbers(text: str) -> list[str]:
    """The numbers in the JSON `text` as they are written, in their order."""
    return [found[1] for found in _PIECE.finditer(text) if found[1]]


def test_parse_json_differs_from_duckdb_s_own_only_in_numbers_that_lost_digits(lakes):
    rng = random.Random(166)
    texts = [_any_value(rng) for _ in range(6000)]
    table = bodies(*texts)
    before = lakes.pipeline.raw(table, sql="SELECT id, json(body) AS x FROM {0} ORDER BY id")
    got = lakes.pipeline.map(table, columns={"x": "parse_json(body)"})
    assert got.schema.field("x") == before.schema.field("x")
    lost = 0
    for text, was, now in zip(texts, before["x"].to_pylist(), got["x"].to_pylist(), strict=True):
        numbers = zip(_numbers(text), _numbers(was), strict=True)
        want = [old if Decimal(old) == Decimal(given) else given for given, old in numbers]
        rest = iter(want)
        assert now == _PIECE.sub(lambda m, rest=rest: next(rest) if m[1] else m[0], was), text
        assert _read(now) == _read(text), text
        lost += now != was
    assert 1000 < lost < 5000  # so both kinds are many


def test_parse_json_keeps_all_else_that_a_text_holds(lakes):
    given = {
        " null ": "null",
        '{"a": 1, "a": 2}': '{"a":1,"a":2}',  # nothing is taken, so nothing is lost
        r'["\u0061\/", "\u0001", "é"]': r'["a/","\u0001","é"]',
        f'{{"n": {LONG}, "t": ": {LONG}, "}}': f'{{"n":{LONG},"t":": {LONG}, "}}',
        f'["{LONG}", {LONG}, "NaN, ,]"]': f'["{LONG}",{LONG},"NaN, ,]"]',
        f'["\\"", {LONG}, "\\u0001toft:5"]': f'["\\"",{LONG},"\\u0001toft:5"]',
    }
    like = '": 00123456789012345678, 1.2.3.4.5.6.7.8.9, 04e9800998, -"'  # numbers, but in no JSON
    given |= {like: like, f"[{like}, {LONG}, 1.50]": f"[{like},{LONG},1.5]"}
    assert taken(lakes, bodies(*given, None), "parse_json(body)") == [*given.values(), None]


def test_parse_json_of_a_text_that_is_no_json_ends_the_step_with_its_cause(lakes):
    for text in NO_JSON:
        table = bodies('{"a": 1}', text, None, '{"b": 1}', text)
        assert refused(lakes, table, "parse_json(body)") == (
            "JSON_INVALID",
            "parse_json takes JSON, and a text in `body` is none (2 of 5 rows)",
        ), text


def test_parse_json_is_guarded_as_its_hint_says(lakes):
    table = bodies(*NO_JSON, "[7.0]", None)
    direct, ran = both_refuse(lakes, table, "map", columns={"x": "parse_json(body)"})
    said = "parse_json takes JSON, and a text in `body` is none (13 of 15 rows)"
    assert (direct.message, ran.message) == (
        AT + said,
        f"step `over` (map): `columns`, `x`: {said}",
    )
    guarded = "case(json_valid(body), parse_json(body))"
    assert guarded in direct.hint and ran.hint == direct.hint
    assert taken(lakes, table, guarded) == [None] * len(NO_JSON) + ["[7.0]", None]


def test_a_value_is_taken_out_of_what_parse_json_gives_with_its_digits(lakes):
    table = bodies(f'{{"a": {LONG}, "b": "{{\\"c\\": {LONG}}}"}}')
    want = {
        "json_get(parse_json(body), '$.a')": LONG,
        "parse_json(json_get(body, '$.b'))": f'{{"c":{LONG}}}',
        "parse_json(parse_json(body))": f'{{"a":{LONG},"b":"{{\\"c\\": {LONG}}}"}}',
        "json_valid(parse_json(body))": True,
    }
    assert {expr: taken(lakes, table, expr) for expr in want} == {e: [v] for e, v in want.items()}


def test_parse_json_of_what_is_no_text_keeps_its_digits(lakes):
    kind = pa.struct([("a", pa.decimal128(38, 21)), ("b", pa.decimal128(38, 21))])
    rows = [{"a": Decimal(LONG), "b": Decimal("1.5")}, None]
    table = pa.table({"s": pa.array(rows, kind), "n": [5, None], "f": [0.1, None]})
    assert taken(lakes, table, "parse_json(s)") == [f'{{"a":{LONG},"b":1.5}}', None]
    assert taken(lakes, table, "parse_json(n)") == ["5", None]
    assert taken(lakes, table, "parse_json(f)") == ["0.1", None]
    assert taken(lakes, table, "parse_json(None)") == [None, None]


def test_parse_json_of_a_variable_says_its_cause(lakes):
    asked = step("it", "map", {"columns": {"x": "parse_json(:v)"}}, "t1")
    assert seen(lakes, (bodies("1"),), asked, v=f"[ {LONG} ]")[0]["x"] == f"[{LONG}]"
    e = refusal(lambda: seen(lakes, (bodies("1"),), asked, v=f"{{{SECRET}"))
    assert "parse_json takes JSON, and a text it was given is none" in str(e)


def test_parse_json_of_a_long_list_takes_no_longer_than_its_length_asks_for(lakes):
    items = ",".join([LONG, "19.9900000000000000"] * 100_000)
    start = time.perf_counter()
    (got,) = lakes.pipeline.map(bodies(f"[{items}]"), columns={"x": "parse_json(body)"})["x"]
    assert got.as_py() == "[" + ",".join([LONG, "19.99"] * 100_000) + "]"
    assert time.perf_counter() - start < 10


# -- to_json ----------------------------------------------------------------------------------


def test_to_json_of_what_is_json_keeps_every_digit_and_puts_no_quotes_round_it(lakes):
    texts = [f'{{ "a": {number}, "b": [0.50, "{LONG}"] }}' for number in LOSING]
    want = [f'{{"a":{number},"b":[0.5,"{LONG}"]}}' for number in LOSING]
    table = bodies(*texts, *KEEPING, None)
    assert taken(lakes, table, "to_json(parse_json(body))") == [*want, *KEEPING.values(), None]


def test_the_digits_stay_however_deep_a_to_json_stands(lakes):
    table = bodies(f'{{"a": {LONG}, "b": 1.50}}')
    whole = f'{{"a":{LONG},"b":1.5}}'
    want = {
        "to_json(to_json(parse_json(body)))": whole,
        "to_json(coalesce(parse_json(body), parse_json('[1]')))": whole,
        "to_json(case(id == 0, parse_json(body)))": whole,
        "json_get(to_json(parse_json(body)), '$.a')": LONG,
        "parse_json(to_json(parse_json(body)))": whole,
        "concat(to_json(parse_json(body)), ' x')": f"{whole} x",
    }
    columns = {f"x{n}": expr for n, expr in enumerate(want)}
    (row,) = same(lakes, table, "map", columns=columns).to_pylist()
    assert {expr: row[name] for name, expr in columns.items()} == want


def test_to_json_of_a_text_or_a_number_is_as_it_was(lakes):
    table = pa.table({"t": [f'[{LONG}, "é"]', None], "d": [Decimal(LONG), None], "f": [0.1, None]})
    assert taken(lakes, table, "to_json(t)") == [f'"[{LONG}, \\"é\\"]"', None]  # a text, in quotes
    assert taken(lakes, table, "to_json(d)") == [LONG, None]
    assert taken(lakes, table, "to_json(f)") == ["0.1", None]
    assert taken(lakes, table, "to_json(None)") == [None, None]


# what holds JSON in a list, a struct or a map, as only a step in SQL makes it: `j` is the JSON
HOLDING = [
    "[j]",
    "[j, NULL, '1.50'::JSON]",
    "[]::JSON[]",
    "[[j], NULL, []]",
    "array_value(j, j)",
    "{'a': j}",
    """{'n': 1.50, 'no "name", (x)': j, 'é': j::VARCHAR, 'none': NULL, 'l': [1.0::DOUBLE]}""",
    "{'a': {'b': [{'c': j}]}}",
    "map {'k': j, 'a \"b\"': NULL}",
    "map {1.50: [j]}",
    "map {DATE '2026-03-01': {'x': j}}",
    "map {}::MAP(VARCHAR, JSON)",
    "row(j, 1)",
    "CASE WHEN id > 0 THEN [j] END",
    "CASE WHEN id > 0 THEN {'a': j} END",
    "CASE WHEN id > 0 THEN map {'k': j} END",
]


def test_json_in_a_list_a_struct_or_a_map_keeps_every_digit(lakes):
    """The same as DuckDB writes, but for the digits; so all of it where none is lost."""
    table = bodies(f'{{ "a": {LONG}, "t": "{LONG}" }}', f"[1.50, {LONG}]", "[ 1.50 ]", None)
    made = ", ".join(f"{holding} AS x{n}" for n, holding in enumerate(HOLDING))
    names = [f"x{n}" for n in range(len(HOLDING))]
    query = f"SELECT id, {made} FROM (SELECT id, body::JSON AS j FROM t1)"
    was = ", ".join(f"CAST(to_json({x}) AS VARCHAR) AS was_{x}" for x in names)  # in DuckDB's words
    gives = {"id": "id"} | {f"was_{x}": f"was_{x}" for x in names}
    gives |= {f"to_{x}": f"to_json({x})" for x in names}
    gives |= {f"parse_{x}": f"parse_json({x})" for x in names}
    gives |= {f"get_{x}": f"json_get({x}, '$')" for x in names}
    gives |= {"one": "json_get(x0, '$[0].a')", "many": "json_get(x0, '$[*].a')"}
    gives |= {"both": "to_json(concat(x0, x0))", "second": "json_get(concat(x0, x0), '$[1]')"}
    rows = seen(
        lakes,
        (table,),
        step("asked", "sql", {"query": query}, "t1"),
        step("beside", "sql", {"query": f"SELECT *, {was} FROM asked"}, "asked"),
        step("given", "map", {"columns": gives}, "beside"),
        step("sorted", "sort", {"by": ["id"]}, "given"),
    )
    assert (rows[0]["one"], rows[0]["many"]) == (LONG, [LONG])
    first = f'{{"a":{LONG},"t":"{LONG}"}}'
    assert (rows[0]["both"], rows[0]["second"]) == (f"[{first},{first}]", first)
    lost = 0
    for row in rows:
        for x, holding in zip(names, HOLDING, strict=True):
            was = row[f"was_{x}"]
            want = None if was is None else re.sub(r"\b19\.99\b(?!\d)", LONG, was)
            got = (row[f"to_{x}"], row[f"parse_{x}"], row[f"get_{x}"])
            assert got == (want, want, want), holding
            lost += want != was
    # in two rows, but for the two with nothing in them, and the last three in the first row
    assert lost == 2 * (len(HOLDING) - 2) - 3


# -- NaN and infinity, which JSON has not ----------------------------------------------------------

NAN, INF = float("nan"), float("inf")
NOT_FINITE = {
    "f": [NAN, INF, -INF, 0.1, None],
    "s": [{"a": NAN, "t": "x"}, {"a": 1.5, "t": "NaN, ,]"}, {"a": INF}, {"a": None}, None],
    "l": [[1.5], [], [0.5, -INF], [NAN, None], None],
    "deep": [[{"a": [NAN]}], [{"a": [1.0]}], [{"a": [INF]}], [None], None],
    "real": pa.array([NAN, 1.5, INF, 0.5, None], pa.float32()),
}
WRITTEN = {
    "f": [None, None, None, "0.1", None],
    "s": [None, '{"a":1.5,"t":"NaN, ,]"}', None, '{"a":null,"t":null}', None],
    "l": ["[1.5]", "[]", None, None, None],
    "deep": [None, '[{"a":[1.0]}]', None, "[null]", None],
    "real": [None, "1.5", None, "0.5", None],
}


@pytest.mark.parametrize("name", NOT_FINITE)
def test_a_nan_and_an_infinite_number_are_no_json_wherever_it_is_written(lakes, name):
    """What reads such a text refuses it: Python with the standard's words, `parse_json` too."""
    table = pa.table(NOT_FINITE)
    rows = sum(want is None for want in WRITTEN[name]) - 1
    for expr in ("to_json({})", "parse_json({})", "json_get({}, '$')"):
        function = expr.partition("(")[0]
        assert refused(lakes, table, expr.format(name)) == (
            "JSON_INVALID",
            f"{function} makes JSON, which has no NaN and no infinite number, and a value in "
            f"`{name}` is one or has one ({rows} of 5 rows)",
        )
        guarded = f"case(json_valid({name}), {expr.format(name)})"
        assert taken(lakes, table, guarded) == WRITTEN[name]
    valid = [want is not None for want in WRITTEN[name][:-1]]
    assert taken(lakes, table, f"json_valid({name})") == [*valid, None]


def test_the_hint_says_how_to_go_on_with_a_null_for_such_a_row(lakes):
    table = pa.table(NOT_FINITE)
    direct, ran = both_refuse(lakes, table, "map", columns={"x": "to_json(s)"})
    assert direct.hint == ran.hint
    assert "case(json_valid(s), to_json(s))" in direct.hint and "`not json_valid(s)`" in direct.hint
    for call in ("parse_json(s)", "json_get(s, '$.a')"):
        e = refusal(lambda call=call: lakes.pipeline.map(table, columns={"x": call}))
        assert f"case(json_valid(s), {call})" in e.hint
    e = refusal(lambda: lakes.pipeline.map(table, columns={"x": "to_json(f * 2)"}))
    assert "a value it was given is one or has one (3 of 5 rows)" in e.message
    # 1.0 / 0.0 made in the same expression is one too
    told = refusal(lambda: lakes.pipeline.map(table, columns={"x": "to_json(exp(f * 1e4))"}))
    assert told.code == "JSON_INVALID"


def test_json_that_a_step_in_sql_made_with_a_nan_in_it_is_refused_too(lakes):
    made = step("made", "sql", {"query": "SELECT to_json(f) AS j, [to_json(f)] AS l FROM t1"}, "t1")
    for expr in ("to_json(j)", "to_json(l)", "parse_json(j)", "json_get(l, '$[0]')"):
        asked = step("it", "map", {"columns": {"x": expr}}, "made")
        e = refusal(lambda asked=asked: seen(lakes, (pa.table(NOT_FINITE),), made, asked))
        assert e.code == "JSON_INVALID" and "(3 of 5 rows)" in e.message, expr


# -- the guarded side -------------------------------------------------------------------------

ROWS = 400_000


@pytest.fixture(scope="module")
def some_broken() -> pa.Table:
    """Many rows of which each seventh is broken, so that no part that a thread takes has none."""
    broken = ("{broken", "", '{"a": 1,}')
    texts = [broken[n // 7 % 3] if n % 7 == 0 else f'{{"a": {n}, "b": {n}.5}}' for n in range(ROWS)]
    return bodies(*texts)


GUARDED = "case(json_valid(body), json_get(body, '$.a'))"


def test_the_guarded_side_is_worked_out_for_no_broken_row(lakes, some_broken):
    """In every place an expression stands, and twice, as DuckDB works out once what it finds
    twice."""
    threads = lakes.pipeline.raw(some_broken, sql="SELECT current_setting('threads') AS n FROM {0}")
    assert threads["n"][0].as_py() == min(PipelineConfig().threads, os.cpu_count() or 1)
    want = [None if n % 7 == 0 else str(n) for n in range(ROWS)]
    again = {name: GUARDED for name in ("x", "y")} | {"z": f"length({GUARDED})"}
    again["whole"] = "case(json_valid(body), parse_json(body))"
    got = lakes.pipeline.map(some_broken, columns=again)
    assert got["x"].to_pylist() == want and got["y"].to_pylist() == want
    whole = [None if n % 7 == 0 else f'{{"a":{n},"b":{n}.5}}' for n in range(ROWS)]
    assert got["whole"].to_pylist() == whole
    kept = "case(json_valid(body), cast(json_get(body, '$.a'), 'integer') < 100, id < 50)"
    rows = lakes.pipeline.filter(some_broken, kept)["id"].to_pylist()
    assert rows == [n for n in range(100) if n % 7 or n < 50]
    summed = lakes.pipeline.group_by(
        some_broken, keys=[], agg={"n": f"sum(cast({GUARDED}, 'bigint'))"}
    )
    assert summed["n"].to_pylist() == [sum(n for n in range(ROWS) if n % 7)]
    ran = run_over(lakes, some_broken, ("map", {"columns": {"x": GUARDED}}))
    assert ran["x"].to_pylist() == want
    with pytest.raises(HandlerError) as e:
        lakes.pipeline.map(some_broken, columns={"x": "json_get(body, '$.a')"})
    broken = f"({(ROWS + 6) // 7:,} of {ROWS:,} rows)"
    assert e.value.code == "JSON_INVALID" and e.value.message.endswith(broken)


def test_a_step_before_leaves_the_broken_rows_out(lakes, some_broken):
    """A step's rows are all there before the next one reads them, so DuckDB makes no one filter of
    two."""
    whole = ("filter", {"expr": "json_valid(body)"})
    ran = run_over(lakes, some_broken, whole, ("filter", {"expr": "json_get(body, '$.a') != '1'"}))
    assert ran["id"].to_pylist() == [n for n in range(ROWS) if n % 7 and n != 1]


# -- rules ------------------------------------------------------------------------------------


def _verdict(con: Any, expr: str) -> Any:
    rules = load_rules([{"type": "expect", "expr": expr}])
    return evaluate(con, "t", rules, datetime.now(UTC), sample=0)[0]


def test_an_expect_rule_says_the_cause_and_how_many_rows(sandboxed):
    sandboxed.execute(
        "CREATE TABLE t AS SELECT unnest(['{\"a\": 1}', '{broken', '{\"a\": 1, \"a\": 2}', "
        f"'{{\"a\": {LONG}}}']) AS body"
    )
    with pytest.raises(HandlerError) as e:
        _verdict(sandboxed, "json_get(body, '$.a') != '19.99'")
    assert e.value.code in ("JSON_INVALID", "JSON_KEY_TWICE")
    assert e.value.message.startswith("rule 1 (expect): json_get takes ") and e.value.hint
    assert e.value.message.endswith("(1 of 4 rows)")
    assert _verdict(sandboxed, "json_valid(body)").violations == 1
    sandboxed.execute("DELETE FROM t WHERE body LIKE '%a%a%'")
    only = "case(json_valid(body), json_get(body, '$.a') != '19.99', 1 == 1)"
    assert _verdict(sandboxed, only).passed


def test_an_expect_rule_reads_a_whole_text_in_the_same_way(sandboxed):
    sandboxed.execute(f"CREATE TABLE t AS SELECT unnest(['[ {LONG} ]', '[ 1.50 ]']) AS body")
    kept = _verdict(sandboxed, f"parse_json(body) in ('[{LONG}]', '[1.5]')")
    assert kept.passed
    sandboxed.execute("INSERT INTO t VALUES ('{broken'), ('[NaN]')")
    with pytest.raises(HandlerError) as e:
        _verdict(sandboxed, "parse_json(body) != '[1.5]'")
    said = "rule 1 (expect): parse_json takes JSON, and a text in `body` is none (2 of 4 rows)"
    assert (e.value.code, e.value.message) == ("JSON_INVALID", said)


# -- what it is given -------------------------------------------------------------------------


def test_a_struct_gives_its_values_with_their_digits(lakes):
    kind = pa.struct([("a", pa.decimal128(38, 21)), ("b", pa.float64())])
    table = pa.table({"s": pa.array([{"a": Decimal(LONG), "b": 0.5}, None], kind)})
    assert taken(lakes, table, "json_get(s, '$.a')") == [LONG, None]
    assert taken(lakes, table, "json_valid(s)") == [True, None]


def test_a_path_may_come_from_a_column_or_give_a_list(lakes):
    table = pa.table(
        {"body": [f'{{"a": {LONG}, "l": [{{"k": {LONG}}}, {{"k": 2}}]}}'] * 2, "p": ["$.a", "l"]}
    )
    want = {
        "json_get(body, p)": [LONG, f'[{{"k":{LONG}}},{{"k":2}}]'],
        "json_get(body, concat('$.', 'a'))": [LONG] * 2,
        "json_get(body, concat('$.l', '[*].k'))": [[LONG, "2"]] * 2,
        "json_get(body, '$.l[*].k')": [[LONG, "2"]] * 2,
        "json_get(body, '/l/1/k')": ["2"] * 2,
        "json_get(body, '$.l[-1].k')": ["2"] * 2,
        "json_get(body, '$.l[#-1].k')": ["2"] * 2,
        "json_get(None, '$.a')": [None] * 2,
    }
    columns = {f"x{n}": expr for n, expr in enumerate(want)}
    got = same(lakes, table, "map", columns=columns).to_pydict()
    assert {expr: got[name] for name, expr in columns.items()} == want
    bad = refusal(lambda: lakes.pipeline.map(table, columns={"x": "json_get(body, '$[')"}))
    assert bad.code == "SQL_ERROR" and "JSON path error" in bad.message
    wrong = pa.table({"body": ['{"a": 1}'], "p": ["$["]})  # only seen as the row is read
    assert refusal(lambda: lakes.pipeline.map(wrong, columns={"x": "json_get(body, p)"})).code


def test_a_path_may_come_out_of_json(lakes):
    table = pa.table({"body": [f'{{"a": {LONG}}}'], "at": ['{"p": "$.a"}']})
    assert taken(lakes, table, "json_get(body, json_get(at, '$.p'))") == [LONG]


def test_a_long_list_takes_no_longer_than_its_length_asks_for(lakes):
    items = ",".join(['{"k": 1.5}'] * 100_000)
    table = bodies(f'{{"a": [{items}], "z": {LONG}}}')
    start = time.perf_counter()
    (got,) = lakes.pipeline.map(table, columns={"x": "json_get(body, '$.a[*].k')"})["x"].to_pylist()
    assert got == ["1.5"] * 100_000
    assert time.perf_counter() - start < 10  # minutes, when each item asks for the whole text


@pytest.mark.parametrize("name", ["json_get", "parse_json"])
def test_wide_texts_take_no_more_memory_than_duckdb_s_own_function(lakes, name):
    """DuckDB holds what a JSON function read of some 2,000 rows, for each function that reads."""
    lines = ", ".join(['{"sku": "tea", "qty": 2, "price": 3.50}'] * 500)
    texts = [f'{{"total": {n}.5, "lines": [{lines}]}}' for n in range(2_048)]
    expr, mib, want = {
        "json_get": ("json_get(body, '$.total')", 300, [f"{n}.5" for n in range(2_048)]),
        "parse_json": (
            "length(parse_json(body))",
            400,  # DuckDB's `json` needs 350, and one that reads each text twice over 500
            [len(json.dumps(json.loads(text), separators=(",", ":"))) for text in texts],
        ),
    }[name]
    lakes.close()
    with real_session(pipeline=PipelineConfig(memory_bytes=mib * 2**20, threads=1)) as small:
        got = small.pipeline.map(bodies(*texts), columns={"x": expr})
        assert got["x"].to_pylist() == want


def test_lists_of_floats_that_lose_no_digit_take_little_memory(lakes):
    """Such as embeddings: a program writes a float with all the digits it needs, 17 or fewer, so
    DuckDB's `json` rounds none. To look at each number takes more than twice this memory when the
    whole text is gone over for it."""
    rng = random.Random(1)
    table = bodies(*[json.dumps([rng.random() for _ in range(500)]) for _ in range(256)] * 8)
    lakes.close()
    with real_session(pipeline=PipelineConfig(memory_bytes=300 * 2**20, threads=1)) as small:
        got = small.pipeline.map(table, columns={"x": "length(parse_json(body))"})
        own = small.pipeline.raw(table, sql="SELECT length(json(body)) AS x FROM {0}")
    assert got["x"].to_pylist() == own["x"].to_pylist()


def test_a_path_with_many_long_keys_is_read_as_fast(lakes):
    keys = [f"{n:03}{'k' * 197}" for n in range(40)]
    text = "".join(f'{{"{key}": ' for key in keys) + LONG + "}" * len(keys)
    start = time.perf_counter()
    assert (
        taken(lakes, bodies(*[text] * 1_000), f"json_get(body, '$.{'.'.join(keys)}')")
        == [LONG] * 1_000
    )
    assert time.perf_counter() - start < 10  # half a minute, when one pattern looks for them all


def test_a_path_may_be_a_variable(lakes):
    table = bodies(f'{{"a": {LONG}}}')
    asked = step("it", "map", {"columns": {"x": "json_get(body, :at)"}}, "t1")
    assert seen(lakes, (table,), asked, at="$.a")[0]["x"] == LONG


def test_columns_called_as_the_names_in_the_sql_are_not_taken_for_them(lakes):
    table = pa.table({"_held": [f'{{"k": 1, "l": {LONG}}}'], "k": ["k"], "_held_one": ["k"]})
    assert taken(lakes, table, "json_get(_held, '$.l')") == [LONG]
    assert taken(lakes, table, "json_get(trim(_held), '$.k')") == ["1"]
    for name in ("_held_one_value", "_HELD_ONE_MARK", "_held_one_key"):
        table = pa.table({name: [f'{{"k": {LONG}, "l": "\\u0061"}}', '{"l": 1}']})
        assert taken(lakes, table, f"json_get({name}, '$.k')") == [LONG, None], name
    for name in ("_held_one_part", "_held_one_written", "n"):
        table = pa.table({name: [f"[{LONG}, 1.50]"], "id": [1]})
        assert taken(lakes, table, f"parse_json({name})") == [f"[{LONG},1.5]"], name
        assert taken(lakes, table, f"parse_json(trim({name}))") == [f"[{LONG},1.5]"], name


def test_calls_in_calls_do_not_double_the_work(lakes):
    text = "5"
    for _ in range(12):
        text = json.dumps({"a": text})
    expr = "json_get(" * 12 + "body" + ", '$.a')" * 12
    start = time.perf_counter()
    assert lakes.pipeline.map(bodies(text), columns={"x": expr})["x"].to_pylist() == ["5"]
    whole = "parse_json(" * 12 + "body" + ")" * 12
    assert lakes.pipeline.map(bodies(LONG), columns={"x": whole})["x"].to_pylist() == [LONG]
    assert time.perf_counter() - start < 10


def test_no_part_of_a_text_is_in_the_error(lakes):
    table = bodies(f"{{{SECRET}", f'{{"{SECRET}": 1, "{SECRET}": 2}}')
    refused(lakes, table, "json_get(body, '$.a')")
    refused(lakes, table, "parse_json(body)")
    refused(lakes, table.slice(1), f"json_get(body, '$.{SECRET}')")  # a literal may be one too
