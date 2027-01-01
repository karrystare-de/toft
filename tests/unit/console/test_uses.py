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


def by(
    name: str,
    reads: tuple[str, ...] = (),
    writes: tuple[str, ...] = (),
    **through: tuple[str, ...],
) -> dict[str, Any]:
    ways = [{"table": k.replace("__", "."), "steps": list(v)} for k, v in through.items()]
    steps = {"reads": list(reads), "writes": list(writes), "through": ways}
    return {"id": f"ID-{name}", "name": name, **steps}


def found(
    *pipelines: dict[str, Any],
    may: tuple[str, ...] = (),
    contracts: dict[str, bool] | None = {},  # noqa: B006
    queries: dict[str, str | None] | None = {},  # noqa: B006
    **more: Any,
) -> dict[str, Any]:
    unread = [{"id": f"ID-{name}", "name": name} for name in may]
    looking = contracts and [{"table": k, "readable": v} for k, v in contracts.items()]
    looking = None if contracts is None else looking or []
    saved = queries and [{"id": f"ID-{k}", "name": k, "unsure": v} for k, v in queries.items()]
    saved = None if queries is None else saved or []
    uses = {"pipelines": list(pipelines), "may": unread, "contracts": looking, "queries": saved}
    return {USES: uses, **more}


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
        "toft can't tell whether a pipeline uses it: `old`.",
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


def test_a_contract_that_looks_at_the_table_is_told_too(start):
    """Its table takes no row once the other is gone, whoever writes it."""
    load = by("load", (), (), sales__facts=("store",), sales__days=("a", "b"))
    up = start(found(load, contracts={"sales.facts": True, "sales.days": True, "sales.bad": False}))
    said = [
        "One pipeline uses it: `load` writes `sales.facts`, whose contract looks at it, in step "
        "store, and writes `sales.days`, whose contract looks at it, in steps a, b.",
        "The contracts of `sales.facts`; `sales.days` look at it.",
        "toft can't read the contract of a table, which may look at it: `sales.bad`.",
    ]
    assert up.browser.get(f"{ACME}pipelines/uses?table=sales.orders").json()["said"] == said
    refused = (
        "A write to a table whose contract looks at it is refused until it is there again, unless "
        "the rule only warns."
    )
    fails = "A pipeline that reads it fails until it is there again."
    assert asks(up)[1:] == [*said, fails, refused]
    alone = asks(start(found(contracts={"sales.facts": True})))[1:]
    assert alone == ["The contract of `sales.facts` looks at it.", refused]
    unread = asks(start(found(contracts={"a.b": False, "a.c": False})))[1]
    assert unread == (
        "toft can't read the contracts of 2 tables, and each may look at it: `a.b`; `a.c`."
    )


def test_contracts_that_nobody_can_tell_of_are_no_none(start):
    up = start(found(contracts=None))
    unknown = "Whether the contract of another table looks at it is not known."
    said = up.browser.get(f"{ACME}pipelines/uses?table=personal:mine.days").json()
    assert (said["contracts"], said["said"]) == (None, [unknown])
    assert asks(up)[1:] == [unknown]


def test_a_saved_query_over_the_lakes_that_reads_it_is_told_too(start):
    up = start(found(queries={"of_a_day": None, "any_table": "by_value", "gone": "no_text"}))
    said = [
        "The saved query `of_a_day` reads it.",
        "The saved query `any_table` may read it: it gives a function a text or a bind that may "
        "name any table.",
        "The saved query `gone` may read it: its file is missing or was changed by hand, so toft "
        "can't read it.",
    ]
    told = up.browser.get(f"{ACME}pipelines/uses?table=sales.orders").json()
    assert (told["said"], [one["name"] for one in told["queries"]]) == (
        said, ["of_a_day", "any_table", "gone"],
    )  # fmt: skip
    fails = "A saved query that reads it fails until it is there again."
    assert asks(up)[1:] == [*said, fails]
    both = start(found(by("daily", ("orders",)), queries={"a": None, "b": None}))
    assert asks(both)[1:] == [
        "One pipeline uses it: `daily` reads it in step orders.",
        "The saved queries `a`; `b` read it.",
        "A pipeline or a saved query that reads it fails until it is there again.",
    ]
    by_value = asks(start(found(queries={"a": "by_value", "b": "by_value"})))[1]
    assert by_value == (
        "The saved queries `a`; `b` may read it: each gives a function a text or a bind that may "
        "name any table."
    )
    no_text = asks(start(found(queries={"a": "no_text", "b": "no_text"})))[1]
    assert no_text == (
        "The saved queries `a`; `b` may read it: the file of each is missing or was changed by "
        "hand, so toft can't read them."
    )


def test_saved_queries_that_nobody_can_tell_of_are_no_none(start):
    unknown = "Whether a saved query reads it is not known."
    assert asks(start(found(queries=None)))[1:] == [unknown]


LAKE = {"storage.show": {"id": "S", "name": "work/sales", "kind": "lake", "alias": "sales"}}


@pytest.mark.parametrize(
    ("operation", "params", "until", "own"),
    [
        ("storage.trash", {"scope": "work/sales"}, "until the lake is back", False),
        ("storage.mark", {"scope": "work/sales", "alias": "shop"}, "the new alias", True),
    ],
)
def test_the_question_before_a_lake_goes_or_is_called_another_names_who_uses_a_table_of_it(
    start, operation, params, until, own
):
    daily = by("daily", ("orders",), ("store",), sales__facts=("store",), hr__facts=("more",))
    contracts = {"sales.facts": True, "hr.facts": True}
    up = start(found(daily, contracts=contracts, **LAKE))
    pipelines, looking, fails, refused = asks(up, operation, **params)[-4:]
    assert pipelines == (
        "One pipeline uses it: `daily` reads a table of it in step orders, and writes a table of "
        "it in step store, and writes `hr.facts`, whose contract looks at a table of it, in step "
        "more."
    )
    # those of the lake's own tables go along to the trash, and are broken by another alias
    assert looking == (
        "The contracts of `sales.facts`; `hr.facts` look at a table of it."
        if own
        else "The contract of `hr.facts` looks at a table of it."
    )
    assert fails.startswith("A pipeline that uses one fails until") and until in fails
    assert "whose contract looks at one is refused until" in refused and until in refused
    assert [given for _, name, given in up.calls if name == USES] == [{"lake": "sales"}]
    reading = asks(start(found(queries={"of_a_day": None}, **LAKE)), operation, **params)[-2:]
    assert reading[0] == "The saved query `of_a_day` reads a table of it."
    assert reading[1].startswith("A saved query that uses one fails until") and until in reading[1]
    many = [by(f"p{n}", ("s1",)) for n in range(7)]
    sentence = asks(start(found(*many, **LAKE)), operation, **params)[-2]
    assert "`p4`" in sentence and "`p5`" not in sentence and sentence.endswith("; and 2 more.")


@pytest.mark.parametrize(
    ("operation", "params", "kind"),
    [
        ("storage.trash", {"scope": "work/raw"}, "files"),
        ("storage.trash", {"scope": "work/sales", "path": "a.csv"}, "lake"),
        ("storage.trash", {"scope": "work/sales", "dry_run": "true"}, "lake"),
        ("storage.mark", {"scope": "work/sales", "alias": "sales"}, "lake"),
        ("storage.mark", {"scope": "work/sales", "status": "done"}, "lake"),
    ],
)
def test_what_leaves_every_table_where_it_is_asks_nothing_of_the_pipelines(
    start, operation, params, kind
):
    row = {**LAKE["storage.show"], "kind": kind}
    up = start(found(by("daily", ("orders",)), **{"storage.show": row}))
    said = begin(up.browser, operation, **params).json()
    assert not any("pipeline" in sentence for sentence in said["asks"])
    assert USES not in [name for _, name, _ in up.calls]


def test_what_can_t_be_looked_up_is_said_in_the_question(start):
    broken = failed(USES, "CATALOG_CORRUPT", ErrorCategory.RESOURCE)
    for operation, params in (
        ("dataset.drop", {"table": "sales.orders"}),
        ("query.rename", {"name": "a", "to": "b"}),
    ):
        said = asks(start({USES: broken}), operation, **params)
        assert said[-1].startswith("Whether a pipeline uses it is not known: ")
        assert "CATALOG_CORRUPT" in said[-1]
    gone = failed("storage.show", "SCOPE_NOT_FOUND", ErrorCategory.NOT_FOUND)
    said = asks(start({"storage.show": gone}), "storage.trash", scope="work/sales")
    assert "is not known" in said[-1] and "SCOPE_NOT_FOUND" in said[-1]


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
    unread, fails = asks(start(found(may=("a", "b"))))[1:]
    assert unread == "toft can't tell whether 2 pipelines use it: `a`; `b`."
    assert fails == "A pipeline that reads it fails until it is there again."
