"""The list the console's Artifacts screen is made of: `find` with every filter, sorted, at both
levels, and `counts`, which says what each filter would show (ticket 47)."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from typing import Any

import pytest

from toft.artifacts import catalog
from toft.artifacts.catalog import ArtifactCatalog
from toft.core.tenant import TenantContext, toft_home
from toft.session import Session
from toft.testing import ctrl_c_at

from .conftest import as_, err, ok, reg


@pytest.fixture
def s(home) -> Iterator[Session]:
    """acme with three artifacts and personal with two; each last changed a day apart."""
    with Session("personal") as me:
        made = {"mine": reg(me, "mine", tags=["ops/daily"], kind="design")}
        made["later"] = reg(me, "Later", type_="note")
    with Session("acme") as session:
        made["b"] = reg(session, "b", tags=["ops"], kind="Design", classification="internal")
        about = {"tags": ["ops/daily", "q3"], "description": "Straße", "stage": "captured"}
        made["a"] = reg(session, "A", type_="note", **about)
        made["c"] = reg(session, "c", kind="note")
        ok(session.dispatch("artifacts.set_stage", id=made["b"], stage="building"))
        ok(session.dispatch("artifacts.set_status", id=made["c"], status="archived"))
        for level, names in (("personal", ("mine", "later")), ("acme", ("b", "a", "c"))):
            with ArtifactCatalog.for_tenant(TenantContext.at(toft_home(), level)) as catalog:
                for name in names:
                    day = 10 + list(made).index(name)
                    at = f"2026-11-{day}T00:00:00.000000+00:00"
                    catalog.execute(
                        "UPDATE artifacts SET updated_at = ?, created_at = ? WHERE id = ?",
                        (at, at, made[name]),
                    )
        yield session


def names(s: Session, **params: Any) -> list[str]:
    return [a["name"] for a in ok(s.read("artifacts.find", **params))["artifacts"]]


def counts(s: Session, **params: Any) -> dict[str, dict[str | None, int]]:
    out: dict[str, dict[str | None, int]] = {}
    for c in ok(s.read("artifacts.counts", **params))["counts"]:
        out.setdefault(c["filter"], {})[c["value"]] = c["artifacts"]
    return out


@pytest.mark.parametrize("typed", ["doi soat", "SOAT doi", "đối soát", "đồi soat"])
def test_a_filter_finds_words_without_their_marks_in_any_order(s, typed):
    first = reg(s, "Đối soát đơn hàng")
    reg(s, "doi soat kho", tags=["Hà Nội"])
    reg(s, "said", description="Bảng đối\nsoát")
    ok(s.dispatch("artifacts.describe", id=first, text="the newest"))
    assert names(s, name=typed) == ["Đối soát đơn hàng", "doi soat kho"]  # the list's own order
    assert names(s, text=typed) == ["Đối soát đơn hàng", "said", "doi soat kho"]
    assert names(s, text=f"noi {typed}") == ["doi soat kho"]  # one word in its tag
    assert names(s, name=" ") == names(s)


def test_one_kind_can_be_left_out(s):
    """What has no kind stays, and the kinds' own counts still say how many the one left out has."""
    assert names(s, level="all", without_kind="DESIGN") == ["A", "personal:Later"]
    assert names(s, without_kind="note", status="all") == ["A", "b"]
    assert names(s, without_kind="nothing") == ["A", "b"]
    left = counts(s, level="all", without_kind="design")
    assert left["total"] == {None: 2} and left["type"] == {"note": 2}
    assert left["kind"] == counts(s, level="all")["kind"] == {"Design": 1, "design": 1}
    assert left["tag"] == {"ops": 1, "ops/daily": 1, "q3": 1}
    both = counts(s, level="all", without_kind="design", kind="note")
    assert both["total"] == {None: 0} and both["kind"] == {"Design": 1, "design": 1}
    found = ok(s.read("artifacts.search", text="ops", without_kind="design"))["artifacts"]
    assert [one["name"] for one in found] == ["A"]


def test_both_levels_are_listed_together_when_asked(s):
    assert names(s) == ["A", "b"]
    assert names(s, level="tenant") == ["A", "b"]
    assert names(s, level="personal") == ["personal:Later", "personal:mine"]
    assert names(s, level="all") == ["A", "b", "personal:Later", "personal:mine"]
    assert names(s, level="all", status="all") == ["c", "A", "b", "personal:Later", "personal:mine"]
    assert names(s, level="all", name="personal:") == ["personal:Later", "personal:mine"]
    assert names(s, level="tenant", name="personal:mine") == []
    with Session("personal") as me:
        assert names(me, level="all") == names(me) == ["Later", "mine"]
        e = err(me.read("artifacts.find", level="tenant"), "INVALID_PARAMS")
        assert "personal session" in e.message


@pytest.mark.parametrize(
    ("given", "found"),
    [
        ({"type": "note"}, ["A", "personal:Later"]),
        ({"kind": "design"}, ["b", "personal:mine"]),  # in any case
        ({"tags": ["ops"]}, ["A", "b", "personal:mine"]),  # one nested under it too
        ({"tags": ["OPS/Daily", "q3"]}, ["A"]),
        ({"stage": "building"}, ["b"]),
        ({"since": "2026-11-12", "before": "2026-11-13"}, ["b"]),
        ({"date": "created", "before": "2026-11-11"}, ["personal:mine"]),
        ({"text": "STRASSE"}, ["A"]),
        ({"text": "q3"}, ["A"]),
        ({"text": "ine"}, ["personal:mine"]),
        ({"name": "ATER"}, ["personal:Later"]),
        ({"text": "%"}, []),
    ],
)
def test_each_filter(s, given, found):
    assert names(s, level="all", **given) == found
    assert counts(s, level="all", **given)["total"][None] == len(found)


@pytest.mark.parametrize(
    ("sort", "found"),
    [
        ("name", ["A", "b", "personal:Later", "personal:mine"]),
        ("-name", ["personal:mine", "personal:Later", "b", "A"]),
        ("updated_at", ["personal:mine", "personal:Later", "b", "A"]),
        # by a stage's place in the list, and what has none last, both ways
        ("stage", ["A", "b", "personal:mine", "personal:Later"]),
        ("-stage", ["b", "A", "personal:Later", "personal:mine"]),
    ],
)
def test_it_is_sorted_as_one_list_and_cut_after(s, sort, found):
    if "stage" in sort:  # those with none are told apart by their id only
        assert names(s, level="all", sort=sort)[:2] == found[:2]
        assert set(names(s, level="all", sort=sort)) == set(found)
        return
    assert names(s, level="all", sort=sort) == found
    assert names(s, level="all", sort=sort, limit=3) == found[:3]


def test_a_column_there_is_not_is_refused_with_the_closest(s):
    e = err(s.read("artifacts.find", sort="-updated"), "INVALID_PARAMS")
    assert "Did you mean `updated_at`?" in e.hint
    e = err(s.read("artifacts.find", sort="name; DROP TABLE artifacts"), "INVALID_PARAMS")
    e = err(s.read("artifacts.find", type="nte"), "INVALID_PARAMS")
    assert "Did you mean `note`?" in e.hint
    err(s.read("artifacts.counts", since="soon"), "INVALID_PARAMS")


def test_a_wide_line_says_its_level_its_links_and_whether_one_is_broken(s):
    ids = {a["name"]: a["id"] for a in ok(s.read("artifacts.find", level="all"))["artifacts"]}
    ok(s.dispatch("artifacts.link", source=ids["b"], type="explains", target=ids["A"]))
    run = ok(s.dispatch("artifacts.link", source=ids["b"], type="references",
                        target=ids["personal:mine"]))  # fmt: skip
    with ArtifactCatalog.for_tenant(TenantContext.at(toft_home(), "acme")) as catalog:
        catalog.execute("DELETE FROM artifacts WHERE id = ?", (ids["A"],))  # its link stays
    wide = {a["name"]: a for a in ok(s.read("artifacts.find", level="all", wide=True))["artifacts"]}
    b, mine = wide["b"], wide["personal:mine"]
    assert (b["links"], b["broken"], b["level"], b["read_only"]) == (2, True, "tenant", False)
    assert (b["kind"], b["classification"], b["module"]) == ("Design", "internal", "maker")
    assert (mine["links"], mine["broken"], mine["level"], mine["read_only"]) == (
        1, False, "personal", True,
    )  # fmt: skip
    assert run["link_id"] and "kind" not in ok(s.read("artifacts.find"))["artifacts"][0]


def test_a_wide_list_counts_the_links_and_reads_none(s, monkeypatch):
    """One document may have thousands, and a list of documents is shown each time a page opens."""
    ids = [reg(s, f"n{i}") for i in range(30)]
    read = [0]
    real = ArtifactCatalog.query

    def query(self, sql: str, args: Any = (), **kwargs: Any) -> list[Any]:
        found = real(self, sql, args, **kwargs)
        read[0] += len(found)
        return found

    monkeypatch.setattr(ArtifactCatalog, "query", query)

    def rows_read(links: int) -> int:
        read[0] = 0
        (one,) = ok(s.read("artifacts.find", name="n0", exact=True, wide=True))["artifacts"]
        assert one["links"] == links
        return read[0]

    before = rows_read(0)
    for other in ids[1:]:
        ok(s.dispatch("artifacts.link", source=ids[0], type="mentions", target=other))
    assert rows_read(len(ids) - 1) == before


def test_counts_say_what_another_value_would_show(s):
    every = counts(s, level="all", status="all")
    assert every["total"] == {None: 5}
    assert every["type"] == {"report": 3, "note": 2}
    assert every["level"] == {"tenant": 3, "personal": 2}
    assert every["status"] == {"active": 4, "archived": 1}
    assert every["stage"] == {"building": 1, "captured": 1}
    assert every["tag"] == {"ops": 3, "ops/daily": 2, "q3": 1}
    picked = counts(s, level="tenant", type="note")
    assert picked["total"] == {None: 1}
    assert picked["type"] == {"report": 1, "note": 1}  # in acme, the archived one left out
    assert picked["level"] == {"tenant": 1, "personal": 1}  # of that type
    assert picked["status"] == {"active": 1}
    assert picked["tag"] == {"ops": 1, "ops/daily": 1, "q3": 1}
    for name, values in picked.items():
        for value, n in values.items() if name in ("type", "level", "status", "tag") else ():
            given = {"level": "tenant", "type": "note"}
            given |= {"tags": [value]} if name == "tag" else {name: value}
            assert len(names(s, **given)) == n, (name, value)


def test_a_level_with_nothing_yet_counts_none(home):
    with Session("beta") as s:
        assert counts(s, level="all") == {"total": {None: 0}}
        assert names(s, level="all") == []


def test_a_name_long_enough_to_break_a_page_is_given_whole(s):
    long = "n" * 200
    reg(s, long)
    assert names(s, name="n" * 200) == [long]
    assert names(s, sort="-name")[0] == long


def test_values_with_the_same_count_keep_their_order(s):
    """A page asks again and again: what it shows of an answer must not jump about."""
    ok(s.dispatch("artifacts.tag", id=reg(s, "many"), tags=list("hgfedcba")))
    said = ok(s.read("artifacts.counts"))["counts"]
    tags = [(-c["artifacts"], c["value"]) for c in said if c["filter"] == "tag"]
    assert tags == sorted(tags)


def test_a_module_lists_only_the_artifacts_it_names(s):
    """`ids`, which only a child call passes: those a module's own catalog told it of."""
    a, b, c = (ok(s.dispatch("artifacts.get", id=n))["id"] for n in ("A", "b", "c"))
    found = as_(s, "maker", "artifacts.find", ids=[a, c, "no such id"], status="all")
    assert [one["name"] for one in ok(found)["artifacts"]] == ["c", "A"]
    assert ok(as_(s, "maker", "artifacts.find", ids=[b], type="note"))["artifacts"] == []
    assert ok(as_(s, "maker", "artifacts.find", ids=[]))["artifacts"] == []
    # another artifact's link is broken, not one of these
    ok(s.dispatch("artifacts.link", source=b, target=a, type="mentions"))
    ok(as_(s, "maker", "artifacts.remove", id=a))
    assert len(ok(as_(s, "maker", "artifacts.find", broken=True, ids=[b]))["artifacts"]) == 1
    assert ok(as_(s, "maker", "artifacts.find", broken=True, ids=[c]))["artifacts"] == []
    err(s.dispatch("artifacts.find", ids=[a]), "INVALID_PARAMS")


@pytest.mark.parametrize(
    ("callback", "asked"),
    [
        ("_folded", {"kind": "design"}),
        ("_holds_tags", {"tags": ["ops"]}),
        ("_holds_words", {"text": "strasse"}),
    ],
)
def test_ctrl_c_in_a_function_that_sqlite_calls_cancels_the_find(s, callback, asked):
    """SQLite drops what is raised in one, and says only that its statement failed."""

    def at() -> bool:
        frame = sys._getframe()
        while frame is not None and frame.f_code is not getattr(catalog, callback).__code__:
            frame = frame.f_back
        return frame is not None

    with ctrl_c_at(at) as got:
        s.dispatch("artifacts.find", **asked)
    assert got.pressed and got.stopped
    (run, *_) = ok(s.dispatch("runs.list", operation="artifacts.find"))["runs"]
    assert run["status"] == "cancelled"
