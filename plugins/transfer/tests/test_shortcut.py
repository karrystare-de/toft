"""The fetch verbs: one file on the server read as rows, a child `transfer.download` into the
call's own temp scope and a child `files.fetch_*` there; and `to=`, which writes the rows to a
lake table."""

from __future__ import annotations

import io

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from toft import modules
from toft.core.tenant import toft_home
from toft.runs.catalog import RunCatalog
from toft.testing import failed, inline_session, ok, plan_of
from toft_transfer.server import Kind, ServerFailed, Trouble

from .conftest import add_sftp
from .fakes import Node

TABLE = pa.table({"id": list(range(50))})


def temp_scopes() -> list[str]:
    return [p.name for p in toft_home().rglob("temp/scopes/*")]


def parquet(table: pa.Table) -> bytes:
    sink = io.BytesIO()
    pq.write_table(table, sink)
    return sink.getvalue()


def fetch(s, name: str, verb: str = "fetch_all", **params):
    return s.dispatch(f"transfer.{verb}", profile="bank", dir="out", name=name, **params)


@pytest.fixture(autouse=True)
def held(server, bank) -> None:
    server.files = {
        "out/orders_1.csv": b"id;note\n1;a\n2;b\n",
        "out/orders_2.csv": b"id;note\n3;c\n",
        "out/orders.parquet": parquet(TABLE),
        "out/data": b"id\n9\n",
    }


def test_a_file_is_read_with_files_options_and_gone_afterwards(s, server):
    res = ok(fetch(s, "orders_1.csv", csv={"delimiter": ";"}, columns=["note"]))
    assert res.value.to_pylist() == [{"note": "a"}, {"note": "b"}]
    assert res.classification == "internal" and temp_scopes() == []
    assert res.report["matched"] == 1 and "files" not in res.report  # none in a scope
    assert server.steps("open") == ["out/orders_1.csv"] and server.open_connections == 0


def test_a_file_whose_name_is_no_utf_8_is_read_as_rows(s, server):
    server.files["out/caf\udce9.csv"] = b"id\n7\n"
    res = ok(fetch(s, r"caf\xe9.csv"))
    assert res.value.to_pylist() == [{"id": 7}] and server.steps("open") == ["out/caf\udce9.csv"]


def test_both_children_show_under_the_call_s_own_run(s, server):
    res = ok(fetch(s, "orders.parquet"))
    with RunCatalog.for_tenant(s.context) as cat:
        rows = cat.query("SELECT * FROM runs WHERE parent_run_id = ?", (res.run_id,))
    children = {r["operation"]: r["status"] for r in rows}
    assert children["transfer.download"] == children["files.fetch_all"] == "success"


def test_the_plan_names_both_children_and_connects_to_nothing(s, server):
    plan = plan_of(
        s, "transfer.fetch_all", profile="bank", dir="out", name="a", format="xlsx"
    )  # fmt: skip
    assert [c.operation for c in plan.children][:2] == ["transfer.download", "files.fetch_all"]
    assert set(plan.features) == {"transfer", "transfer[sftp]", "files", "files[excel]"}
    assert server.seen == []


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_many", "fetch_all"])
def test_every_verb_reads_the_file_with_one_download(s, server, verb):
    if verb == "fetch_many":
        cur = s.transfer.fetch_many(profile="bank", dir="out", name="orders.parquet", size=20)
        batches = [cur.to_arrow()]
        while not cur.done:
            batches.append(cur.fetch_many())
        assert pa.concat_tables(batches).equals(TABLE)
        cur.close()
    else:
        rows = ok(fetch(s, "orders.parquet", verb)).value.to_pylist()
        assert rows == (TABLE.to_pylist() if verb == "fetch_all" else [{"id": 0}])
    assert server.steps("open") == ["out/orders.parquet"] and temp_scopes() == []


def test_a_pattern_may_match_one_file_and_no_more(s, server):
    read = {"csv": {"delimiter": ";"}}
    assert ok(fetch(s, "orders_1*.csv", **read)).value.num_rows == 2
    server.seen.clear()
    error = failed(fetch(s, "orders_*.csv", **read), "MULTIPLE_FILES")
    assert "2 files: orders_1.csv, orders_2.csv" in error.message
    assert "transfer.download" in error.hint and "files.fetch_all" in error.hint
    assert server.steps("open") == [] and temp_scopes() == []


def test_a_format_nothing_says_is_asked_for_before_anything_is_downloaded(s, server):
    failed(fetch(s, "data"), "FORMAT_REQUIRED")
    failed(fetch(s, "orders_1.csv", excel={"sheet": 1}), "INVALID_PARAMS")
    assert server.seen == []
    assert ok(fetch(s, "data", format="csv")).value.to_pylist() == [{"id": 9}]


def test_what_the_download_refuses_fails_the_fetch_and_leaves_nothing(s, server):
    server.files["out/short.csv"] = Node(b"id\n1\n", size=99)
    server.files["out/gone.csv"] = Node(
        size=99, chunks=[b"id\n", ServerFailed(Trouble.BROKEN, "EOFError")]
    )
    server.files["out/link.csv"] = Node(kind=Kind.LINK)
    for name, code in (
        ("short.csv", "SIZE_MISMATCH"),
        ("gone.csv", "SFTP_BROKEN"),
        ("link.csv", "NOT_A_FILE"),
        ("none.csv", "REMOTE_NOT_FOUND"),
        ("a/b.csv", "INVALID_PARAMS"),
    ):
        failed(fetch(s, name), code)
        assert temp_scopes() == [] and server.open_connections == 0


def test_the_rows_carry_the_profile_s_level_and_say_so(s, server):
    add_sftp(s, "low")
    ok(s.dispatch("vault.edit", name="low", classification="restricted"))
    res = ok(s.dispatch("transfer.fetch_all", profile="low", dir="out", name="orders.parquet"))
    assert res.classification == "restricted"


def test_to_writes_the_rows_to_a_lake_table(s, server):
    ok(s.dispatch("storage.create", scope="work/sales", kind="lake", classification="internal"))
    plan = plan_of(s, "transfer.fetch_all", profile="bank", name="a.csv", to="sales.orders")
    (child,) = [c for c in plan.children if c.operation == "dataset.write"]
    assert (child.params["classification"], child.params["table"]) == ("internal", "sales.orders")
    res = ok(fetch(s, "orders.parquet", to="sales.orders"))
    assert res.value is None and res.report["written"]["rows"] == 50
    assert ok(s.dispatch("dataset.fetch_all", table="sales.orders")).value.num_rows == 50
    assert temp_scopes() == []


def test_a_lake_below_the_profile_s_level_is_refused_before_the_server_is_asked(s, server):
    ok(s.dispatch("vault.edit", name="bank", classification="confidential"))
    ok(s.dispatch("storage.create", scope="work/open", kind="lake", classification="internal"))
    res = fetch(s, "orders.parquet", to="open.orders")
    assert "--allow-classification" in failed(res, "CLASSIFICATION_BLOCKED").hint
    assert server.seen == []


def test_a_file_that_breaks_off_leaves_the_table_as_it_was(s, server):
    ok(s.dispatch("storage.create", scope="work/sales", kind="lake", classification="internal"))
    ok(fetch(s, "orders.parquet", to="sales.orders"))
    server.files["out/orders.parquet"] = Node(
        size=9999, chunks=[b"PAR1", ServerFailed(Trouble.BROKEN, "EOFError")]
    )
    failed(fetch(s, "orders.parquet", to="sales.orders"), "SFTP_BROKEN")
    assert ok(s.dispatch("dataset.fetch_all", table="sales.orders")).value.num_rows == 50


def test_a_fetch_without_the_files_plugin_says_so_before_the_server_is_asked(server, monkeypatch):
    import toft_transfer

    monkeypatch.setattr(modules, "MODULES", modules.MANAGING, raising=False)
    with inline_session(tenant="plain", modules=(toft_transfer.MODULE,)) as alone:
        add_sftp(alone, "bank")
        failed(fetch(alone, "orders_1.csv"), "NEEDS_FILES")
    assert server.seen == []
