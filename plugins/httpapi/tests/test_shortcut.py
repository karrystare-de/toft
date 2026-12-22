"""A fetch with `format`: the answer is a file, downloaded into the call's own temp scope by a
child `httpapi.download` and read by a child `files.fetch_*`; and `to=`, which writes the rows to
a lake table through a child `dataset.write`."""

from __future__ import annotations

import io

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from toft import modules
from toft.contracts import Status
from toft.core.tenant import toft_home
from toft.runs.catalog import RunCatalog
from toft.testing import FakeAnswer, failed, inline_session, ok, plan_of
from toft.testing import http_answer as answer

from .conftest import SECRET, add_http


def temp_scopes() -> list[str]:
    return [p.name for p in toft_home().rglob("temp/scopes/*")]


TABLE = pa.table({"id": list(range(50))})


def parquet(table: pa.Table) -> bytes:
    sink = io.BytesIO()
    pq.write_table(table, sink)
    return sink.getvalue()


def test_a_csv_answer_is_read_with_files_options(s, server, crm):
    server.on("/base/orders.csv", answer(b"id;note\n1;a\n2;b\n", content_type="text/plain"))
    res = ok(s.dispatch("httpapi.fetch_all", profile=crm, path="/orders.csv", format="csv",
                        csv={"delimiter": ";"}, columns=["note"]))  # fmt: skip
    assert res.value.to_pylist() == [{"note": "a"}, {"note": "b"}]
    assert res.classification == "internal" and len(server.sent) == 1
    assert server.headers()["authorization"] == f"Bearer {SECRET}"
    assert temp_scopes() == []


def test_both_children_show_under_the_call_s_own_run(s, server, crm):
    server.on("/base/o", answer(b"id\n1\n"))
    res = ok(s.dispatch("httpapi.fetch_all", profile=crm, path="/o", format="csv"))
    with RunCatalog.for_tenant(s.context) as cat:
        rows = cat.query("SELECT * FROM runs WHERE parent_run_id = ?", (res.run_id,))
    children = {r["operation"]: r["status"] for r in rows}
    assert children["httpapi.download"] == children["files.fetch_all"] == "success"


def test_the_plan_names_both_children_and_files_own_features(s, server, crm):
    plan = plan_of(s, "httpapi.fetch_all", profile=crm, path="/o", format="xlsx")
    assert [c.operation for c in plan.children][:2] == ["httpapi.download", "files.fetch_all"]
    assert set(plan.features) == {"httpapi", "httpapi[http]", "files", "files[excel]"}
    assert server.sent == []


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_many", "fetch_all"])
def test_every_verb_reads_the_file_with_one_download(s, server, crm, verb):
    server.on("/base/o", answer(parquet(TABLE)))
    call = {"profile": crm, "path": "/o", "format": "parquet"}
    if verb == "fetch_many":
        cur = s.httpapi.fetch_many(size=7, **call)
        batches = [cur.to_arrow()]
        while not cur.done:
            batches.append(cur.fetch_many())
        assert [b.num_rows for b in batches] == [7] * 7 + [1]
        got = pa.concat_tables(batches)
    else:
        got = ok(s.dispatch(f"httpapi.{verb}", **call)).value
    assert got.equals(TABLE.slice(0, 1) if verb == "fetch_one" else TABLE)
    assert len(server.sent) == 1 and temp_scopes() == []


def test_a_json_line_answer_is_read_by_files(s, server, crm):
    """An answer that is one object, on one line: `format='jsonl'` reads it as one row."""
    server.on("/base/me", answer({"id": 7, "name": "An"}))
    res = ok(s.dispatch("httpapi.fetch_all", profile=crm, path="/me", format="jsonl"))
    assert res.value.to_pylist() == [{"id": 7, "name": "An"}]


def test_an_error_page_is_the_api_s_refusal_never_a_file(s, server, crm):
    server.on("/base/o", answer(b"<html>hunter2</html>", 500))
    error = failed(
        s.dispatch("httpapi.fetch_all", profile=crm, path="/o", format="csv"), "HTTP_ERROR"
    )
    assert "status 500" in error.message and "hunter2" not in str(error) and temp_scopes() == []


def test_a_file_that_is_not_its_format_is_refused_without_its_words(s, server, crm):
    server.on("/base/o", answer(b"<html>hunter2</html>"))
    res = s.dispatch("httpapi.fetch_all", profile=crm, path="/o", format="parquet")
    assert not res.ok and "hunter2" not in f"{res.errors}" and temp_scopes() == []


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"format": "csv", "excel": {"sheet": "a"}}, "INVALID_PARAMS"),  # another format's
        ({"format": "csv", "csv": {"delimeter": ";"}}, "INVALID_CONFIG"),
        ({"format": "pdf"}, "INVALID_PARAMS"),
        ({"format": "csv", "path": "//evil.test/x"}, "INVALID_PATH"),
        ({"format": "csv", "path": "/{{x}}"}, "BIND_MISMATCH"),
        ({"format": "csv", "body": {"a": 1}}, "INVALID_PARAMS"),
    ],
)
def test_what_main_can_know_is_refused_before_a_request(s, server, crm, params, code):
    failed(s.dispatch("httpapi.fetch_all", profile=crm, **{"path": "/o", **params}), code)
    assert server.sent == [] and temp_scopes() == []


def test_without_the_files_plugin_a_shortcut_says_what_it_needs(server, monkeypatch):
    import toft_httpapi

    monkeypatch.setattr(modules, "MODULES", modules.MANAGING, raising=False)
    with inline_session(modules=(toft_httpapi.MODULE,)) as s:
        add_http(s, "crm")
        res = s.dispatch("httpapi.fetch_all", profile="crm", path="/o", format="csv")
        server.on("/base/o", answer([{"id": 1}]))  # JSON pages need no other plugin
        assert ok(s.dispatch("httpapi.fetch_all", profile="crm", path="/o")).value.num_rows == 1
    failed(res, "NEEDS_FILES")


# -- fetch_all(to=) ------------------------------------------------------------------------------


@pytest.fixture
def lake(s) -> str:
    ok(s.dispatch("storage.create", scope="work/sales", kind="lake", classification="restricted"))
    return "sales.orders"


@pytest.fixture
def hr(s) -> str:
    add_http(s, "hr", secret=SECRET, login="bearer")
    ok(s.dispatch("vault.edit", name="hr", classification="confidential"))
    return "hr"


def test_to_lands_every_row_of_every_page_with_the_profile_s_level(s, server, hr, lake):
    server.on(
        "/base/o",
        answer([{"id": 1}, {"id": 2}], link='</base/o?p=2>; rel="next"'),
        answer([{"id": 3}]),
    )
    link = {"style": "link_header"}
    plan = plan_of(s, "httpapi.fetch_all", profile=hr, path="/o", paginate=link, to=lake)
    (child,) = [c for c in plan.children if c.operation == "dataset.write"]
    assert child.params["classification"] == "confidential" and child.params["table"] == lake
    res = ok(s.dispatch("httpapi.fetch_all", profile=hr, path="/o", paginate=link, to=lake))
    assert res.value is None and res.report["written"]["rows"] == 3
    rows = ok(s.dispatch("dataset.fetch_all", table=lake)).value
    assert sorted(rows.column("id").to_pylist()) == [1, 2, 3]


def test_to_lands_a_file_s_rows_too(s, server, hr, lake):
    server.on("/base/o", answer(b"id\n1\n2\n"))
    res = ok(s.dispatch("httpapi.fetch_all", profile=hr, path="/o", format="csv", to=lake))
    assert res.report["written"]["rows"] == 2 and temp_scopes() == []


def test_a_lake_below_the_profile_s_level_is_refused_before_a_request(s, server, hr):
    ok(s.dispatch("storage.create", scope="work/open", kind="lake", classification="internal"))
    for more in ({}, {"format": "csv"}):
        res = s.dispatch("httpapi.fetch_all", profile=hr, path="/o", to="open.orders", **more)
        assert "--allow-classification" in failed(res, "CLASSIFICATION_BLOCKED").hint
    assert server.sent == []


def test_a_page_that_fails_leaves_the_lake_as_it_was(s, server, crm, lake):
    server.on("/base/o", answer([{"id": 1}], link='</base/o?p=2>; rel="next"'),
              FakeAnswer(500, {}, []))  # fmt: skip
    res = s.dispatch("httpapi.fetch_all", profile=crm, path="/o",
                     paginate={"style": "link_header"}, to=lake)  # fmt: skip
    assert res.status is Status.FAILED and res.errors[0].code == "HTTP_ERROR"
    failed(s.dispatch("dataset.fetch_all", table=lake), "TABLE_NOT_FOUND")
