"""JSON steps in whole pipelines: orders in JSON to a lake's table, what a dry run sees of the keys,
the same rows and columns from many threads, the ways out that a refusal and a warning tell, and
no value of a row anywhere but in the rows."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pyarrow as pa
import pytest

from toft.core.errors import HandlerError
from toft.session import Session
from toft_pipeline.configs import PipelineConfig
from toft_pipeline.document import PipelineDocument

from .conftest import ok, real_session, refused
from .running import Look, Numbers, chain, run
from .stepping import SECRET, refusal

pytestmark = pytest.mark.filterwarnings("ignore:TEXT_NOT_READ", "ignore:TEXT_READ_IN_PART")

FLAT = ("json_flatten", {"column": "body"})


@pytest.fixture(autouse=True)
def nothing_held() -> Iterator[None]:
    yield
    Numbers.held = ()


def put(s: Session, *texts: str | None) -> None:
    rows = pa.table({"day": range(1, len(texts) + 1), "body": pa.array(texts, pa.string())})
    ok(s.dispatch("dataset.write", rows, table="sales.bodies", mode="overwrite"))


def table_of(s: Session, name: str) -> pa.Table:
    return s.dispatch("dataset.fetch_all", table=name).raise_for_error().value


def test_orders_in_json_become_a_lake_s_table(lakes):
    """In main: the session `lakes` can start no runtime, and the pipeline needs none."""
    put(
        lakes,
        '{"no": "A-1", "customer": {"id": 7}, "lines": [{"sku": "tea", "price": 19.90, "qty": 2},'
        ' {"sku": "cup", "price": 4.05}]}',
        '{"no": "A-2", "customer": {"id": 8}, "lines": []}',
    )
    steps = (
        ("lake", {"table": "sales.bodies"}),
        ("add", {"columns": {"line": "body", "no": "json_get(body, '$.no')"}}),
        ("json_explode", {"column": "line", "path": "$.lines"}),
        ("json_flatten", {"column": "line", "prefix": "line_"}),
        ("cast", {"columns": {"line_qty": "integer", "line_price": "decimal(12, 2)"}}),
        ("select", {"columns": ["no", "line_sku", "line_qty", "line_price"]}),
        ("write", {"table": "sales.lines", "mode": "overwrite"}),
    )
    report = ok(run(lakes, *steps))
    assert not any(step["findings"] for step in report["steps"])
    assert ok(lakes.dispatch("pipeline.prepare", name="p"))["runs_in"] == "main"
    assert table_of(lakes, "sales.lines").to_pylist() == [
        {"no": "A-1", "line_sku": "tea", "line_qty": 2, "line_price": Decimal("19.90")},
        {"no": "A-1", "line_sku": "cup", "line_qty": None, "line_price": Decimal("4.05")},
        {"no": "A-2", "line_sku": None, "line_qty": None, "line_price": None},
    ]


def test_another_day_s_keys_are_refused_and_never_written_beside(lakes):
    """What a step after it names, and what a lake's table holds, has to be there."""
    steps = [("lake", {"table": "sales.bodies"}), FLAT, ("drop", {"columns": ["body"]})]
    write = ("write", {"table": "sales.flat"})
    put(lakes, '{"a": 1, "b": 2}')
    ok(run(lakes, *steps, write))
    put(lakes, '{"a": 3}')
    refused(run(lakes, *steps, write), "SCHEMA_MISMATCH")
    named = ("select", {"columns": ["day", "a", "b"]})
    error = refused(run(lakes, *steps, named, write), "INVALID_PARAMS")
    assert "column 3 of `columns` is none of its input's" in error.message
    assert table_of(lakes, "sales.flat").num_rows == 1


def test_with_keys_every_day_goes_into_one_table(lakes):
    """Whatever a day holds, a broken row and a key that nobody has seen too."""
    steps = [
        ("lake", {"table": "sales.bodies"}),
        ("json_flatten", {"column": "body", "keys": ["a", "o.b"]}),
        ("select", {"columns": ["day", "a", "o.b"]}),
        ("write", {"table": "sales.kept"}),
    ]
    for texts in (['{"a": 1, "o": {"b": 2}}'], ['{"new": 1}', "broken", '{"a": 3}'], ["[1]"]):
        put(lakes, *texts)
        run(lakes, *steps).raise_for_error()
    kept = [tuple(row.values()) for row in table_of(lakes, "sales.kept").to_pylist()]
    assert sorted(kept, key=str) == [
        (1, "1", "2"), (1, None, None), (1, None, None), (2, None, None), (3, "3", None),
    ]  # fmt: skip


def test_the_columns_of_keys_are_known_as_the_pipeline_is_saved(lakes):
    """So a slip in a later step is found there; without `keys` nobody knows them yet."""
    known = [("lake", {"table": "sales.bodies"}), ("select", {"columns": ["day", "body"]})]
    slip = ("select", {"columns": ["day", "nope"]})
    kept = ("json_flatten", {"column": "body", "keys": ["no"], "prefix": "o_"})
    good = ("select", {"columns": ["day", "o_no"]})
    PipelineDocument.from_dict(chain(*known, kept, good)).validate()
    with pytest.raises(HandlerError, match="column 2 of `columns` is none of its input's"):
        PipelineDocument.from_dict(chain(*known, kept, slip)).validate()
    PipelineDocument.from_dict(chain(*known, FLAT, slip)).validate()


def test_a_dry_run_finds_the_keys_of_the_first_rows(lakes):
    texts = ['{"a": 1}', "broken"] * 600
    put(lakes, *texts, '{"later": 1}')
    steps = (("lake", {"table": "sales.bodies"}), FLAT, ("look", {}))
    res = run(lakes, *steps, dry_run=True).raise_for_error()
    flat = res.report["steps"][1]
    assert list(flat["columns"]) == ["day", "body", "a"]
    (told,) = (warning for warning in res.warnings if warning.code == "TEXT_NOT_READ")
    assert "(seen with only the first 1,000 rows" in told.message
    assert flat["findings"] == [
        {"rule": 1, "type": "valid_json", "level": "warn", "violations": 500}
    ]
    full = run(lakes, *steps).raise_for_error().report["steps"][1]
    assert list(full["columns"]) == ["day", "body", "a", "later"]
    assert full["findings"][0]["violations"] == 600


def test_the_verdicts_of_a_json_step_are_the_rules_it_looked_for(lakes):
    put(lakes, "[1]", '{"a": 1, "a": 2}', '{"a": 3}')
    res = run(lakes, ("lake", {"table": "sales.bodies"}), FLAT, ("look", {}))
    kept = [
        (one["step"], one["type"], one["level"], one["passed"], one["violations"], one["sample"])
        for one in res.raise_for_error().report["verdicts"]
    ]
    assert kept == [
        ("s2", "valid_json", "warn", True, 0, []),
        ("s2", "json_object", "warn", False, 1, []),
        ("s2", "json_unique_keys", "warn", False, 1, []),
    ]


# -- many rows --------------------------------------------------------------------------------

MANY = 200_000


def many() -> pa.Table:
    """Rows of 20 keys, a few in each; the last keys are in the last rows alone. Some have a list,
    some a long number, and some are broken."""
    texts = []
    for n in range(MANY):
        held: dict[str, Any] = {f"k{n % 11:02}": n, "o": {f"x{n % 7}": n / 8, "y": f"t{n}"}}
        held["l"] = [n + i for i in range(n % 4)]
        if n > MANY - 4:
            held[f"z{MANY - n}"] = "late"
        text = json.dumps(held)
        if n % 5 == 0:
            text = f'{text[:-1]}, "long": {n}.000000000000000001}}'
        texts.append(text[: n % 20] if n % 1000 == 999 else text)
    return pa.table({"id": range(MANY), "body": texts})


@pytest.fixture(scope="module")
def rows_many() -> pa.Table:
    return many()


def by_hand(text: str) -> dict[str, str | None]:
    """What `json_flatten` of depth 2 gives for a text of `many`, read by Python's own reader."""
    try:
        held = json.loads(text, parse_float=str)
    except ValueError:
        return {}
    held |= {f"o.{key}": value for key, value in held.pop("o").items()}
    held["l"] = json.dumps(held["l"], separators=(",", ":"))
    return {key: str(value) for key, value in held.items()}


def test_many_rows_keep_their_order_and_their_columns_over_threads(lakes, rows_many):
    """The saved step and the direct function give the same, each time, whatever thread finds a
    key first; and it is what Python's own reader says."""
    Numbers.held = (rows_many,)
    flat = {"column": "body", "depth": 2}
    lines = {"column": "body", "path": "$.l"}
    with real_session(pipeline=PipelineConfig(threads=8)) as eight:
        found = []
        for op, args in (("json_flatten", flat), ("json_explode", lines)):
            direct = getattr(eight.pipeline, op)(rows_many, **args)
            run(eight, ("numbers", {"n": 1}), (op, args), ("look", {})).raise_for_error()
            assert direct.equals(Look.seen[-1].table)
            assert direct.equals(getattr(eight.pipeline, op)(rows_many, **args))
            found.append(direct)
    flat_rows, exploded = found
    by_row = [by_hand(text) for text in rows_many["body"].to_pylist()]
    names = sorted({key for row in by_row for key in row})
    assert flat_rows.column_names == ["id", "body", *names] and "z3" in names
    assert flat_rows["id"].to_pylist() == list(range(MANY))
    for name in names:
        assert flat_rows[name].to_pylist() == [row.get(name) for row in by_row], name
    lists = [json.loads(row.get("l", "[]")) or [None] for row in by_row]
    pairs = [(n, None if x is None else str(x)) for n, row in enumerate(lists) for x in row]
    kept = zip(exploded["id"].to_pylist(), exploded["body"].to_pylist(), strict=True)
    assert list(kept) == pairs


# -- what is said -----------------------------------------------------------------------------


def hinted(hint: str | None) -> str:
    """The query in a hint: from its first SELECT to its end."""
    found = re.search(r"SELECT .+(?=\.$)", str(hint))
    assert found is not None
    return found[0]


@pytest.mark.parametrize("column", ["body", "Đơn hàng"])
@pytest.mark.parametrize(
    ("texts", "broken"),
    [
        (['{"a": 1}', "{", None, "x"], [2, 4]),
        (['{"a": NaN}', '{"a": "NaN,]"}', '[1, "a", ]', "{"], [1, 3, 4]),
    ],
)
def test_the_query_a_warning_tells_of_shows_the_broken_rows(lakes, column, texts, broken):
    table = pa.table({"id": [1, 2, 3, 4], column: texts})
    Numbers.held = (table,)
    for step in (
        ("json_flatten", {"column": column}),
        ("json_explode", {"column": column, "path": "$.a"}),
    ):
        res = run(lakes, ("numbers", {"n": 1}), step).raise_for_error()
        query = hinted(next(w.hint for w in res.warnings if "no JSON" in w.message))
        assert lakes.pipeline.sql(table, query)["id"].to_pylist() == broken
        assert ("regexp" in query) == (3 in broken)  # no longer than these rows need


def test_the_query_a_refusal_tells_of_makes_rows_of_the_keys(lakes):
    """An object whose keys are values has no end of columns."""
    by_day = {f"2026-{n:05}": n for n in range(5000)}
    texts = [json.dumps(by_day), '{"2025-1": "x"}', "broken", None]
    table = pa.table({"id": [1, 2, 3, 4], "Body": texts})
    error = refusal(lambda: lakes.pipeline.json_flatten(table, column="Body"))
    assert error.code == "JSON_TOO_WIDE"
    got = lakes.pipeline.sql(table, hinted(error.hint))
    assert got.num_rows == 5001 and got.column_names == ["id", "Body", "key", "value"]
    assert "keys=[" in str(error.hint)


def test_two_keys_of_one_name_are_taken_in_two_steps(lakes):
    """As the refusal says."""
    table = pa.table({"id": [1], "body": ['{"a": 1, "A": 2}']})
    error = refusal(lambda: lakes.pipeline.json_flatten(table, column="body"))
    assert error.code == "DUPLICATE_COLUMNS" and 'keys=["a"]' in str(error.hint)
    assert "json_get" not in str(error.hint) and "`prefix`" in str(error.hint)
    once = lakes.pipeline.json_flatten(table, column="body", keys=["a"])
    twice = lakes.pipeline.json_flatten(once, column="body", keys=["A"], prefix="big_")
    assert twice.select(["a", "big_A"]).to_pylist() == [{"a": "1", "big_A": "2"}]


@pytest.mark.parametrize(
    "text",
    [
        '{"a": "' + SECRET,
        SECRET,
        '["' + SECRET + '"]',
        '{"a": "' + SECRET + '", "a": 1}',
        '{"' + SECRET + '": 1, "' + SECRET.lower() + '": 2, "' + SECRET.upper() + '": 3}',
        '{"a": {"' + SECRET + ' ": 1, "' + SECRET + '\\u0000": 2}}',
        '{"' + SECRET * 200 + '": 1}',
    ],
)
def test_a_value_in_the_json_is_said_nowhere(lakes, capfd, text):
    """Broken or refused, in run history, the log and what is printed; a key that is a column's
    name then is in the rows' columns, as any column."""
    table = pa.table({"id": [1], "body": [text]})
    for op, args in (
        ("json_flatten", {"column": "body", "depth": 2}),
        ("json_explode", {"column": "body", "path": "$.a"}),
    ):
        Numbers.held = (table,)
        res = run(lakes, ("numbers", {"n": 1}), (op, args))
        assert res.warnings or res.errors
        kept = [
            res.to_dict(),
            lakes.dispatch("runs.show", run_id=res.run_id).to_dict(),
            lakes.dispatch("runs.log", run_id=res.run_id).to_dict(),
        ]
        printed = capfd.readouterr()
        said = json.dumps(kept, default=str, ensure_ascii=False) + printed.out + printed.err
        assert SECRET.casefold() not in said.casefold()
