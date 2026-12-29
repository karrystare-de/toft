"""Facade results: `Item` (one record) and `Rows` (a list of records), as a notebook shows
them, as Arrow and as pandas."""

from __future__ import annotations

import sys
import types
from datetime import timedelta
from decimal import Decimal

import pyarrow as pa
import pytest

from toft.api import Item, Rows, wrap
from toft.api.rows import is_records, table_text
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


GRAPH = {
    "nodes": {"id": str, "kind": str, "depth": int},
    "links": {"id": str, "weight": float, "drawn": bool},
}


def test_an_item_s_declared_tables_are_rows_of_their_own():
    nodes = [{"id": f"<n{i}>", "kind": None, "depth": i} for i in range(60)]
    item = wrap(result({"nodes": nodes, "links": [], "note": "x"}), GRAPH)
    assert isinstance(item, Item) and isinstance(item.nodes, Rows) and isinstance(item.links, Rows)
    assert item.nodes.result is item.result and item["nodes"][0]["id"] == "<n0>"
    html = item._repr_html_()
    assert html.count("<table>") == 2  # the key and value table, then nodes; links is empty
    assert "<p>nodes</p>" in html and "<p>links</p>" in html and "10 more rows" in html
    assert "&lt;n0&gt;" in html and "<n0>" not in html
    assert isinstance(wrap(result({"nodes": nodes, "x": 1})).nodes, list)  # undeclared: as given


def test_a_declared_table_has_typed_columns_even_empty_or_all_none():
    item = wrap(result({"nodes": [{"id": "a", "kind": None, "depth": 1}], "links": []}), GRAPH)
    nodes = item.nodes.to_arrow()
    assert nodes.schema == pa.schema(
        [("id", pa.string()), ("kind", pa.string()), ("depth", pa.int64())]
    )
    links = item.links.to_arrow()
    assert links.num_rows == 0
    assert links.schema == pa.schema(
        [("id", pa.string()), ("weight", pa.float64()), ("drawn", pa.bool_())]
    )
    assert item.links[:1].to_arrow().schema == links.schema  # a slice keeps its columns
    one = wrap(result({"nodes": []}), {"nodes": GRAPH["nodes"]})
    assert isinstance(one, Rows) and one.to_arrow().num_columns == 3


def test_an_item_holding_one_table_names_it():
    item = wrap(result({"level": "acme", "nodes": []}), {"nodes": GRAPH["nodes"]})
    with pytest.raises(HandlerError, match="holds a table, which is more than a row") as caught:
        item.to_arrow()
    assert "Take one table: .nodes.to_arrow() (" in (caught.value.hint or "")


def test_a_table_named_as_a_mapping_s_method_is_named_as_it_is_reached():
    """`runtimes gc` gives `items`: `.items` is what each mapping has, and no table."""
    item = wrap(result({"items": [{"id": "a"}], "kept": 1}), {"items": {"id": str}})
    with pytest.raises(HandlerError) as caught:
        item.to_arrow()
    assert 'Take one table: ["items"].to_arrow() (' in (caught.value.hint or "")
    assert item["items"].to_arrow().to_pylist() == [{"id": "a"}]


def test_an_item_holding_tables_names_them_instead_of_one_arrow_row():
    item = wrap(result({"nodes": [], "links": []}), GRAPH)
    for convert in (item.to_arrow, item.to_pandas):
        with pytest.raises(HandlerError) as caught:
            convert()
        assert caught.value.code == "RESULT_HAS_TABLES"
        assert "holds 2 tables" in caught.value.message
        assert ".nodes.to_arrow()" in (caught.value.hint or "") and ".links" in caught.value.hint


def test_a_list_of_records_is_a_list_or_tuple_of_mappings_and_nothing_else():
    assert is_records([{"a": 1}, {"a": 2}]) and is_records(({"a": 1},)) and is_records([])
    for value in ([{"a": 1}, 2], [1], "ab", {"a": 1}, None, [[("a", 1)]]):
        assert not is_records(value), value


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
    with pytest.raises(
        AttributeError, match=r"no field 'nmae'\. Did you mean `name`\? Fields: items, name\."
    ):
        item.nmae  # noqa: B018
    with pytest.raises(TypeError):
        item["name"] = "beta"  # type: ignore[index]
    assert repr(item) == "name: acme\nitems: 3"
    assert repr(Item({})) == "(empty)"


def test_an_item_s_text_of_several_lines_shows_as_lines():
    """A pipeline's graph, or a log: a line each, and no control character gets through."""
    item = Item({"name": "p", "graph": "s1 <lake>\n  s2 \x1b[31mwrite", "rev": 1})
    assert repr(item) == "name: p\ngraph:\n  s1 <lake>\n    s2 \\x1b[31mwrite\nrev: 1"
    html = item._repr_html_()
    assert "<p>graph</p>\n<pre>s1 &lt;lake&gt;\n  s2 \\x1b[31mwrite</pre>" in html
    assert html.count("<tr>") == 3 and html.index("rev") < html.index("graph")
    assert html_of(Item({"log": "a\nb"})) == "<p>log</p>\n<pre>a\nb</pre>"


def html_of(item: Item) -> str:
    return item._repr_html_()


def test_rows_are_a_sequence_of_records_with_a_plain_table():
    rows = Rows([{"a": 1, "b": "x"}, {"a": 2, "b": None}])
    assert len(rows) == 2 and rows[1] == {"a": 2, "b": None}
    assert isinstance(rows[:1], Rows) and len(rows[:1]) == 1
    assert repr(rows) == "a  b\n1  x\n2  -"
    assert repr(Rows([])) == "(no rows)"


def test_plain_cells_show_control_characters_as_escapes():
    rows = Rows([{"v": "a\nb\x1b[31mc"}])
    assert "a\\nb\\x1b[31mc" in repr(rows) and "\x1b" not in repr(rows)


def test_a_length_of_time_shows_in_words_as_the_console_has_it():
    interval = pa.MonthDayNano((1, 2, 0))
    table = pa.table({"i": pa.array([interval]), "d": [timedelta(days=-1)], "l": [[interval]]})
    assert table_text(table).splitlines()[1].split("  ") == [
        "1 month 2 days", "-1 day", '["1 month 2 days"]',
    ]  # fmt: skip
    assert "<td>1 month 2 days</td><td>-1 day</td>" in Rows(table.to_pylist())._repr_html_()


def test_a_decimal_shows_with_its_digits():
    """An Oracle NUMBER has ten places here: each 0 of one was `0E-10`."""
    zero = Decimal("0E-10")
    table = pa.table({"n": pa.array([zero], pa.decimal128(38, 10)), "l": [[zero]]})
    row = table_text(table).splitlines()[1]
    assert row.split() == ["0.0000000000", '["0.0000000000"]']
    assert "<td>0.0000000000</td>" in Rows(table.to_pylist())._repr_html_()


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


def test_a_declared_list_column_is_a_list_of_strings_in_arrow():
    declared = {"runtimes": {"name": str, "features": list}}
    rows = wrap(
        result({"runtimes": [{"name": "dev", "features": ["db[oracle]", "dataset"]}]}), declared
    )
    table = rows.to_arrow()
    assert table.schema == pa.schema([("name", pa.string()), ("features", pa.list_(pa.string()))])
    assert table.column("features").to_pylist() == [["db[oracle]", "dataset"]]
    empty = wrap(result({"runtimes": []}), declared).to_arrow()
    assert empty.schema == table.schema and empty.num_rows == 0


def test_a_declared_dict_column_is_compact_json_text_in_arrow():
    """A record keyed by columns a call names (a reconcile's `key`, `{"id": 7}`) has no fixed
    fields to type: Arrow holds it as text, and the rows still show it as given."""
    declared = {"mismatches": {"key": dict, "column": str}}
    rows = wrap(
        result({"mismatches": [{"key": {"id": 7, "region": "EU"}, "column": "x"}]}), declared
    )
    table = rows.to_arrow()
    assert table.schema == pa.schema([("key", pa.string()), ("column", pa.string())])
    assert table.column("key").to_pylist() == ['{"id":7,"region":"EU"}']
    assert rows[0]["key"] == {"id": 7, "region": "EU"}
    empty = wrap(result({"mismatches": []}), declared).to_arrow()
    assert empty.schema == table.schema and empty.num_rows == 0


def test_a_list_of_records_in_a_dict_column_is_json_text_in_arrow_too():
    """A `list` column is one of text, which a run's steps are not."""
    declared = {"runs": {"id": str, "steps": dict}}
    given = {"runs": [{"id": "r1", "steps": [{"id": "s1", "rows": 3}]}, {"id": "r2", "steps": []}]}
    runs = wrap(result(given), declared)
    assert runs.to_arrow().column("steps").to_pylist() == ['[{"id":"s1","rows":3}]', "[]"]
    assert runs[0]["steps"] == [{"id": "s1", "rows": 3}]


def test_a_plain_table_cuts_a_snippet_around_its_hit():
    """At its beginning the reader saw which document, and not what it says."""
    text = (
        "handover - 14:36 reviewed Bo's change of the backfill - 10:52 Mr **Ito** (Finance) asked"
    )
    shown = repr(Rows([{"title": "2026-12-22", "snippet": text, "description": text}]))
    row = shown.splitlines()[1]
    assert "…fill - 10:52 Mr **Ito** (Finance) asked" in row
    assert "handover - 14:36 reviewed Bo's change o…" in row  # a text that is no snippet
    none = repr(Rows([{"snippet": None}, {"snippet": ""}, {"snippet": "no mark " * 9}]))
    assert none.splitlines()[1:] == ["-", "", ("no mark " * 9)[:39] + "…"]


def test_what_a_snippet_holds_never_hides_its_hit_as_it_is_escaped():
    text = "\u200b" * 30 + " **Ito** " + "\u200b" * 30
    assert "**Ito**" in repr(Rows([{"snippet": text}]))


@pytest.mark.parametrize("before", range(12))
def test_a_snippet_is_never_cut_within_what_an_escape_writes_out(before):
    """A joiner (of a family, say) is written out as `\\u200d`: a cell began with `200d` alone."""
    family = "\U0001f469\u200d\U0001f469\u200d\U0001f466"
    text = f"{family * 3}{'a' * before} **zebra** {family * 3}{'a' * before}"
    cell = repr(Rows([{"snippet": text}])).splitlines()[1]
    assert "**zebra**" in cell and len(cell) <= 40
    left = cell.replace("\\u200d", "")
    assert not set(left) - set(f"{family}a…*zebra "), cell


def test_a_fetched_column_called_snippet_is_a_column():
    text = "a" * 60 + " **b** c"
    assert table_text(pa.table({"snippet": [text]})).splitlines()[1] == "a" * 39 + "…"
