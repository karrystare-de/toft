"""`pipeline.uses`: which pipelines use a table or a saved query, for who is about to change it. The
worst it could do is leave one out."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from .conftest import ok, real_session, refused
from .running import NoArgs, chain, orders, run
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
    assert {one["name"]: one["through"] for one in report["pipelines"] if one["through"]} == {}
    return {one["name"]: (one["reads"], one["writes"]) for one in report["pipelines"]}


def through(s: Any, **what: str) -> dict[str, dict[str, list[str]]]:
    """The tables of each pipeline whose contract looks at it, with the steps that write them."""
    report = ok(s.read("pipeline.uses", **what))
    return {
        one["name"]: {t["table"]: t["steps"] for t in one["through"]} for one in report["pipelines"]
    }


def contracts(s: Any, **what: str) -> dict[str, bool]:
    """The tables whose contract looks at it, and whether that can be read."""
    report = ok(s.read("pipeline.uses", **what))
    return {one["table"]: one["readable"] for one in report["contracts"]}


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


def keep(s: Any, sql: str, name: str = "q") -> None:
    ok(s.dispatch("query.save", name=name, sql=sql, engine="lakes"))


def queries(s: Any, **what: str) -> dict[str, str | None]:
    """The saved queries over the lakes that read it, each with why that is not sure."""
    told = ok(s.read("pipeline.uses", **what))["queries"]
    return {one["name"]: one["unsure"] for one in told}


ASKS = {"id": "ask", "op": "source", "args": {"saved_query": "q"}, "inputs": []}


def test_a_saved_query_over_the_lakes_uses_the_tables_it_names_and_so_does_what_runs_it(lakes):
    keep(lakes, "SELECT id FROM sales.orders")
    save(lakes, ASKS, write(), name="asks")
    for what in ({"table": "sales.orders"}, {"table": "Sales.Orders@0"}, {"lake": "sales"}):
        assert queries(lakes, **what) == {"q": None}
        assert ok(lakes.read("pipeline.uses", **what))["pipelines"][0]["reads"] == ["ask"]
    assert uses(lakes, table="hr.orders") == {} == queries(lakes, table="hr.orders")
    assert uses(lakes, query="q") == {"asks": (["ask"], [])} and queries(lakes, query="q") == {}


def test_a_pipeline_reads_what_the_text_does_that_it_was_saved_with(lakes):
    keep(lakes, "SELECT id FROM sales.orders")
    save(lakes, ASKS, write(), name="asks")
    keep(lakes, "SELECT id FROM sales.b")
    assert queries(lakes, table="sales.orders") == {}
    assert queries(lakes, table="sales.b") == {"q": None}
    assert uses(lakes, table="sales.orders") == {"asks": (["ask"], [])}
    assert uses(lakes, table="sales.b") == {}
    ok(lakes.dispatch("query.rename", name="q", to="r"))  # as its page says, a run is refused now
    assert uses(lakes, table="sales.orders") == {"asks": (["ask"], [])}


def test_a_query_that_is_given_a_table_s_name_as_a_value_may_read_any(lakes):
    keep(lakes, "SELECT id FROM query_table($t)")
    binds = {**ASKS, "args": {"saved_query": "q", "binds": {"t": None}}}
    save(lakes, binds, write(), name="asks")
    assert queries(lakes, table="hr.orders") == {"q": "by_value"}
    assert may(lakes, table="hr.orders") == ["asks"] == may(lakes, lake="hr")


def test_a_step_that_says_no_text_of_its_query_may_read_any(lakes):
    """Saving writes the sha256 beside the query's name, so somebody took it out."""
    from toft_pipeline.document import digest

    keep(lakes, "SELECT id FROM sales.orders")
    save(lakes, ASKS, write(), name="asks")
    kept = ok(lakes.read("pipeline.load", name="asks"))["document"]
    del kept["steps"][0]["args"]["sha256"]
    text = json.dumps(kept)
    edit("UPDATE revisions SET document = ?, sha256 = ?", text, digest(text.encode()))
    assert may(lakes, table="sales.b") == ["asks"]


def test_queries_that_can_t_be_asked_about_are_no_none(lakes, monkeypatch):
    keep(lakes, "SELECT id FROM sales.b")
    save(lakes, ASKS, write(), name="asks")

    def broken(*_: Any) -> Any:
        raise RuntimeError("the catalog is gone")

    with monkeypatch.context() as patch:
        patch.setattr("toft_query.reads.Reads.on_handle", broken)
        assert may(lakes, table="sales.orders") == ["asks"]
        assert ok(lakes.read("pipeline.uses", table="sales.orders"))["queries"] is None


def test_a_tenant_s_queries_read_none_of_personal_s_tables(lakes, personals):  # noqa: F811
    keep(lakes, "SELECT id FROM query_table($t)")
    save(lakes, {**ASKS, "args": {"saved_query": "q", "binds": {"t": None}}}, write())
    told = ok(lakes.read("pipeline.uses", table="personal:sales.orders"))
    assert (told["pipelines"], told["may"], told["queries"]) == ([], [], None)
    keep(personals, "SELECT id FROM sales.orders")
    save(personals, ASKS, write(), name="asks")
    assert may(lakes, table="personal:sales.orders") == ["personal:asks"]
    assert uses(personals, table="sales.orders") == {"asks": (["ask"], [])}


def test_no_query_reads_a_query_not_even_one_of_personal_s(lakes, personals):  # noqa: F811
    keep(personals, "SELECT 1 AS one")
    for who, query in ((lakes, "personal:q"), (personals, "q"), (lakes, "q")):
        assert ok(who.read("pipeline.uses", query=query))["queries"] == []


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
    none = {"pipelines": [], "may": [], "contracts": [], "queries": []}
    assert ok(lakes.read("pipeline.uses", table="sales.b")) == none
    assert may(lakes, lake="sales") == ["p"]
    assert ok(lakes.read("pipeline.uses", lake="sale")) == none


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


# -- through a contract ---------------------------------------------------------------------------


def look_at(s: Any, to: str, of: str) -> None:
    rule = {"type": "relationship", "column": "id", "to": to, "to_column": "id"}
    ok(s.dispatch("dataset.contract", table=of, rules=[rule]))


def test_one_that_writes_a_table_whose_contract_looks_at_it_uses_it(lakes):
    ok(lakes.dispatch("dataset.write", orders(6), table="sales.people"))
    save(lakes, LAKE, write("sales.a"), LAKE, write("sales.a"), write("sales.b"))
    ok(lakes.dispatch("pipeline.run", name="p"))
    look_at(lakes, "sales.people", of="sales.a")
    assert through(lakes, table="sales.people") == {"p": {"sales.a": ["s2", "s4"]}}
    assert contracts(lakes, table="sales.people") == {"sales.a": True}
    assert through(lakes, table="sales.a") == {"p": {}}  # its own contract is on its own page
    assert contracts(lakes, table="sales.a") == contracts(lakes, query="sales.people") == {}
    look_at(lakes, "sales.b", of="sales.b")
    assert through(lakes, table="sales.b") == {"p": {}} and contracts(lakes, table="sales.b") == {}
    save(lakes, LAKE, write("sales.b"))  # nobody writes it but by hand, and that is refused too
    assert through(lakes, table="sales.people") == {}
    assert contracts(lakes, table="sales.people") == {"sales.a": True}
    ok(lakes.dispatch("dataset.drop", table="sales.people"))
    error = refused(lakes.dispatch("dataset.write", orders(1), table="sales.a"), "TABLE_NOT_FOUND")
    assert "sales.people" in error.message
    assert contracts(lakes, table="sales.people") == {"sales.a": True}


def test_a_contract_that_can_t_be_read_may_look_at_any_table(lakes):
    save(lakes, LAKE, write())
    ok(lakes.dispatch("pipeline.run", name="p"))
    look_at(lakes, "sales.orders", of="sales.a")
    edit("UPDATE entries SET rules_json = '{'", module="dataset")
    assert contracts(lakes, table="sales.people") == {"sales.a": False}
    assert uses(lakes, table="sales.people") == {}
    assert contracts(lakes, table="sales.a") == contracts(lakes, query="daily") == {}


def test_contracts_that_can_t_be_asked_about_are_no_none(lakes, monkeypatch):
    save(lakes, LAKE, write())

    def broken(*_: Any) -> Any:
        raise RuntimeError("PLANTED")

    with monkeypatch.context() as patch:
        patch.setattr("toft_dataset.facts.Contracts.on_handle", broken)
        told = ok(lakes.read("pipeline.uses", table="sales.orders"))
    assert told["contracts"] is None and len(told["pipelines"]) == 1
    assert "PLANTED" not in json.dumps(told)


def test_personal_s_contracts_are_not_a_tenant_s_to_tell(lakes, personals):  # noqa: F811
    ok(personals.dispatch("dataset.write", orders(3), table="mine.people"))
    ok(run(personals, ("lake", {"table": "mine.days"}), write("mine.a")))
    look_at(personals, "mine.people", of="mine.a")
    assert through(personals, table="mine.people") == {"p": {"mine.a": ["s2"]}}
    told = ok(lakes.read("pipeline.uses", table="personal:mine.people"))
    assert told == {"pipelines": [], "may": [], "contracts": None, "queries": None}


# -- a whole lake ---------------------------------------------------------------------------------


def test_the_pipelines_of_a_lake_are_those_that_use_a_table_of_it(lakes):
    ok(lakes.dispatch("dataset.write", orders(6), table="hr.people"))
    save(lakes, LAKE, write("hr.a"), name="both")
    save(lakes, ("lake", {"table": "hr.people@0"}), write("hr.b"), name="within")
    ok(lakes.dispatch("pipeline.run", name="both"))
    look_at(lakes, "hr.people", of="hr.a")
    look_at(lakes, "hr.people", of="sales.orders")
    save(lakes, ("lake", {"table": "sales.b"}), write("sales.orders"), name="through")
    report = ok(lakes.read("pipeline.uses", lake="HR"))
    assert [(one["name"], one["reads"], one["writes"]) for one in report["pipelines"]] == [
        ("both", [], ["s2"]),
        ("through", [], []),
        ("within", ["s1"], ["s2"]),
    ]
    assert through(lakes, lake="hr")["through"] == {"sales.orders": ["s2"]}
    assert contracts(lakes, lake="hr") == {"hr.a": True, "sales.orders": True}
    assert uses(lakes, lake="sal") == uses(lakes, lake="hr.a") == {}


@pytest.mark.parametrize(
    "given", [{}, {"table": "sales.a", "query": "a"}, {"lake": "a", "query": "a"}]
)
def test_it_takes_a_table_a_query_or_a_lake(lakes, given):
    error = refused(lakes.read("pipeline.uses", **given), "INVALID_PARAMS")
    assert "table=" in error.hint
