"""Facade results: `Item` (one record) and `Rows` (a list of records), as a notebook shows
them, as Arrow and as pandas."""

from __future__ import annotations

import sys
import types

import pyarrow as pa
import pytest

from toft.api import Item, Rows, wrap
from toft.contracts import ExecutionResult, Status
from toft.core.errors import ErrorCategory, HandlerError


def result(report: dict) -> ExecutionResult:
    return ExecutionResult(run_id="R1", operation="x.y", status=Status.SUCCESS, report=report)


def test_a_report_of_one_list_of_records_is_rows_anything_else_an_item():
    rows = wrap(result({"tenants": [{"name": "acme"}, {"name": "beta"}]}))
    assert isinstance(rows, Rows) and [r["name"] for r in rows] == ["acme", "beta"]
    assert rows.result.run_id == "R1"
    item = wrap(result({"name": "acme", "status": "active"}))
    assert isinstance(item, Item) and item.result.run_id == "R1"
    assert isinstance(wrap(result({"tenants": [], "note": "x"})), Item)  # two keys
    assert isinstance(wrap(result({"names": ["a", "b"]})), Item)  # names, not records
    assert isinstance(wrap(result({"tenants": []})), Rows)  # no records is still a table


def test_rows_show_as_an_html_table_that_escapes_every_value():
    rows = Rows([{"name": "<script>alert(1)</script>", "n": i} for i in range(60)])
    html = rows._repr_html_()
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html and "<script>" not in html
    assert html.count("<tr>") == 51 and "10 more rows" in html  # the header and 50 rows
    assert "(no rows)" in Rows([])._repr_html_()


def test_an_item_shows_as_an_html_table_that_escapes_keys_and_values():
    item = Item({"<b>key</b>": "<script>x</script>", "n": None})
    html = item._repr_html_()
    assert "&lt;script&gt;" in html and "<script>" not in html
    assert "&lt;b&gt;key&lt;/b&gt;" in html and "<b>" not in html


def test_an_item_s_lists_of_records_show_as_tables_of_their_own():
    nodes = [{"id": f"<n{i}>", "type": "report"} for i in range(60)]
    item = Item({"note": "x", "nodes": nodes, "links": [{"id": "l1"}], "empty": []})
    html = item._repr_html_()
    assert html.count("<table>") == 3  # the key and value table, then nodes and links
    assert "<p>nodes</p>" in html and "<p>links</p>" in html and "10 more rows" in html
    assert "&lt;n0&gt;" in html and "<n0>" not in html
    assert "<td>empty</td>" in html  # an empty list stays a value
    only = Item({"nodes": nodes[:1]})._repr_html_()
    assert only.count("<table>") == 1 and "<p>nodes</p>" in only


def test_an_item_is_a_read_only_mapping_whose_keys_are_attributes():
    item = Item({"name": "acme", "items": 3})
    assert (
        item.name == "acme"
        and item["name"] == "acme"
        and dict(item)
        == {
            "name": "acme",
            "items": 3,
        }
    )
    assert item["items"] == 3  # a mapping method's name is reached by key
    assert "name" in dir(item)
    with pytest.raises(AttributeError, match="fields: name, items"):
        item.nmae  # noqa: B018
    with pytest.raises(TypeError):
        item["name"] = "beta"  # type: ignore[index]
    assert repr(item) == "name: acme\nitems: 3"
    assert repr(Item({})) == "(empty)"


def test_rows_are_a_sequence_of_records_with_a_plain_table():
    rows = Rows([{"a": 1, "b": "x"}, {"a": 2, "b": None}])
    assert len(rows) == 2 and rows[1] == {"a": 2, "b": None}
    assert isinstance(rows[:1], Rows) and len(rows[:1]) == 1
    assert repr(rows) == "a  b\n1  x\n2  -"
    assert repr(Rows([])) == "(no rows)"


def test_plain_cells_show_control_characters_as_escapes():
    rows = Rows([{"v": "a\nb\x1b[31mc"}])
    assert "a\\nb\\x1b[31mc" in repr(rows) and "\x1b" not in repr(rows)


def test_rows_turn_into_arrow():
    table = Rows([{"a": 1, "b": "x"}, {"a": 2, "b": "y"}]).to_arrow()
    assert isinstance(table, pa.Table) and table.num_rows == 2
    assert table.column("b").to_pylist() == ["x", "y"]


def test_rows_turn_into_pandas_when_it_is_installed(monkeypatch):
    made = []
    fake = types.ModuleType("pandas")
    fake.DataFrame = lambda rows: made.append(rows) or "a frame"  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "pandas", fake)
    assert Rows([{"a": 1}]).to_pandas() == "a frame" and made == [[{"a": 1}]]


def test_without_pandas_to_pandas_says_how_to_install_it(monkeypatch):
    monkeypatch.setitem(sys.modules, "pandas", None)  # import pandas fails
    with pytest.raises(HandlerError) as e:
        Rows([{"a": 1}]).to_pandas()
    assert e.value.code == "NOT_INSTALLED" and e.value.category is ErrorCategory.UNSUPPORTED
    assert "pip install pandas" in e.value.hint and "to_arrow()" in e.value.hint


def test_an_item_turns_into_one_row_of_arrow():
    table = Item({"name": "acme", "n": 1}).to_arrow()
    assert table.to_pylist() == [{"name": "acme", "n": 1}]
