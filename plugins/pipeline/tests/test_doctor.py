"""`pipeline.doctor`: it finds each pipeline that can't run any more, in the words that its run has
for it, and nothing of one that can; and it runs none."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest

from toft import modules
from toft.cli import main
from toft.contracts import Status
from toft.testing import inline_session

from .conftest import ok, save
from .running import chain
from .test_overview import personals  # noqa: F401
from .test_saved import as_another_toft, rows
from .test_uses import LAKE, write

SQL = "select * from orders"
QUERY = ("source", {"profile": "local", "query": SQL})
CANT = "PIPELINE_CANT_RUN"


def keep(s: Any, *steps: Any, name: str = "p", **more: Any) -> None:
    ok(s.dispatch("pipeline.save", document={**chain(*steps, name=name), **more}))


def looked(s: Any) -> dict[str, Any]:
    done = s.dispatch("pipeline.doctor")
    assert done.status is Status.SUCCESS, done.errors
    return json.loads(json.dumps(dict(done.report)))


def found(s: Any) -> dict[str, tuple[str, str]]:
    """What is wrong with each pipeline, and its fix, by the pipeline's name."""
    listed = looked(s)["findings"]
    assert {one["code"] for one in listed} <= {CANT}
    return {one["what"].split("`")[1]: (one["what"], one["fix"]) for one in listed}


def test_one_that_can_run_is_no_finding(jobs, local, raw):
    assert looked(jobs) == {"pipelines": 0, "found": 0, "findings": []}
    keep(jobs, QUERY, write("sales.a"), name="database")
    keep(jobs, LAKE, ("filter", {"expr": "amount > :least"}), write("sales.b"), name="variable",
         vars={"least": None})  # fmt: skip
    bound = {"profile": local, "query": f"{SQL} where id > :i", "binds": {"i": None}}
    keep(jobs, ("source", bound), write("sales.c"), name="bind")
    # it may come each day: the run that finds none says so
    keep(jobs, ("file", {"scope": "raw", "path": "in/none.csv"}), write("sales.d"), name="file")
    assert looked(jobs) == {"pipelines": 4, "found": 0, "findings": []}


def query_gone(s: Any) -> None:
    id_ = ok(s.dispatch("query.show", name="late"))["id"]
    ok(s.dispatch("artifacts.set_status", id=id_, status="archived"))


GONE: dict[str, tuple[Any, Callable[[Any], Any], str, str]] = {
    # the step that names it, how it goes, what is said, and the command that is told
    "a profile": (
        QUERY,
        lambda s: ok(s.dispatch("vault.archive", name="local")),
        "local",
        "toft ",
    ),
    "a saved query": (
        ("source", {"profile": "local", "saved_query": "late"}),
        query_gone,
        "the query `late` is archived",
        "toft artifacts set_status",
    ),
    "a table": (
        ("lake", {"table": "sales.days"}),
        lambda s: ok(s.dispatch("dataset.drop", table="sales.days")),
        "has no table 'days'",
        "toft pipeline show p",
    ),
    "a lake": (
        ("lake", {"table": "more.days"}),
        lambda s: ok(s.dispatch("storage.trash", scope="work/more")),
        "no lake has the alias 'more'",
        "toft storage list --kind lake",
    ),
    "a scope": (
        ("file", {"scope": "raw", "path": "a.csv"}),
        lambda s: ok(s.dispatch("storage.trash", scope="raw")),
        "no scope 'raw'",
        "toft storage list",
    ),
    "a lookup": (
        ("filter", {"expr": "amount > lookup('rate')"}),
        lambda s: ok(s.dispatch("lookups.remove", name="rate")),
        "there is no lookup `rate`",
        "toft lookups list",
    ),
}


@pytest.mark.parametrize("what", GONE)
def test_what_a_step_names_and_is_gone_is_told_as_its_run_tells_it(jobs, local, raw, what):
    step, goes, said, command = GONE[what]
    ok(jobs.dispatch("query.save", name="late", sql=SQL, engine="sqlite"))
    ok(jobs.dispatch("lookups.set", name="rate", data=3))
    raw("a.csv", "id\n1\n")
    ok(jobs.dispatch("storage.create", scope="work/more", kind="lake", classification="internal"))
    for table in ("sales.days", "more.days"):
        rows_ = jobs.dispatch("dataset.fetch_all", table="sales.orders").value
        ok(jobs.dispatch("dataset.write", rows_, table=table))
    first = () if step[0] != "filter" else (LAKE,)
    keep(jobs, *first, step, write("sales.out"))
    keep(jobs, LAKE, write("sales.fine"), name="fine")
    assert found(jobs) == {}
    goes(jobs)
    ((name, (told, fix)),) = found(jobs).items()
    assert name == "p" and told.startswith("the pipeline `p` can't run: step `s")
    assert said in told and command in fix and "child run" not in fix
    refused = jobs.dispatch("pipeline.run", name="p")
    assert refused.errors[0].message in told


def test_a_step_a_function_and_a_newer_toft_s_revision(s):
    save(s, "p")
    as_another_toft(lambda data: data["steps"][1]["args"].update(expr="best(amount) > 1"))
    assert "best" in found(s)["p"][0]
    as_another_toft(lambda data: data["steps"][1].update(op="fake_later"))
    assert "`fake_later`" in found(s)["p"][0]
    as_another_toft(lambda data: data.update(schema_version=3), schema_version=3)
    said, fix = found(s)["p"]
    assert "version 3" in said and "upgrade toft" in fix


def test_what_a_newer_toft_says_beside_it_is_told(lakes):
    keep(lakes, LAKE, write("sales.a"))
    assert looked(lakes)["found"] == 0
    as_another_toft(lambda data: data.update(retries=3))
    (one,) = looked(lakes)["findings"]
    assert one["code"] == "PIPELINE_FIELDS_IGNORED" and "retries" in one["what"]


def test_a_runtime_that_is_gone(lakes):
    """The one it names: its own is made for it when it runs."""
    keep(lakes, LAKE, write("sales.a"), runtime="etl")
    said, fix = found(lakes)["p"]
    assert "etl" in said and "toft runtimes" in fix


def test_a_plugin_that_was_taken_out(jobs, local, monkeypatch):
    keep(jobs, QUERY, write("sales.a"))
    assert found(jobs) == {}
    with monkeypatch.context() as patched:
        left = tuple(module for module in modules.MODULES if module.name != "db")
        patched.setattr(modules, "MODULES", left)
        with inline_session("t") as without:
            assert "db.fetch_all" in found(without)["p"][0]


def test_of_many_steps_the_first_is_told_and_the_others_counted(lakes):
    each = [(("lake", {"table": f"sales.gone_{n}"}), write(f"sales.a{n}")) for n in range(3)]
    keep(lakes, *(step for pair in each for step in pair))
    said, _ = found(lakes)["p"]
    assert "gone_0" in said and said.endswith("(and 2 more)") and "gone_1" not in said


def test_it_runs_none_and_asks_for_no_secret(jobs, local, monkeypatch):
    keep(jobs, QUERY, write("sales.a"))
    before = rows("SELECT * FROM runs")
    asked: list[Any] = []
    from toft.testing import InlineExecutor

    monkeypatch.setattr(InlineExecutor, "ticket_run", lambda *a: asked.append(a))
    assert found(jobs) == {}
    assert asked == [] and rows("SELECT * FROM runs") == before
    assert jobs.dispatch("dataset.show", table="sales.a").errors[0].code == "TABLE_NOT_FOUND"
    made = {run["operation"] for run in jobs.dispatch("runs.recent", limit=500).report["runs"]}
    assert "vault.secret" not in made and "pipeline.run" not in made


def test_an_archived_one_and_personal_s_are_not_looked_at(lakes, personals):  # noqa: F811
    ok(personals.dispatch("dataset.drop", table="mine.days"))
    assert found(personals).keys() == {"p"}
    keep(lakes, ("lake", {"table": "sales.gone"}), write("sales.a"), name="old")
    assert found(lakes).keys() == {"old"}  # personal's is not the tenant's to mend
    (id_,) = (one[0] for one in rows("SELECT id FROM pipelines"))
    ok(lakes.dispatch("artifacts.set_status", id=id_, status="archived"))
    assert looked(lakes) == {"pipelines": 0, "found": 0, "findings": []}


def test_from_a_tenant_why_personal_s_can_t_be_read(lakes, personals):  # noqa: F811
    edit_version(1)
    (one,) = looked(lakes)["findings"]
    assert one["code"] == "CATALOG_OUTDATED" and "toft --tenant personal" in one["fix"]


def edit_version(version: int) -> None:
    import sqlite3
    from contextlib import closing

    from .test_saved import catalog_file

    with closing(sqlite3.connect(catalog_file("personal"))) as con, con:
        con.execute(f"PRAGMA user_version = {version}")


def test_toft_doctor_gathers_it(lakes, capsys):
    keep(lakes, ("lake", {"table": "sales.gone"}), write("sales.a"))
    assert main(["--tenant", "t", "doctor"]) == 5
    said = capsys.readouterr().out
    assert CANT in said and "toft --tenant t pipeline show p" in said
