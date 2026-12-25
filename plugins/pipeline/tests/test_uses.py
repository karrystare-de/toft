"""`pipeline.uses`: which pipelines use a table or a saved query, for who is about to change it. The
worst it could do is leave one out."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from .conftest import ok, real_session, refused
from .running import NoArgs, chain, run
from .test_overview import overview, personals  # noqa: F401
from .test_saved import catalog_file, edit

LAKE = ("lake", {"table": "sales.orders"})


def write(table: str = "sales.a") -> tuple[str, dict[str, Any]]:
    return ("write", {"table": table})


def save(s: Any, *steps: Any, name: str = "p") -> None:
    ok(s.dispatch("pipeline.save", document=chain(*steps, name=name)))


def uses(s: Any, **what: str) -> dict[str, tuple[list[str], list[str]]]:
    """The steps of each pipeline that read it, and that write it."""
    report = ok(s.read("pipeline.uses", **what))
    assert report["may"] == []
    return {one["name"]: (one["reads"], one["writes"]) for one in report["pipelines"]}


def may(s: Any, **what: str) -> list[str]:
    report = ok(s.read("pipeline.uses", **what))
    assert report["pipelines"] == []
    return [one["name"] for one in report["may"]]


def test_each_pipeline_that_reads_or_writes_a_table_is_told_with_its_steps(lakes):
    cut = {"id": "days", "op": "slice", "inputs": []}
    cut["args"] = {"name": "ids", "from_": "sales.orders@0", "columns": ["id"]}
    save(lakes, cut, LAKE, write(), LAKE, write("sales.orders"), name="both")
    save(lakes, LAKE, write(), name="another")
    save(lakes, ("lake", {"table": "sales.orders_2"}), write("hr.orders"), name="neither")
    told = {"another": (["s1"], []), "both": (["days", "s2", "s4"], ["s5"])}
    assert uses(lakes, table="sales.orders") == told
    assert list(uses(lakes, table="sales.orders")) == ["another", "both"]  # by name
    assert uses(lakes, table="sales.orders@0") == told
    assert uses(lakes, table="sales.a") == {"another": ([], ["s2"]), "both": ([], ["s3"])}
    assert uses(lakes, table="sales.gone") == {}
    id_ = overview(lakes)["another"]["id"]
    assert ok(lakes.read("pipeline.uses", table="sales.a"))["pipelines"][0]["id"] == id_


def test_the_latest_revision_counts_and_an_archived_pipeline_does_not(lakes):
    save(lakes, LAKE, write())
    save(lakes, ("lake", {"table": "sales.b"}), write())
    assert uses(lakes, table="sales.orders") == {}
    assert uses(lakes, table="sales.b") == {"p": (["s1"], [])}
    id_ = overview(lakes)["p"]["id"]
    ok(lakes.dispatch("artifacts.set_status", id=id_, status="archived"))
    assert uses(lakes, table="sales.b") == {}


def test_a_saved_query_is_told_with_the_steps_that_run_it(jobs, local):
    for name in ("orders_of", "sales.orders"):
        ok(jobs.dispatch("query.save", name=name, sql="select 1 as id", engine="sqlite"))
    asked = {"profile": local, "saved_query": "orders_of"}
    save(jobs, {"id": "db", "op": "source", "args": asked, "inputs": []}, write(), LAKE, write())
    assert uses(jobs, query="orders_of") == {"p": (["db"], [])}
    assert uses(jobs, query="sales.orders") == {}  # that is a table there
    assert uses(jobs, table="orders_of") == {}


def test_one_that_can_t_be_read_may_use_anything(lakes):
    save(lakes, LAKE, write())
    edit("UPDATE revisions SET document = 'x'")
    assert may(lakes, table="sales.orders") == may(lakes, query="daily") == ["p"]


def test_a_damaged_one_of_personal_can_t_use_a_tenant_s_table(lakes, personals):  # noqa: F811
    ok(personals.dispatch("storage.create", scope="work/sales", kind="lake"))
    save(personals, LAKE, write())
    edit("UPDATE revisions SET document = 'x' WHERE rev = 2", tenant="personal")
    assert may(lakes, table="sales.orders") == may(lakes, query="daily") == []
    assert may(lakes, table="personal:sales.orders") == ["personal:p"]


def test_one_whose_catalog_is_gone_may_use_anything(lakes):
    save(lakes, LAKE, write())
    lakes.close()
    Path(catalog_file()).unlink()
    with real_session() as again:
        assert may(again, table="sales.orders") == ["p"]


def test_a_step_that_can_t_be_read_may_use_what_it_says(lakes):
    from toft_pipeline.ops import OPS, Op, OpKind, register

    register(Op("teleport", OpKind.SQL, NoArgs, select=lambda *_: None))
    save(lakes, LAKE, ("teleport", {}), write())
    document = overview(lakes)["p"]
    assert document["steps"] == 3
    text = json.dumps(
        {
            "schema_version": 1,
            "name": "p",
            "steps": [
                {"id": "s1", "op": "teleport", "inputs": [], "args": {"to": ["sales.orders"]}}
            ],
        }
    )
    from toft_pipeline.document import digest

    edit("UPDATE revisions SET document = ?, sha256 = ?", text, digest(text.encode()))
    del OPS["teleport"]
    assert may(lakes, table="sales.orders") == ["p"]
    assert ok(lakes.read("pipeline.uses", table="sales.b")) == {"pipelines": [], "may": []}


def test_personal_s_own_table_of_the_same_name_is_another(lakes, personals):  # noqa: F811
    ok(personals.dispatch("storage.create", scope="work/sales", kind="lake"))
    ok(run(personals, ("lake", {"table": "mine.days"}), write("sales.orders")))
    assert uses(lakes, table="sales.orders") == {}
    assert uses(lakes, table="personal:sales.orders") == {"personal:p": ([], ["s2"])}
    save(lakes, ("lake", {"table": "personal:mine.days"}), write(), name="q")
    assert uses(lakes, table="personal:mine.days") == {
        "q": (["s1"], []),
        "personal:p": (["s1"], []),
    }
    assert uses(lakes, table="mine.days") == {}
    assert uses(personals, table="mine.days") == {"p": (["s1"], [])}
    assert uses(personals, table="personal:mine.days") == {"p": (["s1"], [])}


@pytest.mark.parametrize("given", [{}, {"table": "sales.a", "query": "a"}])
def test_it_takes_a_table_or_a_query(lakes, given):
    error = refused(lakes.read("pipeline.uses", **given), "INVALID_PARAMS")
    assert "table=" in error.hint
