"""`dataset.download`: every row of a lake table, or of a query over the lakes, as a Parquet or CSV
file in a scope, written in main."""

from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from toft.session import Session
from toft.testing import ok
from toft_dataset import handlers
from toft_dataset.downloading import Download

from .conftest import MARK, error, orders, write


@pytest.fixture
def out(t: Session) -> Path:
    """The folder of the scope `work/out`, in the session of `t`."""
    return Path(ok(t.dispatch("storage.create", scope="work/out")).report["path"])


def download(s: Session, table: str | None = "sales.orders", **params: Any) -> Any:
    given = {"to_scope": "work/out", "to_name": "orders.parquet", **params}
    return s.dispatch("dataset.download", **({} if table is None else {"table": table}), **given)


def test_a_table_is_written_whole_with_its_columns_as_they_are(t, out):
    done = ok(download(t))
    table = pq.read_table(out / "orders.parquet")
    assert table.schema.names == ["id", "amt", "ts", "note"]
    assert table.schema.field("amt").type == pa.decimal128(18, 2)
    assert table.sort_by("id").column("id").to_pylist() == [0, 1]
    (row,) = done.report["files"]
    size = (out / "orders.parquet").stat().st_size
    assert (row["to_scope"], row["to_dir"], row["to_name"]) == ("work/out", "", "orders.parquet")
    assert (row["source"], row["size"], row["action"]) == ("sales.orders", size, "written")
    told = {k: done.report[k] for k in ("table", "version", "format", "rows", "dry_run")}
    assert told == {"table": "sales.orders", "version": 0, "format": "parquet", "rows": 2,
                    "dry_run": False}  # fmt: skip


def test_it_runs_in_main_and_starts_no_runtime(main):
    ok(write(main, "sales.orders", orders()))
    ok(main.dispatch("storage.create", scope="work/out"))
    ok(download(main))


def test_a_version_goes_to_a_csv_named_after_the_day(t, out):
    ok(write(t, "sales.orders", orders(3)))
    more = {"to_name": "orders_{date}.csv", "to_dir": "day/{date}", "format": "csv"}
    done = ok(download(t, "sales.orders@0", csv={"delimiter": ";"}, **more))
    day = f"{dt.datetime.now().astimezone():%Y-%m-%d}"
    with (out / "day" / day / f"orders_{day}.csv").open(encoding="utf-8", newline="") as file:
        rows = sorted(csv.DictReader(file, delimiter=";"), key=lambda row: row["id"])
    assert [(row["id"], row["amt"]) for row in rows] == [("0", "1.50"), ("1", "")]
    assert (done.report["version"], done.report["rows"]) == (0, 2)


def test_the_rows_of_a_query_over_the_lakes_go_to_a_file_too(t, out):
    sql = "SELECT count(*) AS many FROM sales.orders"
    done = ok(download(t, None, sql=sql, to_name="many.parquet"))
    assert pq.read_table(out / "many.parquet").to_pylist() == [{"many": 2}]
    assert done.report["versions"] == {"sales.orders": 0} and done.report["rows"] == 1
    refused = error(download(t, sql=sql))
    assert refused.code == "TABLE_OR_SQL" and "toft dataset download sales.orders" in refused.hint


def test_a_table_with_no_rows_gives_a_file_with_its_columns(t, out):
    ok(write(t, "sales.none", orders(0)))
    assert ok(download(t, "sales.none")).report["rows"] == 0
    assert pq.read_table(out / "orders.parquet").schema.names == ["id", "amt", "ts", "note"]


def test_rows_stricter_than_the_scope_are_refused_before_one_is_read(t, out, monkeypatch):
    ok(t.dispatch("storage.create", scope="work/hr", kind="lake", classification="restricted"))
    ok(write(t, "hr.pay", orders()))
    with monkeypatch.context() as m:
        for source in (handlers._TableRows, handlers._QueryRows):
            m.setattr(source, "batches", lambda *_: pytest.fail("a row was read"))
        refused = error(download(t, "hr.pay"))
        assert refused.code == "CLASSIFICATION_BLOCKED"
        assert "allow_classification" in refused.hint
        # a query is as strict as the strictest lake it can see
        same = error(download(t, None, sql="SELECT 1 AS one"))
        assert same.code == "CLASSIFICATION_BLOCKED"
    assert not list(out.iterdir())
    done = ok(download(t, "hr.pay", allow_classification="restricted"))
    assert done.report["files"][0]["action"] == "written"
    assert done.report["classification_override"]


def test_what_is_there_is_refused_kept_or_replaced(t, out):
    ok(download(t))
    was = (out / "orders.parquet").read_bytes()
    ok(write(t, "sales.orders", orders(1)))
    assert error(download(t)).code == "FILE_EXISTS"
    kept = ok(download(t, if_exists="skip"))
    assert kept.report["files"][0]["action"] == "skipped" and "rows" not in kept.report
    assert (out / "orders.parquet").read_bytes() == was
    done = ok(download(t, if_exists="overwrite"))
    assert (done.report["files"][0]["action"], done.report["rows"]) == ("overwritten", 3)


def test_a_dry_run_refuses_what_the_call_would_and_writes_nothing(t, out):
    done = ok(download(t, dry_run=True))
    assert done.report["dry_run"] is True
    (row,) = done.report["would_write"]
    assert (row["source"], row["to_scope"], row["to_name"]) == (
        "sales.orders", "work/out", "orders.parquet",
    )  # fmt: skip
    assert not list(out.iterdir())
    assert error(download(t, "sales.missing", dry_run=True)).code == "TABLE_NOT_FOUND"
    assert error(download(t, to_scope="nowhere", dry_run=True)).code == "SCOPE_NOT_FOUND"


@pytest.mark.parametrize(
    ("params", "says"),
    [
        ({"to_name": "orders.csv"}, "names a csv file, and format is parquet"),
        ({"to_name": "a/b.parquet"}, "to_dir"),
        ({"csv": {"delimiter": ";"}}, "`csv` options"),
        ({"format": "csv", "to_name": "a.csv", "parquet": {"compression": "snappy"}}, "`parquet`"),
        ({"format": "xlsx"}, "parquet|csv"),
    ],
)
def test_what_cannot_be_a_file_of_these_rows_is_refused(t, out, params, says):
    refused = error(download(t, **params))
    assert refused.code == "INVALID_PARAMS" and says in f"{refused.message} {refused.hint}"
    assert not list(out.iterdir())


def test_nothing_is_left_of_one_that_fails_and_no_value_is_told(t, out):
    """A CSV can't hold a list: it is refused by its column's name."""
    ok(write(t, "sales.lists", pa.table({"many": [[MARK]]})))
    refused = error(download(t, "sales.lists", format="csv", to_name="a.csv"))
    assert refused.code == "TYPE_NOT_WRITABLE" and "`many`" in refused.message
    kept = ok(t.dispatch("runs.list", all=True, limit=200)).report
    assert MARK not in str(kept) and not list(out.iterdir())
    assert ok(t.dispatch("storage.list", kind="temp")).report["scopes"] == []


def test_run_history_keeps_what_was_written_and_no_row(t, out):
    done = ok(download(t))
    kept = ok(t.dispatch("runs.show", run_id=done.run_id)).report
    assert set(kept["result"]["report"]) == set(Download.history_keys)
    assert kept["result"]["report"]["rows"] == 2
    assert kept["params"]["to_name"] == "orders.parquet"
