"""What Ctrl+K and screen 4 find, as their pages ask for it (ticket 52): the artifacts by what they
are called and the documents by their text, in one list, with recording off; and what a `[[link]]`
in a document names."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from typing import Any
from urllib.parse import quote

import deltalake
import pyarrow as pa
import pytest

from toft.console.columns import _Level
from toft.contracts import Issue
from toft.core.errors import ErrorCategory
from toft.core.tenant import toft_home
from toft.session import Session

from .conftest import FakeSession, failed, result

ACME = "/api/levels/acme/"
D = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"


def artifact(id_: str, **more: Any) -> dict[str, Any]:
    return {
        "id": id_, "type": "scope", "name": f"name {id_}", "level": "tenant", "status": "active",
        "snippet": f"name **{id_}**", "kind": None, "stage": None, "tags": "", "read_only": False,
        "updated_at": "2026-12-01",
    } | more  # fmt: skip


def document(id_: str, **more: Any) -> dict[str, Any]:
    return {
        "id": id_, "title": f"title {id_}", "kind": "note", "snippet": f"text **{id_}**",
        "tags": ["a", "b/c"], "stage": None, "status": "active", "updated": "2026-12-02",
        "level": "tenant",
    } | more  # fmt: skip


def both(artifacts: list, documents: list) -> dict[str, Any]:
    return {
        "artifacts.search": lambda s, limit, **p: {"artifacts": artifacts[:limit]},
        "docs.search": lambda s, limit, **p: {"documents": documents[:limit]},
    }


def found(up, query: str = "text=q") -> dict[str, Any]:
    said = up.browser.get(f"{ACME}search?{query}")
    assert said.status == 200, said.text
    return said.json()


def ids(said: dict[str, Any]) -> list[str]:
    return [one["id"] for one in said["artifacts"]]


def test_both_searches_are_asked_with_the_same_filters_and_recording_off(start):
    up = start(both([], []))
    query = "text=q&part=true&kind=note&tags=a,b&level=tenant&stage=captured&since=7d&before=1d"
    query += "&unsorted=true"
    given = {"text": "q", "part": "true", "kind": "note", "tags": "a,b", "level": "tenant",
             "stage": "captured", "since": "7d", "before": "1d", "date": "created",
             "unsorted": "true"}  # fmt: skip
    found(up, f"{query}&date=created&type=document&limit=8")
    assert up.session("acme").calls == [
        ("read", "artifacts.search", {**given, "type": "document", "wide": True, "limit": 9}),
        ("read", "docs.search", {**given, "limit": 9}),
    ]


def test_a_search_for_another_type_asks_no_document(start):
    up = start(both([artifact("A")], [document("D")]))
    assert ids(found(up, "text=q&type=scope")) == ["A"]
    assert [call[1] for call in up.session("acme").calls] == ["artifacts.search"]


def test_the_two_are_one_list_and_what_both_found_is_in_it_once(start):
    up = start(both([artifact("A"), artifact("D", type="document")],
                    [document("D"), document("personal:E", level="personal")]))  # fmt: skip
    said = found(up)
    assert ids(said) == ["A", "D", "personal:E"] and not said["more"] and said["warnings"] == []
    assert "in_text" not in said["artifacts"][0]
    both_ways = said["artifacts"][1]
    assert (both_ways["snippet"], both_ways["in_text"]) == ("text **D**", True)
    assert said["artifacts"][2] == artifact(
        "personal:E", type="document", name="title personal:E", level="personal", kind="note",
        snippet="text **personal:E**", tags="a, b/c", updated_at="2026-12-02", read_only=True,
        in_text=True,
    )  # fmt: skip


def test_a_document_that_shows_no_line_of_its_text_opens_where_it_was_left(start):
    up = start(both([artifact("A", type="document")], [document(x, snippet="") for x in "AB"]))
    assert [one["in_text"] for one in found(up)["artifacts"]] == [False, False]


@pytest.mark.parametrize(
    ("named", "said", "limit", "shown", "more"),
    [(20, 20, 8, (4, 4), True), (20, 2, 8, (6, 2), True), (2, 20, 8, (2, 6), True),
     (4, 4, 8, (4, 4), False), (3, 0, 8, (3, 0), False), (0, 9, 8, (0, 8), True),
     (3, 3, 5, (3, 2), True), (1, 1, 1, (1, 0), True)],
)  # fmt: skip
def test_a_short_list_has_room_for_both(start, named, said, limit, shown, more):
    up = start(both([artifact(f"A{i}") for i in range(named)],
                    [document(f"D{i}") for i in range(said)]))  # fmt: skip
    answer = found(up, f"text=q&limit={limit}")
    kinds = [one[0] for one in ids(answer)]
    assert (kinds.count("A"), kinds.count("D")) == shown and answer["more"] is more
    assert kinds == sorted(kinds)


def test_one_that_fails_leaves_the_others_and_says_what_is_missing(start):
    stale = ("SEARCH_INDEX_STALE", ErrorCategory.RESOURCE, "it is damaged", "Make it again.")
    up = start(both([artifact("A")], []) | {"docs.search": failed("docs.search", *stale)})
    said = found(up)
    assert ids(said) == ["A"]
    (warning,) = said["warnings"]
    assert warning["code"] == "SEARCH_INDEX_STALE" and warning["hint"] == "Make it again."
    assert "without the documents that say it in their text" in warning["message"]
    up = start(both([], [document("D")]) | {"artifacts.search": failed("artifacts.search", *stale)})
    said = found(up)
    assert (
        ids(said) == ["D"] and "without what matches by its name" in said["warnings"][0]["message"]
    )
    up = start({"artifacts.search": failed("artifacts.search", *stale),
                "docs.search": failed("docs.search", *stale)})  # fmt: skip
    assert up.browser.get(f"{ACME}search?text=q").error["code"] == "SEARCH_INDEX_STALE"
    only = up.browser.get(f"{ACME}search?text=q&type=scope")
    assert only.error["code"] == "SEARCH_INDEX_STALE"


def test_what_either_says_besides_is_told(start):
    left_out = Issue("CATALOG_OUTDATED", "personal's documents are left out", "Bring it in.")
    said = result("docs.search", {"documents": []}, warnings=(left_out,))
    up = start(both([], []) | {"docs.search": said})
    assert [one["code"] for one in found(up)["warnings"]] == ["CATALOG_OUTDATED"]


def test_a_kind_no_document_has_is_no_failure(start):
    unknown = failed("docs.search", "KIND_UNKNOWN", ErrorCategory.INVALID_INPUT)
    up = start(both([artifact("A")], []) | {"docs.search": unknown})
    said = found(up, "text=q&kind=project")
    assert ids(said) == ["A"] and said["warnings"] == []


def test_global_is_told_how_many_match_and_never_which(start):
    up = start(both([artifact(f"secret plan {i}") for i in range(60)],
                    [document(f"secret plan {i}") for i in range(30, 70)]))  # fmt: skip
    said = up.browser.get(f"{ACME}search/matches?text=plan")
    assert said.json() == {"artifacts": 70, "more": False, "warnings": []}
    up = start(both([artifact(f"{i}") for i in range(300)], [document("D")]))
    said = up.browser.get(f"{ACME}search/matches?text=plan")
    assert said.json() == {"artifacts": 100, "more": True, "warnings": []}


# -- over toft's own sessions ----------------------------------------------------------------------


def runs(level: str) -> int:
    with Session(level, record=False, runs=False) as s:
        return len(s.dispatch("runs.list", all=True, limit=1000).report["runs"])


@pytest.fixture
def made(real) -> dict[str, str]:
    """A document of acme that names one of personal's and one of its own."""
    ids = {}
    with Session("personal") as s:
        made = s.dispatch("docs.new", title="Mine", text="zebra of mine")
        ids["mine"] = made.raise_for_error().report["id"]
    with Session("acme") as s:
        for title, text in (("Orders", "## Set up\n\nA zebra"), ("A", "[[Orders]]")):
            made = s.dispatch("docs.new", title=title, text=text)
            ids[title] = made.raise_for_error().report["id"]
    return ids


def test_searching_as_the_owner_types_and_following_a_link_add_no_run(real, made):
    before = runs("acme")
    for typed in ("z", "ze", "zeb"):
        said = real.get(f"{ACME}search?text={typed}&part=true&limit=8").json()
    snippets = {one["name"]: one["snippet"] for one in said["artifacts"]}
    assert snippets == {"Orders": "## Set up A **zebra**", "personal:Mine": "**zebra** of mine"}
    assert real.get(f"{ACME}search/matches?text=zeb&part=true").json()["artifacts"] == 2
    real.post(f"{ACME}documents/{made['A']}/follow", {"target": "Orders"})
    assert runs("acme") == before


def test_what_a_link_may_name_is_asked_as_it_is_typed_and_adds_no_run(real, made):
    before = runs("acme")

    def offered(text: str, level: str = "acme", **more: Any) -> tuple[list[str], str | None]:
        at = f"/api/levels/{level}/documents/{made['A']}/linkable"
        said = real.post(at, {"text": text, **more})
        assert said.status == 200, said.text
        new = said.json()["new"]
        return [one["link"] for one in said.json()["names"]], new and new["title"]

    assert offered("") == (["Orders", "personal:Mine"], None)  # and not A itself, whose text it is
    assert offered("o") == (["Orders"], "o")
    assert offered("ORDERS") == (["Orders"], None)
    assert offered("O", shown=True) == ([], None)
    assert offered("Order", level="beta") == ([], "Order")
    assert offered("@last") == ([], None)  # it is text, and never a word of a console: no title
    assert runs("acme") == before


def test_a_link_says_what_it_names(real, made):
    def names(target: str, doc: str = made["A"], level: str = "acme") -> Any:
        said = real.post(f"/api/levels/{level}/documents/{doc}/follow", {"target": target})
        assert said.status == 200, said.text
        return said.json()["names"]

    orders = names("orders#Set up")
    assert (orders["id"], orders["type"], orders["heading"]) == (
        made["Orders"], "document", "Set up",
    )  # fmt: skip
    assert names("personal:Mine")["id"] == f"personal:{made['mine']}"
    assert names("Mine") is None and names("") is None
    assert names("Mine", f"personal:{made['mine']}")["id"] == f"personal:{made['mine']}"
    assert names("Orders", made["mine"], "personal") is None  # personal learns of no tenant's
    assert names("Orders", D) is None


# -- the SQL of queries, tasks, and the columns of tables ----------------------------------------


def query(id_: str, **more: Any) -> dict[str, Any]:
    return {
        "id": id_, "name": f"name {id_}", "engine": "oracle", "rev": 3, "description": None,
        "tags": ["a", "b/c"], "updated": "2026-12-03", "line": 12, "in_line": f"FROM **{id_}**",
        "snippet": f"SELECT 1 FROM **{id_}** WHERE", "added": 1, "removed": 0, "changed": "x",
    } | more  # fmt: skip


def task(id_: str, **more: Any) -> dict[str, Any]:
    return {
        "id": id_, "title": f"title {id_}", "status": "open", "due": "2026-12-24", "late": False,
        "priority": "high", "snippet": f"ask **{id_}**", "tags": ["a"], "closed_at": None,
        "level": "tenant", "read_only": False, "updated": "2026-12-04",
    } | more  # fmt: skip


def told(up, source: str, query_: str = "text=q") -> dict[str, Any]:
    said = up.browser.get(f"{ACME}search/{source}?{query_}")
    assert said.status == 200, said.text
    return said.json()


def calls(up) -> list[tuple[str, dict[str, Any]]]:
    """What was asked, in whichever session: each of these has a reader of its own."""
    assert {how for how, _, _ in up.calls} <= {"read"}
    return [(operation, params) for _, operation, params in up.calls]


def test_the_sql_of_queries_is_looked_into_and_each_says_the_line(start):
    up = start({"query.search": lambda s, limit, **p: {"queries": [
        query("Q"), query("personal:R", in_line=None, line=None)][:limit]}})  # fmt: skip
    said = told(up, "sql", "text=q&part=true&limit=4")
    assert calls(up) == [
        ("query.search", {"text": "q", "part": "true", "sql": True, "wide": True, "limit": 5})
    ]
    assert said == {
        "artifacts": [
            artifact("Q", type="query", snippet="FROM **Q**", line=12, tags="a, b/c",
                     updated_at="2026-12-03"),
            artifact("personal:R", type="query", snippet="SELECT 1 FROM **personal:R** WHERE",
                     line=None, tags="a, b/c", updated_at="2026-12-03", level="personal",
                     read_only=True),
        ],
        "more": False,
        "warnings": [],
    }  # fmt: skip
    assert told(up, "sql", "text=q&limit=1")["more"] is True


def test_tasks_are_found_and_each_says_how_far_it_is(start):
    done = task("T", status="done", due=None, snippet=None)
    up = start({"work.search": lambda s, limit, **p: {"tasks": [task("S"), done][:limit]}})
    said = told(up, "tasks", "text=q&part=true&limit=4")
    assert calls(up) == [("work.search", {"text": "q", "part": "true", "limit": 5})]
    of = {"type": "task", "tags": "a", "updated_at": "2026-12-04"}
    assert said["artifacts"] == [
        artifact("S", **of, name="title S", snippet="ask **S**",
                 task={"status": "open", "due": "2026-12-24", "late": False}),
        artifact("T", **of, name="title T", snippet="",
                 task={"status": "done", "due": None, "late": False}),
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("source", "type_", "operation"),
    [("sql", "query", "query.search"), ("tasks", "task", "work.search"),
     ("columns", "lake_table", "dataset.tables")],
)  # fmt: skip
def test_a_filter_by_another_type_asks_nothing_of_it(start, source, type_, operation):
    up = start({})
    said = told(up, source, "text=q&type=document")
    assert said["artifacts"] == [] and calls(up) == []
    told(up, source, f"text=q&type={type_}")
    assert calls(up)[0][0] == operation


@pytest.mark.parametrize(
    "given",
    [{"kind": "note"}, {"stage": "captured"}, {"tags": "a,b"},
     {"since": "7d", "date": "created"}, {"before": "1d"}, {"unsorted": "true"}],
)  # fmt: skip
def test_the_page_s_filters_hold_for_them_too(start, given):
    """`artifacts` knows what has a kind, a stage, a tag or a day: a query has no kind."""
    asks = "&".join(["text=q", *(f"{k}={v}" for k, v in given.items())])
    left = {"artifacts": [artifact("B")]}
    up = start({"query.search": {"queries": [query("B")]}, "artifacts.find": left})
    assert [one["id"] for one in told(up, "sql", asks)["artifacts"]] == ["B"]
    ((first, filters), (then, among)) = calls(up)
    assert first == "artifacts.find" and filters.items() >= {**given, "type": "query"}.items()
    # it is looked for among those alone: else the best thousand of others would leave it out
    assert then == "query.search" and among["ids"] == ["B"] and among["limit"] == 51
    up = start({"artifacts.find": {"artifacts": []}})
    assert told(up, "sql", asks)["artifacts"] == [] and len(calls(up)) == 1


def test_a_filter_finds_the_one_that_many_others_stand_before(real):
    with Session("acme") as s:
        for n in range(4):
            s.dispatch("work.create", title=f"Ask the customer {n}").raise_for_error()
            sql = "SELECT a FROM customer"
            s.dispatch("query.save", name=f"q{n}", sql=sql, engine="sqlite").raise_for_error()
        for name in ("Ask the customer 3", "q3"):
            s.dispatch("artifacts.tag", id=name, tags=["finance"]).raise_for_error()
    for source, name in (("tasks", "Ask the customer 3"), ("sql", "q3")):
        said = real.get(f"{ACME}search/{source}?text=customer&tags=finance&limit=1").json()
        assert [one["name"] for one in said["artifacts"]] == [name] and not said["more"]
    said = real.get(f"{ACME}search/matches?text=customer&tags=finance").json()
    assert said["artifacts"] == 2


LAKE = {
    "dataset.tables": {"tables": [
        {"table": "sales.orders", "artifact_id": "O"},
        {"table": "sales.other", "artifact_id": None},
    ]},
    "dataset.columns": lambda s, tables, marks: {"left": [], "tables": [
        {"table": name, "mark": "1", "problem": None,
         "columns": [["id", "int64"], ["customer_id", "string"], ["customer", "string"],
                     ["old_customer", "string"], ["customer_2", "string"]]}
        for name in tables]},
}  # fmt: skip


def test_a_table_is_found_by_a_column_and_says_its_type(start):
    up = start({**LAKE, "personal:dataset.tables": {"tables": [
        {"table": "mine.orders", "artifact_id": "M"}]},
        "personal:dataset.columns": LAKE["dataset.columns"]})  # fmt: skip
    said = told(up, "columns", "text=orders.customer_i&part=true&limit=4")
    first, second = said["artifacts"]
    assert first == artifact(
        "O", type="lake_table", name="sales.orders", snippet="**customer_id**", tags="",
        updated_at=None, columns=[{"name": "customer_id", "type": "string"}], more_columns=0,
        marks={"name": ["orders"], "columns": ["customer_i"]},
    )  # fmt: skip
    assert (second["id"], second["name"], second["level"], second["read_only"]) == (
        "personal:M", "personal:mine.orders", "personal", True,
    )  # fmt: skip
    assert (said["left"], said["lost"]) == (0, 0) and said["at"]
    said = told(up, "columns", "text=customer&limit=1")
    (one,) = said["artifacts"]
    assert [column["name"] for column in one["columns"]] == [
        "customer",
        "customer_id",
        "customer_2",
    ]
    assert one["more_columns"] == 1 and said["more"] is True


@pytest.mark.parametrize("typed", ["sales.other", "other", "Sales.Oth", "other sales"])
def test_a_table_that_toft_did_not_write_is_found_by_its_name_and_says_its_first_columns(
    start, typed
):
    """No artifact names it, so nothing else finds it by that."""
    said = told(start(LAKE), "columns", f"text={quote(typed)}&part=true")
    (one,) = said["artifacts"]
    assert (one["id"], one["name"], one["type"]) == (None, "sales.other", "lake_table")
    assert [column["name"] for column in one["columns"]] == ["id", "customer_id", "customer"]
    assert (one["more_columns"], one["snippet"]) == (2, "")


def test_the_columns_are_looked_at_before_anything_is_typed(start):
    up = start(LAKE)
    said = told(up, "columns", "")
    assert (said["artifacts"], said["left"], said["warnings"]) == ([], 0, [])
    asked = len(calls(up))
    assert told(up, "columns", "text=customer")["artifacts"]
    assert len(calls(up)) == asked  # what is known answers
    assert told(up, "columns", "text=.")["artifacts"] == []


def test_tables_there_is_no_room_for_are_said_and_not_left_out_in_silence(start, monkeypatch):
    monkeypatch.setattr("toft.console.columns.NAMES", 5)
    up = start(LAKE)
    assert told(up, "columns", "")["warnings"] == []
    said = told(up, "columns", "text=customer")
    assert [one["name"] for one in said["artifacts"]] == ["sales.orders"]
    (warning,) = said["warnings"]
    assert warning["code"] == "COLUMNS_NOT_KEPT" and "of 1 table is" in warning["message"]
    assert "Lakes page" in warning["hint"]


@pytest.mark.parametrize(
    "typed",
    ['"customer_id"', "customer_id,", "[customer_id]", "(customer_id)", "customer_id =",
     "customer_id*", '"sales"."orders"."customer_id"'],
)  # fmt: skip
def test_a_column_that_was_copied_out_of_sql_is_found(start, typed):
    said = told(start(LAKE), "columns", f"text={quote(typed)}&part=true")
    assert said["artifacts"][0]["name"] == "sales.orders"
    assert said["artifacts"][0]["snippet"] == "**customer_id**"


@pytest.mark.parametrize("typed", ["o.customer_id", "x.customer_id", '"o"."customer_id",'])
def test_an_alias_before_a_column_is_no_word_that_is_looked_for(start, typed):
    said = told(start(LAKE), "columns", f"text={quote(typed)}&part=true")
    assert [one["name"] for one in said["artifacts"]] == ["sales.orders", "sales.other"]
    for one in said["artifacts"]:
        assert [column["name"] for column in one["columns"]] == ["customer_id"]
        assert one["marks"] == {"name": [], "columns": ["customer_id"]}


@pytest.mark.parametrize(
    "typed",
    ["customer_id = 1", "customer_id=1", "where o.customer_id = 1 and o.id > 2.5",
     "customer_id = 'orders of 2026'", "customer_id in (1, 2)", "o.customer_id = x.id",
     "customer_id = :old_customer", "customer_id is not null", "customer_id =",
     '"CUSTOMER_ID" = 1', 'O."Cüstomer_Id" = 1'],
)  # fmt: skip
def test_a_condition_that_was_copied_out_of_sql_finds_the_tables_by_its_names(start, typed):
    said = told(start(LAKE), "columns", f"text={quote(typed)}&part=true")
    assert [one["name"] for one in said["artifacts"]] == ["sales.orders", "sales.other"]
    for one in said["artifacts"]:
        assert one["marks"]["name"] == [] and "customer_id" in one["marks"]["columns"]
        assert {*one["marks"]["columns"]} <= {"customer_id", "id"}


def test_the_two_sides_of_a_join_may_be_of_two_tables(start):
    columns = {"sales.orders": [["customer_id", "string"]], "sales.other": [["region", "string"]]}
    up = start(LAKE | {"dataset.columns": lambda s, tables, marks: {"left": [], "tables": [
        {"table": name, "mark": "1", "problem": None, "columns": columns[name]}
        for name in tables]}})  # fmt: skip
    said = told(up, "columns", f"text={quote('o.customer_id = r.region')}")
    assert [one["name"] for one in said["artifacts"]] == ["sales.orders", "sales.other"]
    assert told(up, "columns", f"text={quote('o.customer_id r.region')}")["artifacts"] == []


@pytest.mark.parametrize("typed", ["1 = 1", "'customer_id' = 1", "=", "region = 'customer_id'"])
def test_a_value_finds_no_table(start, typed):
    assert told(start(LAKE), "columns", f"text={quote(typed)}&part=true")["artifacts"] == []


@pytest.mark.parametrize(("typed", "finds"), [("1.2", 0), ("2.", 2), ("..", 0), (".", 0)])
def test_the_dot_of_a_number_parts_no_names(start, typed, finds):
    said = told(start(LAKE), "columns", f"text={quote(typed)}&part=true")
    assert len(said["artifacts"]) == finds  # `customer_2` holds no 1.2, and `1` is no alias


def test_what_is_wrong_with_a_lake_is_not_said_to_who_looks_for_a_column(start):
    """The Lakes page says it: here it would name what nobody asked for."""
    odd = Issue("TABLE_IS_LINK", "sales.odd is a link", "Look at it.")
    tables = result("dataset.tables", LAKE["dataset.tables"], warnings=(odd,))
    up = start({**LAKE, "dataset.tables": tables, "personal:dataset.tables": tables,
                "personal:dataset.columns": LAKE["dataset.columns"]})  # fmt: skip
    said = told(up, "columns", "text=customer")
    assert len(said["artifacts"]) == 4 and said["warnings"] == []


def test_it_is_not_all_while_another_page_still_lists_the_tables_of_personal(start):
    up = start(LAKE)
    listing = up.console.columns._levels["personal"] = _Level()
    with listing.turn:
        said = told(up, "columns", "text=customer")
        assert len(said["artifacts"]) == 2 and (said["left"], said["at"]) == (None, None)
    said = told(up, "columns", "text=customer")
    assert said["left"] == 0 and said["at"]


def test_a_table_with_no_artifact_is_found_and_no_filter_keeps_it(start):
    up = start({**LAKE, "artifacts.find": {"artifacts": [artifact("O")]}})
    names = [one["name"] for one in told(up, "columns", "text=customer")["artifacts"]]
    assert names == ["sales.orders", "sales.other"]
    names = [one["name"] for one in told(up, "columns", "text=customer&tags=a")["artifacts"]]
    assert names == ["sales.orders"]


def test_personal_s_lakes_that_can_not_be_read_are_a_warning_in_personal_there_are_no_others(start):
    outdated = failed("dataset.tables", "CATALOG_OUTDATED", ErrorCategory.CONFLICT)
    up = start({**LAKE, "personal:dataset.tables": outdated})
    said = told(up, "columns", "text=customer")
    assert len(said["artifacts"]) == 2
    assert [one["code"] for one in said["warnings"]] == ["CATALOG_OUTDATED"]
    said = up.browser.get("/api/levels/personal/search/columns?text=customer").json()
    assert {one["level"] for one in said["artifacts"]} == {"personal"} and not said["warnings"]


@pytest.mark.parametrize("path", ["sql", "tasks", "columns", "closest", "matches"])
def test_what_may_take_long_holds_no_call_of_the_level_s_up(start, path):
    """A reader of its own answers it, though the level has a session."""
    names, readers = both([artifact("A")], []), []

    def reader(level: str) -> FakeSession:
        readers.append(FakeSession(level, {**names, **LAKE, "artifacts.names": {"artifacts": []}}))
        return readers[-1]

    up = start(names, open_reader=reader)
    found(up)
    before = [*up.session("acme").calls]
    assert before and not readers
    assert up.browser.get(f"{ACME}search/{path}?text=customer").status == 200
    assert up.session("acme").calls == before and readers[0].calls


def test_one_that_fails_says_so_and_never_what_was_typed(start):
    stale = ("SEARCH_INDEX_STALE", ErrorCategory.RESOURCE, "it is damaged", "Make it again.")
    up = start({"query.search": failed("query.search", *stale)})
    said = up.browser.get(f"{ACME}search/sql?text=typed-word-88")
    assert said.error["code"] == "SEARCH_INDEX_STALE" and "typed-word-88" not in said.text
    assert up.browser.get(f"{ACME}search/tasks?text=typed-word-88").status == 200


# -- the closest names ---------------------------------------------------------------------------

NAMES = ["customer ledger 2026", "Đối soát đơn hàng", "orders", "personal:orders_old", "x"]


def named(s, name: str, **_: Any) -> dict[str, Any]:
    return {"artifacts": [artifact(f"id of {name}", name=name)]}


@pytest.mark.parametrize(
    ("typed", "closest"),
    [
        ("custmer ledgr", ["customer ledger 2026"]),
        ("ordres", ["orders", "personal:orders_old"]),
        ("dối sóat", ["Đối soát đơn hàng"]),
        ("lgeder", ["customer ledger 2026"]),
        ("zzyzx", []),
        ("o", []),
        ("or", []),
        ("...", []),
    ],
)
def test_the_closest_names_are_things_to_open(start, typed, closest):
    listed = {"artifacts": [{"name": name, "type": "scope"} for name in NAMES]}
    up = start({"artifacts.names": listed, "artifacts.find": named})
    said = up.browser.get(f"{ACME}search/closest?text={quote(typed)}").json()
    assert [one["name"] for one in said["artifacts"]] == closest
    if closest:
        (_, params) = calls(up)[-1]
        assert params == {"name": closest[-1], "exact": True, "wide": True, "limit": 1}


def test_global_counts_what_the_sql_and_the_tasks_say_too(start):
    more = {"query.search": {"queries": [query("A"), query("Q")]},
            "work.search": {"tasks": [task("T")]}}  # fmt: skip
    up = start({**both([artifact("A")], [document("D")]), **more})
    said = up.browser.get(f"{ACME}search/matches?text=plan")
    assert said.json() == {"artifacts": 4, "more": False, "warnings": []}
    up = start({**both([artifact("A")], []), "query.search": failed(
        "query.search", "SEARCH_INDEX_STALE", ErrorCategory.RESOURCE)})  # fmt: skip
    said = up.browser.get(f"{ACME}search/matches?text=plan").json()
    assert said["artifacts"] == 1 and "without the SQL" in said["warnings"][0]["message"]


def test_once_the_names_are_too_many_to_count_nothing_more_is_asked(start):
    up = start(both([artifact(f"{i}") for i in range(300)], []))
    assert up.browser.get(f"{ACME}search/matches?text=plan&level=tenant").json()["more"]
    assert {operation for _, operation, _ in up.calls} == {"artifacts.search", "docs.search"}
    many = {"queries": [query(f"{i}") for i in range(101)]}
    up = start({**both([], []), "query.search": many})
    assert up.browser.get(f"{ACME}search/matches?text=plan&level=tenant").json()["more"]
    assert "work.search" not in {operation for _, operation, _ in up.calls}


@pytest.mark.parametrize("kind", ["names", "documents", "queries", "tasks"])
def test_global_counts_what_is_personals_at_personal_alone(real, kind):
    """What Global asks of a level (`countMatches`): it is a match there, and at no tenant."""
    operation, params = {
        "names": ("docs.new", {"title": "Quokka"}),
        "documents": ("docs.new", {"title": "Ferry", "text": "the quokka"}),
        "queries": ("query.save", {"name": "ferry", "sql": "SELECT quokka", "engine": "sqlite"}),
        "tasks": ("work.create", {"title": "Ferry", "description": "the quokka"}),
    }[kind]

    def counted(level: str) -> int:
        own = "personal" if level == "personal" else "tenant"
        said = real.get(f"/api/levels/{level}/search/matches?text=quok&part=true&level={own}")
        assert said.status == 200 and not said.json()["warnings"], said.text
        return said.json()["artifacts"]

    with Session("personal") as s:
        s.dispatch(operation, **params).raise_for_error()
    assert (counted("personal"), counted("acme")) == (1, 0)
    with Session("acme") as s:
        s.dispatch(operation, **params).raise_for_error()
    assert (counted("personal"), counted("acme")) == (1, 1)


@pytest.mark.parametrize(("level", "names"), [("tenant", ["ours"]), ("personal", ["theirs"])])
def test_a_level_that_is_picked_holds_for_what_is_said_elsewhere(real, level, names):
    for at, name in (("personal", "theirs"), ("acme", "ours")):
        with Session(at) as s:
            sql = "SELECT quokka FROM t"
            s.dispatch("query.save", name=name, sql=sql, engine="sqlite").raise_for_error()
            s.dispatch("work.create", title=name, description="a quokka").raise_for_error()
            scope = {"scope": "work/zoo", "kind": "lake", "alias": f"{name}_lake"}
            s.dispatch("storage.create", **scope).raise_for_error()
            path = toft_home() / "tenants" / at / "files" / "work" / "zoo" / "animals"
            deltalake.write_deltalake(str(path), pa.table({"quokka_id": [1]}))  # by no toft
    for source in ("sql", "tasks", "columns"):
        said = real.get(f"{ACME}search/{source}?text=quok&part=true&level={level}").json()
        found = [one["name"].removeprefix("personal:") for one in said["artifacts"]]
        assert found == ([f"{names[0]}_lake.animals"] if source == "columns" else names), source


def test_how_many_tables_are_left_is_not_known_before_the_first_look_listed_them(start):
    """Another page looks now, and lists the tables: nothing found is not nothing there."""
    up = start(LAKE)
    told(up, "columns")  # so that the level is known
    for level in ("acme", "personal"):
        listing = up.console.columns._levels[level] = _Level()
        listing.turn.acquire()
    said = told(up, "columns", "text=customer")
    assert said == {"artifacts": [], "more": False, "left": None, "lost": 0, "at": None,
                    "warnings": []}  # fmt: skip


def test_what_is_typed_reaches_no_run(start):
    up = start({**both([], []), **LAKE, "artifacts.names": {"artifacts": []}})
    for path in ("search", "search/sql", "search/tasks", "search/columns", "search/closest"):
        assert up.browser.get(f"{ACME}{path}?text=typed-word-88").status == 200
    assert {how for how, _, _ in up.calls} == {"read"}


def test_over_real_sessions_each_is_found_with_its_line_and_no_run_is_made(real):
    with Session("personal") as s:
        s.dispatch("work.create", title="Mine", description="the customer").raise_for_error()
    with Session("acme") as s:
        sql = "SELECT 1\nFROM customer_ledger"
        for operation, params in (
            ("query.save", {"name": "weekly", "sql": sql, "engine": "sqlite"}),
            ("work.create", {"title": "Call", "description": "ask\nthe customer"}),
            ("work.create", {"title": "Customer list"}),
            ("storage.create", {"scope": "work/sales", "kind": "lake", "alias": "sales"}),
        ):
            s.dispatch(operation, **params).raise_for_error()
        rows = pa.table({"id": [1], "customer_id": [7]})
        s.dispatch("dataset.write", rows, table="sales.orders").raise_for_error()
    before = runs("acme")

    def lines(source: str, query: str = "text=custom&part=true") -> list[tuple[Any, ...]]:
        said = real.get(f"{ACME}search/{source}?{query}").json()
        assert not said["warnings"], said
        return [(one["name"], one["snippet"], one["type"]) for one in said["artifacts"]]

    assert lines("sql") == [("weekly", "FROM **customer**_ledger", "query")]
    assert lines("sql", "text=weekly") == []  # it is only called so, which `search` finds
    assert lines("tasks") == [
        ("Customer list", "", "task"), ("Call", "ask the **customer**", "task"),
        ("personal:Mine", "the **customer**", "task"),
    ]  # fmt: skip
    assert lines("tasks", "text=customer&level=tenant&tags=none") == []
    assert [one[0] for one in lines("tasks", "text=customer&level=personal")] == ["personal:Mine"]
    assert lines("columns") == [("sales.orders", "**customer**_id", "lake_table")]
    assert lines("columns", "text=orders.customer_id&since=1h")[0][0] == "sales.orders"
    assert lines("columns", "text=customer&kind=note") == []
    assert [one[0] for one in lines("closest", "text=wekly")] == ["weekly"]
    assert real.get(f"{ACME}search/matches?text=custom&part=true").json()["artifacts"] == 4
    assert runs("acme") == before


def test_personal_s_broken_index_leaves_the_tenant_s_queries_and_is_said(real):
    for level, name in (("personal", "mine"), ("acme", "weekly")):
        with Session(level) as s:
            sql = "SELECT a FROM customer"
            s.dispatch("query.save", name=name, sql=sql, engine="sqlite").raise_for_error()
    overwrite("personal", "query", "query_words")
    said = real.get(f"{ACME}search/sql?text=custom&part=true").json()
    assert [one["name"] for one in said["artifacts"]] == ["weekly"]
    (warning,) = said["warnings"]
    assert "personal's queries are left out" in warning["message"]
    assert "toft --tenant personal query doctor --repair" in warning["hint"]


def overwrite(level: str, module: str, index: str) -> None:
    file = toft_home() / "tenants" / level / "catalogs" / f"{module}.sqlite"
    with closing(sqlite3.connect(file)) as con, con:
        zero = f"UPDATE {index}_data SET block = zeroblob(length(block)) WHERE id > 10"
        assert con.execute(zero).rowcount


INDEXES = {
    "artifacts": ("artifacts_words", "search", "artifacts", "toft artifacts doctor --repair"),
    "docs": ("documents_words", "search", "docs", "toft docs doctor --repair"),
    "query": ("query_words", "search/sql", "query", "toft query doctor --repair"),
}


@pytest.mark.parametrize("text", ["customer", "custom", "cu"])
@pytest.mark.parametrize("which", INDEXES)
def test_an_overwritten_index_is_said_and_empties_no_other_place(real, which, text):
    """A search that finds nothing in it says so, by the start of a word too, and not "nothing
    found"; the names, the documents, the SQL and the tasks each show without the other."""
    with Session("acme") as s:
        for operation, params in (
            ("query.save", {"name": "weekly", "sql": "SELECT a FROM customer", "engine": "sqlite"}),
            ("work.create", {"title": "Call", "description": "the customer"}),
            ("docs.new", {"title": "Notes", "text": "of a customer"}),
            ("storage.create", {"scope": "customer"}),
        ):
            s.dispatch(operation, **params).raise_for_error()
    index, at, module, fix = INDEXES[which]
    overwrite("acme", module, index)

    def ask(path: str) -> Any:
        return real.get(f"{ACME}{path}?text={text}&part=true")

    names = {
        path: {one["name"] for one in ask(path).json().get("artifacts", ())}
        for path in ("search", "search/sql", "search/tasks")
    }
    whole = {
        "search": {"customer", "Notes"},
        "search/sql": {"weekly"},
        "search/tasks": {"Call"},
    }
    whole[at] -= {"artifacts": {"customer"}, "docs": {"Notes"}, "query": {"weekly"}}[which]
    assert {path: names[path] & {*whole[path], "weekly"} for path in whole} == whole
    reply = ask(at)
    said = reply.error if which == "query" else reply.json()["warnings"][0]
    assert said["code"] == "SEARCH_INDEX_STALE" and fix in said["hint"]
    counted = ask("search/matches").json()
    assert "SEARCH_INDEX_STALE" in {one["code"] for one in counted["warnings"]}
