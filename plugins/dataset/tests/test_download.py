"""`dataset.download`: every row of a lake table, or of a query over the lakes, as a Parquet or CSV
file in a scope, written in main."""

from __future__ import annotations

import csv
import datetime as dt
import errno
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import toft_dataset
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.dispatch.row_files import RowFormat
from toft.session import Session
from toft.testing import inline_session, ok
from toft_dataset import handlers
from toft_dataset.downloading import Download

from .conftest import MARK, error, lake_folder, orders, write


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
        ({"to_dir": "../up"}, "to_dir is not a folder inside a scope"),
    ],
)
def test_what_cannot_be_a_file_of_these_rows_is_refused(t, out, params, says):
    refused = error(download(t, **params))
    assert refused.code == "INVALID_PARAMS" and says in f"{refused.message} {refused.hint}"
    assert not list(out.iterdir())


def test_an_option_that_says_how_a_csv_is_read_is_refused(t, out):
    refused = error(download(t, format="csv", to_name="a.csv", csv={"skip_rows": 1}))
    assert refused.code == "INVALID_CONFIG" and "skip_rows" in refused.message + str(refused.hint)
    assert not list(out.iterdir())


def test_nothing_is_left_of_one_that_fails_and_no_value_is_told(t, out):
    """A CSV can't hold a list: it is refused by its column's name."""
    ok(write(t, "sales.lists", pa.table({"many": [[MARK]]})))
    refused = error(download(t, "sales.lists", format="csv", to_name="a.csv"))
    assert refused.code == "TYPE_NOT_WRITABLE" and "`many`" in refused.message
    kept = ok(t.dispatch("runs.list", all=True, limit=200)).report
    assert MARK not in str(kept) and not list(out.iterdir())
    assert ok(t.dispatch("storage.list", kind="temp")).report["scopes"] == []


LISTS = {"table": "sales.lists"}, {"table": None, "sql": "SELECT many FROM sales.lists"}


def temps(s: Session) -> list[Any]:
    return ok(s.dispatch("storage.list", kind="temp")).report["scopes"]


@pytest.mark.parametrize("source", LISTS, ids=["table", "query"])
def test_no_temp_scope_stays_of_one_that_fails_or_is_stopped(t, out, monkeypatch, source):
    """The rows come from a source with a temp scope of its own, which a query spills into: it
    goes with the call's, whatever ended the write in the middle."""
    ok(write(t, "sales.lists", pa.table({"many": [[1, 2]]})))
    # the error is held, as a notebook holds its last one: nothing is left to who drops it
    refused = download(t, **source, format="csv", to_name="a.csv")
    assert error(refused).code == "TYPE_NOT_WRITABLE" and temps(t) == []

    def stopping(with_: BaseException) -> Any:
        def write_(fmt: Any, batches: Any, sink: Any) -> int:
            next(iter(batches))
            assert temps(t)  # it is in the middle
            raise with_

        return write_

    for ends, code in ((OSError(errno.ENOSPC, "No space left"), "DISK_FULL"), (None, None)):
        with monkeypatch.context() as m:
            m.setattr(RowFormat, "write", stopping(ends or KeyboardInterrupt()))
            if code:
                assert error(download(t, **source)).code == code
            else:
                with pytest.raises(KeyboardInterrupt) as stopped:
                    download(t, **source)
                assert stopped.type is KeyboardInterrupt
        assert temps(t) == [], code
    assert not list(out.iterdir())
    assert ok(download(t, **source)).report["rows"] == 1  # and the same call goes on as before


def test_what_the_read_warns_of_is_told_and_so_is_a_temp_scope_that_stays(t, out, monkeypatch):
    (lake_folder(t) / "broken" / "_delta_log").mkdir(parents=True)

    def busy(self, *args, **kw):
        exc = PermissionError(13, "The process cannot access the file")
        exc.winerror = 32
        raise exc

    with monkeypatch.context() as m:
        m.setattr(ScopedPath, "rmdir", busy)
        views = "(SELECT count(*) AS views FROM duckdb_views())"  # for which every table is opened
        done = ok(download(t, None, sql=f"SELECT count(*) AS n FROM sales.orders, {views}"))
    codes = [warning.code for warning in done.warnings]
    assert codes == ["TABLE_SKIPPED", "TEMP_NOT_REMOVED", "TEMP_NOT_REMOVED"]
    assert pq.read_table(out / "orders.parquet").to_pylist() == [{"n": 2}]


def test_the_call_is_as_strict_as_the_lake_a_dry_run_and_a_skipped_one_too(t, out):
    ok(t.dispatch("storage.mark", scope="work/sales", classification="confidential"))
    ok(t.dispatch("storage.mark", scope="work/out", classification="restricted"))
    done = [ok(download(t, **p)) for p in ({"dry_run": True}, {}, {"if_exists": "skip"})]
    assert [one.classification for one in done] == ["confidential"] * 3
    assert done[1].metrics["rows"] == 2


@pytest.mark.parametrize("sql", [None, "SELECT count(*) AS n FROM sales.orders"])
def test_a_lake_made_stricter_since_it_was_looked_at_makes_the_file_stricter(
    t, out, monkeypatch, sql
):
    """Somebody marks it between the look, which its scope passed, and the read of its rows."""
    source = handlers._TableRows if sql is None else handlers._QueryRows
    read = source.batches

    def marked_first(self: Any, *args: Any) -> Any:
        ok(t.dispatch("storage.mark", scope="work/sales", classification="restricted"))
        return read(self, *args)

    monkeypatch.setattr(source, "batches", marked_first)
    asked = {"table": None if sql else "sales.orders", **({"sql": sql} if sql else {})}
    assert error(download(t, **asked)).code == "CLASSIFICATION_BLOCKED"
    assert not list(out.iterdir())
    ok(t.dispatch("storage.mark", scope="work/sales", classification="internal"))
    done = ok(download(t, **asked, allow_classification="restricted"))
    assert done.classification == "restricted" and done.report["classification_override"]


def test_storage_is_told_what_the_file_was_made_of(t, out):
    ok(download(t))
    ok(download(t, None, sql="SELECT 1 AS one", to_name="one.parquet"))
    runs = ok(t.dispatch("runs.list", operation="storage.write_file", all=True)).report["runs"]
    said = [ok(t.dispatch("runs.show", run_id=run["run_id"])).report["params"] for run in runs]
    told = {p["path"]: p["source_name"] for p in said if p.get("staged")}
    assert told == {"orders.parquet": "sales.orders", "one.parquet": "query"}


def test_run_history_keeps_what_was_written_and_no_row(t, out):
    done = ok(download(t))
    kept = ok(t.dispatch("runs.show", run_id=done.run_id)).report
    assert set(kept["result"]["report"]) == set(Download.history_keys)
    assert kept["result"]["report"]["rows"] == 2
    assert kept["params"]["to_name"] == "orders.parquet"


@dataclass(frozen=True, kw_only=True)
class SaveParams(Params):
    binds: Mapping[str, Any] = field(default_factory=dict, metadata={"help": "Its values."})
    where: Mapping[str, str] = field(default_factory=dict, metadata={"help": "to_dir, to_name."})


class Save(Handler):
    """Another module's operation, which is given values and saves a query's rows."""

    name, module, params_cls, safety_tier = "maker.save", "maker", SaveParams, "S1"

    def on_handle(self, request: Request) -> Outcome:
        rows = {"sql": "SELECT 1 AS one", "format": "csv", "to_scope": "out"}
        done = self.context.dispatch("dataset.download", **rows, **request.params.where)
        return Outcome(report=done.report)


@pytest.mark.parametrize(
    ("to_dir", "to_name", "beside"),
    [
        ("in", "saved_{date}.csv", "saved_"),
        ("in/{date}", "saved.csv", "in/"),
        ("in", "saved.{date}.csv", "saved."),
    ],
)
def test_history_does_not_say_which_of_its_caller_s_values_is_in_the_name(to_dir, to_name, beside):
    """The words `beside` the value would, as the template is in history too: also in a free name
    that a refusal offers."""
    today = f"{dt.date.today():%Y-%m-%d}"
    maker = ModuleSpec("maker", ModuleConfig, (Save,))
    with inline_session(modules=(toft_dataset.MODULE, maker)) as s:
        ok(s.dispatch("storage.create", scope="lake", kind="lake"))
        ok(s.dispatch("storage.create", scope="out"))
        given = {"binds": {"day": today}, "where": {"to_dir": to_dir, "to_name": to_name}}
        name = f"{to_dir}/{to_name}".replace("{date}", today)
        assert name.endswith(ok(s.dispatch("maker.save", **given)).report["files"][0]["to_name"])
        refused = error(s.dispatch("maker.save", **given))
        assert refused.code == "FILE_EXISTS" and name in refused.message
        assert today in refused.hint or "{date}" not in to_name  # it offers a name beside that one
        runs = ok(s.dispatch("runs.list", all=True, limit=50)).report["runs"]
        kept = [ok(s.dispatch("runs.show", run_id=run["run_id"])).report for run in runs]
    said = [json.dumps(one, default=dict).replace(to_name, "") for one in kept]
    assert len(said) > 6 and [one for one in said if beside in one.replace(to_dir, "")] == []
