"""A condition that names no column, no variable and no lookup is refused before anything runs: it
is the same for each row. Mostly a column's name stands in it in quotes, which is a text: a `filter`
by `"Trạng thái" == 'open'` dropped every row without a word."""

from __future__ import annotations

import ast
import hashlib
import json
import re
import unicodedata
from typing import Any

import pyarrow as pa
import pytest

from toft.core.errors import HandlerError
from toft_pipeline.document import PipelineDocument

from .conftest import ok, refused
from .running import chain, lake_files, run, run_over
from .stepping import SECRET, all_refuse, pipeline_with, refusal, same
from .test_saved import edit, load, rows

ROWS = pa.table(
    {
        "Trạng thái": ["open", "paid", "open"],
        "Giá bán": [5.0, 1.0, 9.0],
        "Giá vốn": [2.0, 3.0, 9.0],
        "status": ["open", "paid", "open"],
        "amount": [1.0, 2.0, 4.0],
        "day": [1, 2, 3],
    }
)
SAYS = "a condition names no column, so it is the same for each row"
ALL = {"keys": []}
# each op with an expression, as `condition` stands in it
IN_A_STEP = {
    "filter": (lambda condition: ("filter", {"expr": condition}), "`expr`"),
    "slice": (lambda condition: ("slice", {"name": "cut", "where": condition}), "`where`"),
    "add": (lambda condition: ("add", {"columns": {"x": condition}}), "`columns`, `x`"),
    "map": (
        lambda condition: ("map", {"columns": {"x": f"case({condition}, amount, 0)"}}),
        "`columns`, `x`",
    ),
    "group_by": (
        lambda condition: ("group_by", ALL | {"agg": {"x": f"sum(case({condition}, amount, 0))"}}),
        "`agg`, `x`",
    ),
    "pivot": (
        lambda condition: (
            "pivot",
            {
                "on": "status",
                "values": ["open", "paid"],
                "agg": f"sum(case({condition}, amount, 0))",
            },
        ),
        "`agg`",
    ),
    "window": (
        lambda condition: (
            "window",
            {"order_by": ["day"], "outputs": {"x": f"cumsum(case({condition}, amount, 0))"}},
        ),
        "`outputs`, `x`",
    ),
    "check": (
        lambda condition: ("check", {"rules": [{"type": "expect", "expr": condition}]}),
        "rule 1 (expect)",
    ),
}


def refuses(s: Any, where: str, condition: str) -> str:
    """The hint of the refusal of `condition` in the step `where`: of the direct function, as a
    pipeline is saved and in a run."""
    step, place = IN_A_STEP[where]
    op, args = step(condition)
    direct = refusal(lambda: getattr(s.pipeline, op)(ROWS, **args))
    if op == "slice":  # no step after it takes its rows, as `all_refuse` has one do
        saved = refusal(lambda: pipeline_with([ROWS], op, args).validate())
        assert direct.message == f"pipeline.slice: {place}: {SAYS}"
        assert direct.code == "INVALID_PARAMS" and saved.code == "INVALID_PIPELINE"
        assert saved.message == f"step `it` (slice): {place}: {SAYS}"
        assert saved.hint == f"In step `it` (slice): {direct.hint}"
    else:
        assert all_refuse(s, ROWS, op, **args) == f"{place}: {SAYS}"
    return str(direct.hint)


def hint_for(s: Any, condition: str, table: pa.Table = ROWS) -> str:
    return str(refusal(lambda: s.pipeline.filter(table, condition)).hint)


def renames_in(hint: str) -> dict[str, str]:
    """The line the hint gives, as Python reads it."""
    line = re.search(r"rename\(columns=(\{.*?\})\)", hint)
    assert line, hint
    return ast.literal_eval(line[1])


@pytest.mark.parametrize("where", IN_A_STEP)
def test_a_column_in_quotes_is_refused_in_each_step_and_the_hint_s_line_works(lakes, where):
    hint = refuses(lakes, where, "\"Trạng thái\" == 'open'")
    renames = renames_in(hint)
    assert renames == {"Trạng thái": "trang_thai"} and "write trang_thai without quotes" in hint
    op, args = IN_A_STEP[where][0]("trang_thai == 'open'")
    renamed = lakes.pipeline.rename(ROWS, columns=renames)
    assert getattr(lakes.pipeline, op)(renamed, **args) is not None


def test_the_filter_and_the_sum_give_what_was_asked_for_then(lakes):
    renamed = same(lakes, ROWS, "rename", columns={"Trạng thái": "trang_thai"})
    kept = same(lakes, renamed, "filter", expr="trang_thai == 'open'")
    assert kept["day"].to_pylist() == [1, 3]
    open_ = {"x": "sum(case(trang_thai == 'open', amount, 0))"}
    assert same(lakes, renamed, "group_by", keys=[], agg=open_)["x"].to_pylist() == [5.0]


def test_a_name_that_an_expression_can_write_is_written_without_quotes(lakes):
    for condition in ("\"status\" == 'open'", "'STATUS' != 'open'", 'is_null("status")'):
        hint = hint_for(lakes, condition)
        assert hint == "In quotes it is a text: write status without quotes."


def test_each_column_in_quotes_is_in_the_hint(lakes):
    """One of the two left in quotes would be compared with the other, as a text."""
    hint = hint_for(lakes, '"Giá bán" > "Giá vốn"')
    renames = renames_in(hint)
    assert renames == {"Giá bán": "gia_ban", "Giá vốn": "gia_von"}
    assert "write gia_ban and gia_von without quotes" in hint
    renamed = lakes.pipeline.rename(ROWS, columns=renames)
    assert lakes.pipeline.filter(renamed, "gia_ban > gia_von")["day"].to_pylist() == [1]
    hint = hint_for(lakes, 'case("Giá bán" > 1, 1, 0) == 1 and is_null("amount")')
    assert renames_in(hint) == {"Giá bán": "gia_ban"}
    assert "write gia_ban and amount without quotes" in hint
    alike = pa.table({"Giá bán": [1], "Gia ban": [2]})
    assert renames_in(hint_for(lakes, '"Giá bán" > "Gia ban"', alike)) == {
        "Giá bán": "gia_ban",
        "Gia ban": "gia_ban_2",
    }


def test_a_heading_is_found_however_its_letters_are_put_together(lakes):
    """`ạ` is one character or two, as the keyboard or the program that wrote the file has it."""
    apart = unicodedata.normalize("NFD", "Trạng thái")
    assert apart != "Trạng thái"
    table = pa.table({apart: ["open"]})
    renames = renames_in(hint_for(lakes, "\"Trạng thái\" == 'open'", table))
    assert renames == {apart: "trang_thai"}
    assert lakes.pipeline.rename(table, columns=renames).column_names == ["trang_thai"]


def test_a_word_of_the_language_is_taken_for_no_column(lakes):
    """There is a column `day`, and `'day'` is a unit here."""
    hint = hint_for(lakes, "date_diff('day', \"Giá bán\", '2026-01-01') > 3")
    assert renames_in(hint) == {"Giá bán": "gia_ban"} and "write gia_ban without" in hint


@pytest.mark.parametrize(
    "condition",
    [
        "1 == 1",
        "'a' == 'b'",
        "\"no such column\" == 'open'",
        "'open' in ('open', 'paid')",
        "None == None",
        "between(1, 0, 2)",
        "contains('open', 'x')",
        "not ('a' == 'b')",
        "amount > 0 and 'a' == 'b'",
        "amount > 0 or 1",
        "case(1, amount, 0) > 0",
    ],
)
def test_so_is_one_of_constants_that_no_column_is_called_as(lakes, condition):
    for where in ("filter", "add", "check"):
        hint = refuses(lakes, where, condition)
        assert "Name a column" in hint and "status == 'open'" in hint
        assert 'rename(columns={"Unit price": "unit_price"})' in hint


@pytest.mark.parametrize("condition", ["1", "None", "'true'", "length('a')", '"Trạng thái"'])
def test_a_filter_by_a_constant_is_refused_and_a_column_of_it_is_not(lakes, condition):
    for where in ("filter", "slice", "check"):
        refuses(lakes, where, condition)
    got = same(lakes, ROWS, "add", columns={"x": condition})
    assert len(set(got["x"].to_pylist())) == 1


def test_a_constant_stays_a_value(lakes):
    given = {
        "a": "'VND'",
        "b": "1",
        "c": "case(status == 'open', 'yes', 'no')",
        "d": "coalesce(None, 'status')",
        "e": "status == 'amount'",  # a column is named, and a value may be called as another is
    }
    got = same(lakes, ROWS, "add", columns=given).slice(0, 1).to_pylist()[0]
    assert [got[name] for name in given] == ["VND", 1, "yes", "status", False]


def test_a_comparison_with_a_variable_or_a_lookup_stays_a_switch(lakes):
    """It is the same for each row, and another in the next run. The text beside it may well be a
    column's name: the variable says which one is asked for."""
    ok(lakes.dispatch("lookups.set", name="mode", data="full"))
    lake = ("lake", {"table": "sales.orders"})
    for expr, by, count in (
        (":by == 'amount'", "amount", 6),
        (":by == 'amount'", "id", 0),
        ("'amount' in :names and amount > 1", "id", 4),
        ("case(:by == 'amount', amount, id * 0) > 1", "amount", 4),
        ("case(:by == 'amount', amount, id * 0) > 1", "id", 0),
        ("lookup('mode') == 'full' or amount > 100", "id", 6),
    ):
        given = {"by": by, "names": ["amount"]}
        res = ok(run(lakes, lake, ("filter", {"expr": expr}), vars=given))
        assert res["steps"][1]["rows"] == count


def test_it_is_refused_before_the_columns_are_known_and_repeats_no_value(lakes):
    """A lake's columns are known once it is read: the pipeline is refused as it is saved."""
    lake = {"id": "rows", "op": "lake", "args": {"table": "sales.orders"}, "inputs": []}
    for where in IN_A_STEP:
        step, place = IN_A_STEP[where]
        op, args = step(f"'{SECRET}' == 'open'")
        it = {"id": "it", "op": op, "args": args, "inputs": ["rows"]}
        error = refusal(lambda it=it: PipelineDocument.from_dict(chain(lake, it)).validate())
        assert error.code == "INVALID_PIPELINE"
        assert error.message == f"step `it` ({op}): {place}: {SAYS}"
        assert "Name a column" in str(error.hint) and SECRET not in str(error.hint)
    error = refusal(lambda: run_over(lakes, ROWS, ("filter", {"expr": f"'{SECRET}' == 1"})))
    assert isinstance(error, HandlerError) and SECRET not in f"{error.message} {error.hint}"


def test_a_slice_of_a_lake_table_is_refused_too(lakes):
    args = {"name": "cut", "from_": "sales.orders", "where": "\"amount\" == 'x'"}
    step = {"id": "it", "op": "slice", "args": args, "inputs": []}
    error = refusal(lambda: PipelineDocument.from_dict(chain(step)).validate())
    assert error.message == f"step `it` (slice): `where`: {SAYS}"


def test_a_pipeline_saved_before_opens_and_says_so_and_is_refused_as_it_runs(lakes):
    """An older toft saved it, and its filter kept no row."""
    steps = (("lake", {"table": "sales.orders"}), ("filter", {"expr": "amount > 1"}))
    ok(lakes.dispatch("pipeline.save", document=chain(*steps, ("write", {"table": "sales.big"}))))
    ((text,),) = rows("SELECT document FROM revisions")
    older = text.replace("amount > 1", json.dumps("\"amount\" == 'open'")[1:-1])
    assert older != text
    edit("UPDATE revisions SET document = ?", older)
    edit("UPDATE revisions SET sha256 = ?", hashlib.sha256(older.encode()).hexdigest())
    opened = load(lakes, "p")
    (warning,) = opened.warnings
    assert opened.ok and warning.code == "INVALID_PIPELINE" and SAYS in warning.message
    before = lake_files(lakes)
    ran = lakes.dispatch("pipeline.run", name="p")
    assert SAYS in refused(ran, "INVALID_PIPELINE").message and lake_files(lakes) == before
