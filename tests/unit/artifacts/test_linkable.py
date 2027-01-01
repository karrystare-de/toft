"""`artifacts.linkable` (ticket 137): what the console offers behind a `[[` that is typed in a text:
the artifacts by their names, each with the link that leads to it and to no other."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from toft.core.mentions import mentions_in, readings
from toft.session import Session

from .conftest import as_, ok, reg


def doc(s: Session, name: str, **kw: Any) -> str:
    return reg(s, name, "document", "writer", **kw)


def linkable(s: Session, text: str = "", **kw: Any) -> dict[str, Any]:
    return ok(s.dispatch("artifacts.linkable", text=text, **kw))


def links(s: Session, text: str = "", **kw: Any) -> list[str]:
    return [one["link"] for one in linkable(s, text, **kw)["names"]]


@pytest.fixture
def p(s) -> Iterator[Session]:
    with Session("personal") as session:
        yield session


def test_every_type_is_offered_by_a_part_of_its_name_without_case_or_marks(s):
    ledger, soat = reg(s, "Customer ledger"), doc(s, "Đối soát doanh thu")
    reg(s, "Stock")
    found = linkable(s, "led")
    assert [(one["id"], one["type"], one["link"]) for one in found["names"]] == [
        (ledger, "report", "Customer ledger")
    ]
    assert links(s, "tomer") == ["Customer ledger"]  # inside a word too
    assert links(s, "doi SOAT") == ["Đối soát doanh thu"]
    assert linkable(s, "thu đối")["names"][0]["id"] == soat
    assert links(s, "nothing") == []


def test_it_is_the_name_that_is_looked_in_and_nothing_else(s):
    reg(s, "Stock", description="of the ledger", tags=["ledger"])
    assert links(s, "ledger") == []


def test_what_begins_so_comes_first_and_the_name_itself_before_all(s):
    for name in ("Orders", "All orders", "Reorders", "Orders of a year"):  # the newest last
        reg(s, name)
    assert links(s, "orders") == ["Orders", "Orders of a year", "All orders", "Reorders"]


def test_what_was_opened_last_comes_first_and_without_a_word_the_newest_after_it(s):
    old, *_ = [reg(s, f"Orders {n}") for n in range(4)]
    ok(s.dispatch("artifacts.visit", page=f"artifacts/{old}"))
    assert links(s, "orders")[0] == "Orders 0"
    assert links(s) == ["Orders 0", "Orders 3", "Orders 2", "Orders 1"]
    assert links(s, limit=2) == ["Orders 0", "Orders 3"]
    assert links(s, limit=1) == links(s, "orders", limit=1) == ["Orders 0"]  # of however many


def test_a_document_comes_before_another_of_the_same_rank(s):
    reg(s, "Plan of May")
    doc(s, "Plan of June")
    reg(s, "Plan of July")
    assert links(s, "plan")[0] == "Plan of June"


def test_of_two_with_one_name_each_is_written_so_that_it_is_the_one(s):
    report, document = reg(s, "Orders"), doc(s, "Orders")
    found = {one["id"]: one["link"] for one in linkable(s, "orders")["names"]}
    assert found == {document: "Orders", report: "report:Orders"}
    source = doc(s, "Source")
    for id_, link in found.items():
        (text,) = ok(s.dispatch("artifacts.mentioned", texts={source: [link]}))["texts"]
        assert text["means"][link]["id"] == id_


def test_one_that_no_link_could_lead_to_is_not_offered(s):
    first = reg(s, "09:00 Standup", "entry")
    reg(s, "09:00 Standup", "entry")
    assert [one["id"] for one in linkable(s, "standup")["names"]] == [first]


@pytest.mark.parametrize("name", ["C# notes", "a|b", "[draft] plan", "query:orders", "a\\b"])
def test_a_name_with_a_sign_of_a_link_in_it_leads_there(s, name):
    source, id_ = doc(s, "Source"), doc(s, name)
    (one,) = [one for one in linkable(s, name)["names"] if one["id"] == id_]
    (text,) = ok(s.dispatch("artifacts.mentioned", texts={source: [one["link"]]}))["texts"]
    assert text["means"][one["link"]]["id"] == id_


def test_a_type_before_the_name_offers_only_that_type(s):
    reg(s, "Orders")
    doc(s, "Orders by month")
    assert links(s, "report:ord") == ["Orders"]
    assert links(s, "document: ord") == ["Orders by month"]
    assert links(s, "table:ord") == []  # no type of anything here


def test_what_is_put_away_is_not_offered_and_a_new_one_neither(s):
    gone = doc(s, "Orders")
    ok(as_(s, "writer", "artifacts.set_status", id=gone, status="archived"))
    found = linkable(s, "ord")
    assert found["names"] == []
    assert found["new"] == {"title": "ord", "link": "ord"}
    found = linkable(s, "orders")  # it leads to the archived one
    assert [(one["id"], one["status"]) for one in found["names"]] == [(gone, "archived")]
    assert found["new"] is None


def test_what_is_in_the_trash_is_not_offered_and_a_new_one_of_its_name_is(s):
    gone = doc(s, "Orders")
    ok(as_(s, "writer", "artifacts.set_status", id=gone, status="archived", because="gone"))
    assert linkable(s, "orders") == {"names": [], "new": {"title": "orders", "link": "orders"}}
    assert linkable(s, "orders#Setup") == {"names": [], "new": None}


def test_a_section_or_other_words_behind_a_name_stay_as_they_are_typed(s):
    id_ = doc(s, "Orders")
    for typed in ("orders#The setup", "orders|the ord"):
        found = linkable(s, typed)
        assert [(one["id"], one["link"]) for one in found["names"]] == [(id_, typed)]
        assert found["new"] is None


def test_a_former_name_is_offered_by_what_it_is_called_now(s):
    id_ = doc(s, "Stock")
    ok(as_(s, "writer", "artifacts.rename", id=id_, name="Stock of today", expected="Stock"))
    ok(as_(s, "writer", "artifacts.rename", id=id_, name="Shelves", expected="Stock of today"))
    (one,) = linkable(s, "stock")["names"]
    assert (one["name"], one["link"]) == ("Shelves", "Shelves")


@pytest.mark.parametrize(
    ("typed", "title"),
    [
        ("Ora plan ", "Ora plan"),
        ("  Ora", "Ora"),
        ("", None),
        ("personal:Ora", None),  # a tenant writes nothing of personal's
        ("@last", None),
        ("x" * 201, None),
        (r"\[draft\]", "[draft]"),
        ("Q3 [draft]", "Q3 [draft]"),
        ("Q3\\", "Q3\\"),
        ("Ora|the plan", None),  # it would be called all of that
        ("Ora#Setup", None),
        ("C# notes", None),
    ],
)
def test_what_nothing_is_called_may_be_a_new_title(s, typed, title):
    new = linkable(s, typed)["new"]
    assert (new and new["title"]) == title
    if new:  # a text that has it leads there once it is made
        (one,) = mentions_in(f"[[{new['link']}]]")
        assert next(readings(one.link)).name == title


def test_the_text_s_own_artifact_is_not_offered(s):
    me = doc(s, "Orders")
    other = doc(s, "Orders of May")
    assert [one["id"] for one in linkable(s, "orders", but=me)["names"]] == [other]
    assert me not in [one["id"] for one in linkable(s, but=me)["names"]]
    assert linkable(s, "Orders", but=me)["new"] is None


def test_personal_s_are_offered_in_a_tenant_by_their_prefix(p, s):
    ours, theirs = doc(s, "Orders"), doc(p, "Orders mine")
    found = linkable(s, "orders")["names"]
    assert [(one["id"], one["link"], one["read_only"]) for one in found] == [
        (ours, "Orders", False),
        (f"personal:{theirs}", "personal:Orders mine", True),
    ]
    assert links(s, "personal:ord") == ["personal:Orders mine"]
    assert links(s, "")[-1] == "personal:Orders mine"  # the newest, and after the level's own
    assert links(p, "ord") == ["Orders mine"]  # no tenant's to personal


def test_nothing_of_another_tenant_is_offered(s):
    with Session("beta") as other:
        doc(other, "Orders of beta")
    assert links(s, "orders") == []


def test_behind_a_picture_s_sign_only_files_are_offered(s):
    file = reg(s, "plan.png", "library_file", "writer")
    doc(s, "plan.png")
    doc(s, "plan")
    assert [one["id"] for one in linkable(s, "plan", shown=True)["names"]] == [file]
    (one,) = linkable(s, "plan.png|a plan", shown=True)["names"]
    assert (one["id"], one["link"]) == (file, "plan.png|a plan")
    found = linkable(s, "nothing", shown=True)
    assert found == {"names": [], "new": None}
    assert links(s, "plan.png", shown=False) == ["plan.png", "library_file:plan.png"]


def test_what_is_typed_is_in_no_run(s):
    linkable(s, "hunter2-marker")
    listed = ok(s.dispatch("runs.list", all=True, limit=50))["runs"]
    assert "artifacts.linkable" not in [run["operation"] for run in listed]
