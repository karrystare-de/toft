"""What Ctrl+K and screen 4 find, as their pages ask for it (ticket 52): the artifacts by what they
are called and the documents by their text, in one list, with recording off; and what a `[[link]]`
in a document names."""

from __future__ import annotations

from typing import Any

import pytest

from toft.contracts import Issue
from toft.core.errors import ErrorCategory
from toft.session import Session

from .conftest import failed, result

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
    assert said["artifacts"][1]["snippet"] == "text **D**"
    assert said["artifacts"][2] == artifact(
        "personal:E", type="document", name="title personal:E", level="personal", kind="note",
        snippet="text **personal:E**", tags="a, b/c", updated_at="2026-12-02", read_only=True,
    )  # fmt: skip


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
