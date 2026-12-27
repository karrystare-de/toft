"""`artifacts.near_names` (ticket 137): what a link that leads nowhere was meant to lead to, by how
its name is written: the names nearest to it, each with the link that leads there."""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

import pytest

from toft.artifacts.spelling import Spelled
from toft.session import Session

from .conftest import err, ok, reg


def near(s: Session, *names: str, **kw: Any) -> dict[str, list[str]]:
    said = ok(s.dispatch("artifacts.near_names", names=list(names), **kw))["near"]
    return {name: [one["link"] for one in its] for name, its in said.items()}


@pytest.fixture
def p(s) -> Iterator[Session]:
    with Session("personal") as session:
        yield session


NAMES = [
    "Customer ledger",
    "Customer list",
    "Orders",
    "Orders by month",
    "Đối soát doanh thu",
    "Q1",
]


@pytest.mark.parametrize(
    ("wrong", "right"),
    [
        ("Custmer ledger", ["Customer ledger", "Customer list"]),
        ("customer ledgers", ["Customer ledger", "Customer list"]),
        ("ledger customer", ["Customer ledger", "Customer list"]),
        ("Order", ["Orders", "Orders by month"]),
        ("Doi soat doanh so", ["Đối soát doanh thu"]),
        ("Orders by week", ["Orders by month", "Orders"]),
        ("Zebra", []),
        ("Q2", []),
        ("C", []),  # one letter is near to everything
        ("", []),
        ("%", []),
    ],
)
def test_the_nearest_by_spelling_come_first_and_what_is_far_not_at_all(wrong, right):
    assert [NAMES[at] for at in Spelled(NAMES).near(wrong, 3)] == right


def test_each_comes_with_the_link_that_leads_there(s, p):
    ledger = reg(s, "Ledger", "document", "writer")
    reg(s, "Ledger")
    mine = reg(p, "Ledger book")
    said = ok(s.dispatch("artifacts.near_names", names=["Ledgr", "Stock"]))["near"]
    assert said["Stock"] == []
    first, second, third = said["Ledgr"]
    assert (first["id"], first["link"], first["level"]) == (ledger, "Ledger", "tenant")
    assert (second["type"], second["link"]) == ("report", "report:Ledger")
    assert (third["id"], third["link"]) == (f"personal:{mine}", "personal:Ledger book")


def test_the_same_name_at_the_other_level_or_of_another_type_is_the_nearest(s, p):
    reg(p, "Stock")
    reg(s, "Stocks")
    assert near(s, "Stock") == {"Stock": ["personal:Stock", "Stocks"]}


def test_one_put_away_is_not_offered_nor_anything_but_a_file_for_what_is_shown(s):
    old = reg(s, "Plan one")
    ok(s.dispatch("artifacts.set_status", id=old, status="archived"))
    reg(s, "Plan two.png", "library_file", "writer")
    reg(s, "Plan two")
    assert near(s, "Plan on") == {"Plan on": ["Plan two", "Plan two.png"]}
    assert near(s, "Plan twoo.png", shown=True) == {"Plan twoo.png": ["Plan two.png"]}


def test_the_text_s_own_artifact_is_not_offered_and_the_next_one_is(s):
    own = reg(s, "Orders", "document", "writer")
    for name in ("Orders 1", "Orders 2", "Orders 3"):
        reg(s, name)
    assert near(s, "Ordrs")["Ordrs"][0] == "Orders"
    others = near(s, "Ordrs", but=own)["Ordrs"]
    assert (sorted(others), len(others)) == (["Orders 1", "Orders 2", "Orders 3"], 3)


def test_many_are_asked_for_at_once_and_no_more_than_that(s):
    reg(s, "Orders")
    assert set(near(s, *(f"Order {n}" for n in range(50)))) == {f"Order {n}" for n in range(50)}
    err(s.dispatch("artifacts.near_names", names=["x"] * 51), "INVALID_PARAMS")


def test_it_is_quick_among_many_whatever_the_names_are():
    names = [f"Report {n} of the monthly orders of customer {n % 97}" for n in range(20_000)]
    names += ["a" * 200] * 2_000
    began = time.process_time()
    spelled = Spelled(names)
    for n in range(50):
        assert len(spelled.near(f"Reprt {n} of teh monthly orders of customer {n}", 3)) == 3
    spelled.near("a" * 199, 3)
    assert time.process_time() - began < 10
