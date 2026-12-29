"""XML steps in whole pipelines: orders in XML to a lake's table with no worker, what a step says of
its documents, what it needs installed, that it holds little of what it reads and stops when it is
told to, and no value of a row anywhere but in the rows."""

from __future__ import annotations

import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from toft.session import Session
from toft.testing import ctrl_c
from toft_pipeline.types.xml import reader

from .conftest import ok, refused
from .running import Look, Numbers, run, run_over
from .stepping import SECRET, refusal
from .test_runner_failures import nothing_left
from .test_steps_xml import LAUGHS, ORDER, docs, nested

pytestmark = pytest.mark.filterwarnings("ignore:TEXT_NOT_READ", "ignore:TEXT_READ_IN_PART")

BODIES = ("lake", {"table": "sales.bodies"})
TOTAL = ("xml_get", {"column": "body", "path": "/order/total", "out": "total"})
LINES = (
    "xml_explode",
    {"column": "body", "path": "//line", "fields": {"sku": "sku", "price": "price", "n": "@n"}},
)


@pytest.fixture(autouse=True)
def nothing_held() -> Iterator[None]:
    yield
    Numbers.held = ()


def put(s: Session, *texts: str | None) -> None:
    ok(s.dispatch("dataset.write", docs(*texts), table="sales.bodies", mode="overwrite"))


def table_of(s: Session, name: str) -> pa.Table:
    return s.dispatch("dataset.fetch_all", table=name).raise_for_error().value


def test_orders_in_xml_become_a_lake_s_table(lakes):
    """In main: the session `lakes` can start no runtime, and the pipeline needs none."""
    put(lakes, ORDER, '<order no="A-2"><total>0</total></order>', "broken")
    steps = (
        BODIES,
        ("xml_get", {"column": "body", "path": "/order/@no", "out": "no"}),
        TOTAL,
        LINES,
        ("cast", {"columns": {"n": "integer", "price": "decimal(12, 2)"}}),
        ("select", {"columns": ["no", "n", "sku", "price"]}),
        ("write", {"table": "sales.lines", "mode": "overwrite"}),
    )
    report = run(lakes, *steps).raise_for_error().report
    assert ok(lakes.dispatch("pipeline.prepare", name="p"))["runs_in"] == "main"
    assert [(step["op"], step["rows"]) for step in report["steps"]][1:4] == [
        ("xml_get", 3),
        ("xml_get", 3),
        ("xml_explode", 4),
    ]
    assert all(step["seconds"] > 0 for step in report["steps"])
    assert table_of(lakes, "sales.lines").to_pylist() == [
        {"no": "A-1", "n": 1, "sku": "tea", "price": Decimal("19.90")},
        {"no": "A-1", "n": 2, "sku": "cup", "price": Decimal("4.05")},
        {"no": "A-2", "n": None, "sku": None, "price": None},
        {"no": None, "n": None, "sku": None, "price": None},
    ]


def test_what_a_step_says_of_its_documents_is_in_its_findings(lakes):
    put(lakes, ORDER, "broken", None, LAUGHS, nested(300), ORDER, "<other/>", "")
    res = run(lakes, BODIES, TOTAL, LINES, ("look", {})).raise_for_error()
    get, explode = res.report["steps"][1:3]
    rules = [("valid_xml", 2), ("safe_xml", 1), ("xml_size", 1)]
    assert (
        get["findings"]
        == explode["findings"]
        == [
            {"rule": n, "type": rule, "level": "warn", "violations": rows}
            for n, (rule, rows) in enumerate(rules, 1)
        ]
    )
    of_step = {
        step: [
            (v["type"], v["passed"], v["violations"], v["sample"])
            for v in res.report["verdicts"]
            if v["step"] == step
        ]
        for step in ("s2", "s3")
    }
    held = [(rule, False, rows, []) for rule, rows in rules]
    rest = [("xml_path", True, 0, []), ("xml_one_value", True, 0, [])]
    assert of_step == {"s2": held + rest, "s3": [*held, *rest, ("xml_fields", True, 0, [])]}
    told = [w.message for w in res.warnings if w.code == "TEXT_NOT_READ"]
    assert told[0] == "step `s2` (xml_get): 2 rows with text that is no XML: null for each"
    assert (
        told[3]
        == "step `s3` (xml_explode): 2 rows with text that is no XML: each stays, with nulls"
    )


def test_a_dry_run_says_what_it_saw_of_the_first_rows(lakes):
    put(lakes, *(["<order><total>1</total></order>", "broken"] * 600))
    res = run(lakes, BODIES, TOTAL, ("look", {}), dry_run=True).raise_for_error()
    (told,) = (w.message for w in res.warnings if w.code == "TEXT_NOT_READ")
    assert "500 rows with text that is no XML" in told
    assert "(seen with only the first 1,000 rows" in told
    assert [row["total"] for row in res.report["samples"]["s2"]] == ["1", None, "1", None, "1"]


def test_a_text_that_was_read_is_said_under_another_code(lakes):
    """So who waits for documents that are broken is not told of those that have two of a kind."""
    put(lakes, *(["<order><total>1</total><total>2</total></order>", "<other/>"] * 600))
    for path, words in (
        ("/order/total", "500 rows with more than one at `path`"),
        ("/order/sum", "1,000 rows with XML, and none has anything at `path`"),
    ):
        step = (TOTAL[0], TOTAL[1] | {"path": path})
        res = run(lakes, BODIES, step, ("look", {}), dry_run=True).raise_for_error()
        (told,) = (w for w in res.warnings if w.code.startswith("TEXT_"))
        assert told.code == "TEXT_READ_IN_PART" and words in told.message
        assert "(seen with only the first 1,000 rows" in told.message


def test_the_rows_a_warning_tells_of_are_found_as_it_says(lakes):
    table = docs(ORDER, "broken", None)
    made = lakes.pipeline.xml_get(table, column="body", path="/order/total", out="total")
    rest = lakes.pipeline.filter(made, "is_null(total) and not is_null(body)")
    assert rest["day"].to_pylist() == [2]
    trimmed = lakes.pipeline.trim(docs(f"\n {ORDER}"), columns=["body"])
    made = lakes.pipeline.xml_get(trimmed, column="body", path="/order/total", out="total")
    assert made["total"].to_pylist() == ["43.85"]


def test_bytes_are_made_text_as_the_hint_says(lakes):
    Numbers.held = (pa.table({"id": [1, 2], "body": [ORDER.encode(), b"<order/>"]}),)
    decode = ("sql", {"query": "SELECT * REPLACE (decode(body) AS body) FROM input"})
    seen: list[list[Any]] = []

    def look(folder: Path) -> None:
        seen.append(pq.read_table(folder / "s3.parquet")["total"].to_pylist())

    Look.act = look
    ok(run(lakes, ("numbers", {"n": 1}), decode, TOTAL, ("look", {})))
    assert seen == [["43.85", None]]
    error = refused(run(lakes, ("numbers", {"n": 1}), TOTAL, ("look", {})), "INVALID_PARAMS")
    assert "decode(body)" in error.hint


# -- what it needs installed ----------------------------------------------------------------------


def test_without_defusedxml_the_step_fails_and_says_how_to_get_it(lakes, monkeypatch):
    monkeypatch.setitem(sys.modules, "defusedxml", None)
    monkeypatch.setitem(sys.modules, "defusedxml.ElementTree", None)
    put(lakes, ORDER)
    for op, args in (TOTAL, LINES):
        res = run(lakes, BODIES, (op, args), ("look", {}))
        for error in (
            refused(res, "DRIVER_MISSING"),
            refusal(lambda op=op, args=args: getattr(lakes.pipeline, op)(docs(ORDER), **args)),
        ):
            assert error.code == "DRIVER_MISSING"
            assert "defusedxml is not installed here" in error.message
            assert (
                "uv sync --all-packages --extra all" in error.hint
                and "`pipeline` feature" in error.hint
            )
        assert res.report["failed"] == "s2"


def test_defusedxml_is_imported_only_when_an_xml_step_runs():
    code = f"""
import sys
import pyarrow as pa
from toft_pipeline.document import PipelineDocument
from toft_pipeline.direct import direct_function
from toft_pipeline.configs import PipelineConfig
from toft_pipeline.ops import OPS

def held():
    return [name for name in sys.modules if name.split(".")[0] == "defusedxml"]

steps = [
    {{"id": "a", "op": "lake", "inputs": [], "args": {{"table": "x.y"}}}},
    {{"id": "b", "op": "xml_get", "inputs": ["a"], "args": {TOTAL[1]!r}}},
    {{"id": "c", "op": "xml_explode", "inputs": ["b"], "args": {LINES[1]!r}}},
]
document = {{"schema_version": 1, "name": "p", "vars": {{}}, "steps": steps}}
PipelineDocument.from_dict(document).validate()
table = pa.table({{"body": ["<order><total>1</total></order>"]}})
limit, get = (direct_function(OPS[op], PipelineConfig(), None) for op in ("limit", "xml_get"))
limit(table, n=1)
assert held() == [], held()
made = get(table, column="body", path="/order/total", out="x")
assert held() and made["x"].to_pylist() == ["1"]
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr


# -- many rows, and wide ones ---------------------------------------------------------------------

MANY = 30_000


def many(n: int) -> str:
    lines = "".join(f'<line n="{i}"><sku>s{n}-{i}</sku></line>' for i in range(n % 5))
    text = f"<order><total>{n}.5</total><lines>{lines}</lines></order>"
    return text[: n % 30] if n % 1000 == 999 else text


def test_many_rows_keep_their_order_each_run(lakes):
    """The saved step and the direct function give the same, and it is what Python's own reader
    says."""
    texts = [many(n) for n in range(MANY)]
    table = pa.table({"id": range(MANY), "body": texts})
    totals, lines = [], []
    for n, text in enumerate(texts):
        try:
            root = ET.fromstring(text)
        except ET.ParseError:
            totals.append(None)
            lines.append((n, None, None))
            continue
        totals.append(root.findtext("total"))
        found = [(n, line.findtext("sku"), line.get("n")) for line in root.iter("line")]
        lines += found or [(n, None, None)]
    fields = {"column": "body", "path": "//line", "fields": {"a": "sku", "n": "@n"}}
    for made in (
        lakes.pipeline.xml_get(table, **TOTAL[1]),
        run_over(lakes, table, TOTAL),
        run_over(lakes, table, TOTAL),
    ):
        assert made["total"].to_pylist() == totals and made["id"].to_pylist() == [*range(MANY)]
    for made in (
        lakes.pipeline.xml_explode(table, **fields),
        run_over(lakes, table, ("xml_explode", fields)),
    ):
        assert [tuple(row.values()) for row in made.to_pylist()] == lines


@pytest.mark.parametrize("wide", ["x" * 100_000, None])
def test_the_rows_of_one_document_come_a_few_at_a_time(wide):
    """However wide the columns are that they repeat."""
    text = f"<a>{'<b>1</b>' * 25_000}</a>" if wide is None else f"<a>{'<b>1</b>' * 1000}</a>"
    table = pa.table(
        {"day": [1, 2], "note": pa.array([wide, None], pa.string()), "body": [text, "<a/>"]}
    )
    documents = reader.Documents(
        reader.XmlPath(((True, "b"),)), [reader.XmlPath((), own_text=True)]
    )
    held = pa.RecordBatchReader.from_batches(table.schema, table.to_batches())
    columns = {"day": None, "note": None, "b": 0}
    schema, batches = reader.rows(held, "body", documents, columns)
    sizes = []
    rows = 0
    for batch in batches:
        assert batch.schema == schema
        sizes.append(batch.nbytes)
        rows += batch.num_rows
        assert batch.num_rows <= 10_000
    assert max(sizes) <= 17 * 2**20 and len(sizes) > 2
    assert rows == (25_001 if wide is None else 1001)


def test_wide_values_of_one_document_come_a_few_at_a_time():
    """And so do those of many small documents that are in one batch."""
    documents = reader.Documents(
        reader.XmlPath(((True, "b"),)), [reader.XmlPath((), own_text=True)]
    )
    many, wide = f"<a>{f'<b>{"x" * 20_000}</b>' * 5_000}</a>", f"<b>{'x' * 20_000}</b>"
    table = pa.table({"body": [many, *[wide] * 2_000]})
    held = pa.RecordBatchReader.from_batches(table.schema, table.to_batches())
    _, batches = reader.rows(held, "body", documents, {"b": 0})
    sizes = [(batch.nbytes, batch.num_rows) for batch in batches]
    assert max(size for size, _ in sizes) <= 17 * 2**20 and len(sizes) < 15
    assert sum(rows for _, rows in sizes) == 7_000


def test_a_step_s_file_is_read_and_written_in_row_groups_that_fit(lakes):
    text = f"<a>{'<b>1</b>' * 2000}</a>"
    Numbers.held = (pa.table({"note": ["x" * 50_000] * 2, "body": [text] * 2}),)
    seen: list[tuple[int, int]] = []

    def look(folder: Path) -> None:
        with pq.ParquetFile(folder / "s2.parquet") as file:
            meta = file.metadata
            seen.append((meta.num_rows, meta.num_row_groups))

    Look.act = look
    explode = ("xml_explode", {"column": "body", "path": "//b", "fields": {"b": "text()"}})
    ok(run(lakes, ("numbers", {"n": 1}), explode, ("look", {})))
    ((rows, groups),) = seen
    assert rows == 4000 and groups >= 10  # 200 MB of notes


# -- a run that is stopped ------------------------------------------------------------------------


def test_ctrl_c_stops_it_in_the_middle_of_a_document(lakes, monkeypatch):
    begun: list[int] = []
    read = reader.Documents.read

    def reading(self: Any, text: Any) -> Any:
        begun.append(text.size)
        return read(self, text)

    monkeypatch.setattr(reader.Documents, "read", reading)
    huge = f"<a>{'<b><c>1</c></b>' * 2_000_000}</a>"
    Numbers.held = (pa.table({"body": [huge]}),)
    explode = ("xml_explode", {"column": "body", "path": "//b", "fields": {"c": "c"}})
    with ctrl_c(lambda: bool(begun)) as stopped:
        run(lakes, ("numbers", {"n": 1}), explode, ("look", {}))
    assert stopped.after < 15 and not Look.seen  # seconds, on a loaded machine
    runs = {r["operation"]: r["status"] for r in ok(lakes.dispatch("runs.list", limit=20))["runs"]}
    assert runs["pipeline.run"] == "cancelled" and nothing_left(lakes)


# -- what is said ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        f"<order><{SECRET}",
        SECRET,
        f"<order><total>{SECRET}</total><total>{SECRET}</total></order>",
        f'<!DOCTYPE a [<!ENTITY {SECRET} "{SECRET}">]><a>&{SECRET};</a>',
        f'<order {SECRET}="{SECRET}"><{SECRET}/></order>',
        f"<{SECRET}:order/>",
    ],
)
def test_a_value_in_the_xml_is_said_nowhere(lakes, capfd, text):
    """Broken, refused or read: in run history, the log and what is printed."""
    for step in (TOTAL, LINES):
        Numbers.held = (docs(text),)
        res = run(lakes, ("numbers", {"n": 1}), step)
        assert res.ok and res.warnings
        kept = [
            res.to_dict(),
            lakes.dispatch("runs.show", run_id=res.run_id).to_dict(),
            lakes.dispatch("runs.log", run_id=res.run_id).to_dict(),
        ]
        printed = capfd.readouterr()
        said = json.dumps(kept, default=str, ensure_ascii=False) + printed.out + printed.err
        assert SECRET.casefold() not in said.casefold()


def test_a_path_that_may_be_a_secret_is_not_said(lakes, capfd):
    bad = ("xml_get", {"column": "body", "path": f"/order/{SECRET} x", "out": "x"})
    res = run(lakes, BODIES, bad)
    error = refused(res, "INVALID_PIPELINE")
    assert SECRET not in f"{error.message} {error.hint} {capfd.readouterr()}"
