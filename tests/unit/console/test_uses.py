"""Which pipelines use a table or a query, as a page and a question say it (ticket 129). The worst
would be a question that leaves one out."""

from __future__ import annotations

from typing import Any

import pytest

from toft.core.errors import ErrorCategory

from .conftest import failed
from .test_commands import begin

ACME = "/api/levels/acme/"
USES = "pipeline.uses"


def by(name: str, reads: tuple[str, ...] = (), writes: tuple[str, ...] = ()) -> dict[str, Any]:
    return {"id": f"ID-{name}", "name": name, "reads": list(reads), "writes": list(writes)}


def found(*pipelines: dict[str, Any], may: tuple[str, ...] = ()) -> dict[str, Any]:
    unread = [{"id": f"ID-{name}", "name": name} for name in may]
    return {USES: {"pipelines": list(pipelines), "may": unread}}


def asks(up: Any, operation: str = "dataset.drop", **params: Any) -> list[str]:
    said = begin(up.browser, operation, **(params or {"table": "sales.orders"})).json()
    assert said["problems"] == []
    return said["asks"]


def test_a_page_gets_the_pipelines_of_a_table_and_of_a_query(start):
    daily, load = by("daily", ("orders",)), by("load", ("s1", "s2"), ("store",))
    up = start(found(daily, load, may=("old",)))
    said = up.browser.get(f"{ACME}pipelines/uses?table=sales.orders").json()
    assert (said["pipelines"], [one["name"] for one in said["may"]]) == ([daily, load], ["old"])
    assert said["said"] == [
        "2 pipelines use it: `daily` reads it in step orders; `load` reads it in steps s1, s2, "
        "and writes it in step store.",
        "toft can't read a pipeline that may use it: `old`.",
    ]
    said = up.browser.get(f"{ACME}pipelines/uses?query=orders_of").json()["said"]
    assert said[0].startswith("2 pipelines use it: `daily` runs it in step orders; `load` runs ")
    asked = [params for how, operation, params in up.calls if operation == USES]
    assert asked == [{"table": "sales.orders"}, {"query": "orders_of"}]
    assert {how for how, *_ in up.calls} == {"read"}


def test_none_is_nothing_to_say(start):
    said = start(found()).browser.get(f"{ACME}pipelines/uses?table=sales.orders").json()
    assert (said["pipelines"], said["may"], said["said"]) == ([], [], [])


def test_the_question_before_a_drop_names_the_pipelines_and_what_comes_of_it(start):
    own = asks(start(found()))
    assert len(own) == 1
    up = start(found(by("daily", ("orders",))))
    said = asks(up)
    assert said == [
        *own,
        "One pipeline uses it: `daily` reads it in step orders.",
        "A pipeline that reads it fails until it is there again.",
    ]
    assert {how for how, *_ in up.calls} == {"read"}
    begun = begin(up.browser, "dataset.drop", "k2", said, table="sales.orders").json()
    assert begun["started"] and begun["asks"] == []


def test_a_pipeline_that_came_meanwhile_is_asked_about_again(start):
    now: list[dict[str, Any]] = [by("daily", ("orders",))]
    up = start({USES: lambda session, **_: found(*now)[USES]})
    said = asks(up)
    now.append(by("weekly", ("s1",)))
    again = begin(up.browser, "dataset.drop", "k2", said, table="sales.orders").json()
    assert again["started"] is None and "`weekly`" in again["asks"][1]


@pytest.mark.parametrize(
    ("operation", "params", "asked"),
    [
        ("query.rename", {"name": "orders_of", "to": "orders_from"}, {"query": "orders_of"}),
        ("dataset.drop", {"table": "sales.orders"}, {"table": "sales.orders"}),
    ],
)
def test_a_rename_of_a_query_and_a_drop_ask_when_a_pipeline_uses_it(
    start, operation, params, asked
):
    up = start(found(by("daily", ("db",))))
    said = asks(up, operation, **params)
    does = "runs" if "query" in asked else "reads"
    assert f"One pipeline uses it: `daily` {does} it in step db." in said
    assert [given for _, name, given in up.calls if name == USES] == [asked]
    begun = begin(start(found()).browser, "query.rename", name="a", to="b").json()
    assert begun["started"] and begun["asks"] == []  # as before, when none does


def test_what_can_t_be_looked_up_is_said_in_the_question(start):
    broken = failed(USES, "CATALOG_CORRUPT", ErrorCategory.RESOURCE)
    for operation, params in (
        ("dataset.drop", {"table": "sales.orders"}),
        ("query.rename", {"name": "a", "to": "b"}),
    ):
        said = asks(start({USES: broken}), operation, **params)
        assert said[-1].startswith("Whether a pipeline uses it is not known: ")
        assert "CATALOG_CORRUPT" in said[-1]


def test_a_dry_run_and_other_calls_ask_nothing_of_the_pipelines(start):
    up = start(found(by("daily", ("orders",))))
    dry = begin(up.browser, "dataset.drop", table="sales.orders", dry_run="true").json()
    assert dry["started"] and dry["asks"] == []
    begin(up.browser, "query.save", "k2", name="a", sql="select 1", engine="sqlite")
    assert USES not in [operation for _, operation, _ in up.calls]


def test_a_form_s_no_for_the_dry_run_is_none(start):
    up = start(found(by("daily", ("orders",))))
    assert any("`daily`" in said for said in asks(up, table="sales.orders", dry_run="false"))


def test_a_question_names_five_and_says_how_many_more(start):
    many = [by(f"p{n}", ("s1",)) for n in range(7)]
    sentence = asks(start(found(*many)))[1]
    assert sentence.startswith("7 pipelines use it: `p0` ")
    assert "`p4`" in sentence and "`p5`" not in sentence and sentence.endswith("; and 2 more.")
    unread = asks(start(found(may=("a", "b"))))[1]
    assert unread == "toft can't read 2 pipelines, and each may use it: `a`; `b`."
