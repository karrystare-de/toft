"""A step that fails on a row's value says which arg it was and never the value: not in the result,
in what run history keeps, in the log, or in what the process prints."""

from __future__ import annotations

import json
from typing import Any

import pyarrow as pa
import pytest

from .running import Numbers, run
from .stepping import SECRET

ROWS = pa.table({"note": ["1", SECRET, SECRET], "n": [1, 2, 3]})
TABLE = pa.table({"note": ["1", SECRET, SECRET], "name": ["one", "two", "three"]})

TOO_MUCH, BY_ZERO = "sum(n * 3000000000000000000)", "cummax(length(note) / (n - 2))"


@pytest.mark.parametrize(
    ("op", "args", "inputs", "code"),
    [
        ("lookup", {"column": "note", "mapping": {"1": "one"}}, 1, "LOOKUP_MISSING"),
        ("lookup", {"column": "note", "value": "name"}, 2, "LOOKUP_KEY_TWICE"),
        ("cast", {"columns": {"note": "date"}}, 1, "CAST_FAILED"),
        ("map", {"columns": {"x": "cast(note, 'integer') + 1"}}, 1, "SQL_ERROR"),
        ("map", {"columns": {"x": "length(note) / (n - 2)"}}, 1, "DIVISION_BY_ZERO"),
        ("map", {"columns": {"x": "json_get(note, '$.a')"}}, 1, "JSON_INVALID"),
        ("filter", {"expr": "parse_json(note) != '1'"}, 1, "JSON_INVALID"),
        ("filter", {"expr": "cast(note, 'double') > 1"}, 1, "SQL_ERROR"),
        ("group_by", {"keys": [], "agg": {"x": "sum(cast(note, 'bigint'))"}}, 1, "SQL_ERROR"),
        ("group_by", {"keys": [], "agg": {"x": TOO_MUCH}}, 1, "NUMBER_OVERFLOW"),
        ("pivot", {"on": "note", "values": ["1"], "agg": "sum(n)"}, 1, "VALUE_NOT_LISTED"),
        ("window", {"order_by": ["n"], "outputs": {"x": BY_ZERO}}, 1, "DIVISION_BY_ZERO"),
        ("sql", {"query": "select note::int as a from input"}, 1, "SQL_ERROR"),
        ("sql", {"query": "select error(note) as a from input"}, 1, "SQL_ERROR"),
        ("sql", {"query": "select * from (pivot input on note using sum(n))"}, 1, "READ_ONLY_SQL"),
    ],
)
def test_a_value_a_step_fails_on_is_nowhere(lakes, capfd, op, args, inputs, code):
    Numbers.held = (ROWS, TABLE)
    sources = [
        {"id": f"t{n}", "op": "numbers", "args": {"n": n}, "inputs": []}
        for n in range(1, inputs + 1)
    ]
    step: dict[str, Any] = {"id": "it", "op": op, "args": args}
    step["inputs"] = [source["id"] for source in sources]
    res = run(lakes, *sources, step)
    assert [error.code for error in res.errors] == [code]
    assert res.errors[0].message.startswith(f"step `it` ({op}): ") and res.errors[0].hint
    kept = [
        res.to_dict(),
        lakes.dispatch("runs.show", run_id=res.run_id).to_dict(),
        lakes.dispatch("runs.log", run_id=res.run_id).to_dict(),
    ]
    printed = capfd.readouterr()
    assert SECRET not in json.dumps(kept, default=str) + printed.out + printed.err
