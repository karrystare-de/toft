"""The fetch verbs: one attachment read as rows, a child `mail.download` into the call's own temp
scope and a child `files.fetch_*` there (criterion 6)."""

from __future__ import annotations

import pyarrow as pa
import pytest

from toft.core.tenant import toft_home
from toft.runs.catalog import RunCatalog
from toft.testing import failed, ok, plan_of

from .conftest import add_owa
from .world import File, Mail


def fetch(s, verb: str = "fetch_all", **params):
    return s.dispatch(f"mail.{verb}", profile="ann", **params)


def temp_scopes() -> list[str]:
    return [p.name for p in toft_home().rglob("temp/scopes/*")]


@pytest.fixture(autouse=True)
def held(server, ann) -> None:
    server.world.add(
        Mail("Orders May", [File("orders.csv", b"id;note\n1;a\n2;b\n"), File("a.pdf")],
             received="2026-05-02T08:00:00Z"),
        Mail("Orders June", [File("orders.csv", b"id;note\n3;c\n")],
             received="2026-06-02T08:00:00Z"),
        Mail("Data", [File("data", b"id\n9\n")], received="2026-07-02T08:00:00Z"),
    )  # fmt: skip


def test_an_attachment_is_read_with_files_options_and_gone_afterwards(s, server):
    read = {"csv": {"delimiter": ";"}, "columns": ["note"]}
    res = ok(fetch(s, query="may", attachment="*.csv", **read))
    assert res.value.to_pylist() == [{"note": "a"}, {"note": "b"}]
    assert res.classification == "internal" and temp_scopes() == []
    with RunCatalog.for_tenant(s.context) as cat:
        rows = cat.query("SELECT * FROM runs WHERE parent_run_id = ?", (res.run_id,))
    children = {r["operation"]: r["status"] for r in rows}
    assert children["mail.download"] == children["files.fetch_all"] == "success"


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_many", "fetch_all"])
def test_every_verb_reads_it_with_one_download(s, server, verb):
    if verb == "fetch_many":
        cur = s.mail.fetch_many(profile="ann", query="data", attachment="data", format="csv")
        rows = cur.to_arrow()
        cur.close()
    else:
        rows = ok(fetch(s, verb, query="data", attachment="data", format="csv")).value
    assert isinstance(rows, pa.Table) and rows.to_pylist() == [{"id": 9}]
    assert len([a for a in server.asked if a.endswith("$value")]) == 1 and temp_scopes() == []


def test_more_than_one_match_is_refused_with_all_of_them(s, server):
    error = failed(fetch(s, attachment="*.csv"), "MULTIPLE_FILES")
    assert "2 files: orders.csv (Orders June, 2026" in error.message
    assert "orders.csv (Orders May, 2026" in error.message and "--messages" in error.hint
    assert "mail.download" in error.hint and "files.fetch_all" in error.hint
    assert not [a for a in server.asked if a.endswith("$value")], "none was read"


def test_a_format_nothing_says_is_asked_for_before_anything_is_asked_of_the_server(s, server):
    for params in ({"attachment": "data"}, {}, {"attachment": "orders*"}):
        failed(fetch(s, **params), "FORMAT_REQUIRED")
    failed(fetch(s, attachment="*.csv", messages=("x",)), "INVALID_PARAMS")
    failed(fetch(s, attachment=" ", format="csv"), "INVALID_PARAMS")
    assert server.sent == []


def test_what_the_download_refuses_fails_the_fetch_and_leaves_nothing(s, server):
    failed(fetch(s, attachment="none.csv"), "NOTHING_MATCHES")
    failed(fetch(s, attachment="*.csv", folder="Nope"), "FOLDER_NOT_FOUND")
    assert temp_scopes() == []


def test_the_rows_carry_the_profile_s_level(s, server):
    add_owa(s, "low")
    ok(s.dispatch("vault.edit", name="low", classification="restricted"))
    res = s.dispatch("mail.fetch_all", profile="low", query="data", attachment="data",
                     format="csv")  # fmt: skip
    assert ok(res).classification == "restricted"


def test_the_plan_names_both_children_and_asks_the_server_nothing(s, server):
    plan = plan_of(s, "mail.fetch_all", profile="ann", attachment="a.xlsx")
    assert [c.operation for c in plan.children][:2] == ["mail.download", "files.fetch_all"]
    assert set(plan.features) == {"mail", "mail[owa]", "files", "files[excel]"}
    assert server.sent == []
