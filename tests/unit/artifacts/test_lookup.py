"""Finding artifacts and describing them: get, find, recent, related, tag, untag and describe
(ticket 13, criterion 3)."""

from __future__ import annotations

import pytest

from toft.session import Session

from .conftest import as_, err, ok, reg


def ids(s, **kw) -> list[str]:
    return [r["id"] for r in ok(s.dispatch("artifacts.find", **kw))["artifacts"]]


@pytest.mark.usefixtures("ids_apart")
def test_get_takes_an_id_a_unique_first_part_or_a_type_and_name(s):
    a = reg(s, "Sales Report")
    b = reg(s, "notes 1", "note")
    assert ok(s.dispatch("artifacts.get", id=a))["id"] == a
    assert ok(s.dispatch("artifacts.get", id=a[:22].lower()))["id"] == a  # any case
    assert ok(s.dispatch("artifacts.get", type="note", name="notes 1"))["id"] == b
    assert ok(s.dispatch("artifacts.get", id="Sales Report"))["id"] == a  # a unique name
    e = err(s.dispatch("artifacts.get", id=a[:2]), "ARTIFACT_ID_AMBIGUOUS")
    assert "Sales Report" in e.hint and "notes 1" in e.hint
    e = err(s.dispatch("artifacts.get", id="Sales Reprot"), "ARTIFACT_NOT_FOUND")
    assert "Did you mean `Sales Report`?" in e.hint
    err(s.dispatch("artifacts.get", type="report", name="notes 1"), "ARTIFACT_NOT_FOUND")
    e = err(s.dispatch("artifacts.get", type="note", name="notse 1"), "ARTIFACT_NOT_FOUND")
    assert "Did you mean `notes 1`?" in e.hint
    e = err(s.dispatch("artifacts.get"), "INVALID_PARAMS")
    assert "--name" in e.hint


def test_get_by_a_name_two_types_share_asks_which(s):
    reg(s, "orders")
    reg(s, "orders", "note")
    e = err(s.dispatch("artifacts.get", id="orders"), "ARTIFACT_ID_AMBIGUOUS")
    assert "--type" in e.hint


def test_get_counts_the_links_both_ways(s):
    a, b, c = reg(s, "a"), reg(s, "b"), reg(s, "c")
    ok(s.dispatch("artifacts.link", source=a, type="supports", target=b))
    ok(s.dispatch("artifacts.link", source=c, type="explains", target=a))
    got = ok(s.dispatch("artifacts.get", id=a))
    assert (got["links_out"], got["links_in"]) == (1, 1)


def test_find_by_type_part_of_a_name_tags_text_and_status(s):
    a = reg(s, "Sales Report")
    b = reg(s, "notes 1", "note")
    ok(s.dispatch("artifacts.describe", id=b, text="Ghi chú về DOANH THU"))
    assert ids(s, text="doanh thu") == [b]  # any case, beyond ASCII
    assert ids(s, text="sales") == [a] and ids(s, type="note") == [b]
    assert sorted(ids(s)) == sorted([a, b]) and ids(s, name="report") == [a]
    ok(s.dispatch("artifacts.tag", id=a, tags=["q3"]))
    assert ids(s, tags=["Q3"]) == [a]
    ok(s.dispatch("artifacts.set_status", id=b, status="archived"))
    assert ids(s, type="note") == [] and ids(s, type="note", status="archived") == [b]
    assert sorted(ids(s, status="all")) == sorted([a, b])
    e = err(s.dispatch("artifacts.set_status", id=b, status="archive"), "INVALID_PARAMS")
    assert "Did you mean `archived`?" in e.hint


def test_find_gives_what_each_artifact_is_for(s):
    """A module that lists its own artifacts (saved queries) shows their descriptions from one
    `find`, not from a `get` of each."""
    a, b = reg(s, "Sales Report"), reg(s, "notes 1")
    ok(s.dispatch("artifacts.describe", id=a, text="Weekly, for Lan"))
    found = ok(s.dispatch("artifacts.find"))["artifacts"]
    assert {r["id"]: r["description"] for r in found} == {a: "Weekly, for Lan", b: None}


def test_a_nested_tag_is_found_by_its_parent(s):
    a = reg(s, "awr", tags=["oracle/performance"])
    b = reg(s, "plan", tags=["oracle"])
    reg(s, "pg", tags=["oracleish"])
    assert sorted(ids(s, tags=["oracle"])) == sorted([a, b])
    assert ids(s, tags=["Oracle/Performance"]) == [a]
    for bad in (["oracle//x"], ["/oracle"], ["oracle/"]):
        err(s.dispatch("artifacts.tag", id=a, tags=bad), "INVALID_PARAMS")


def test_find_keeps_how_many_tags_it_filtered_on_never_the_tags(s):
    """The tags filter is the same field as search's and graph's: history keeps a count."""
    reg(s, "awr", tags=["quinceorchard"])
    result = s.dispatch("artifacts.find", tags=["quinceorchard", "q3"])
    shown = ok(s.dispatch("runs.show", run_id=result.run_id))
    assert shown["params"]["tags"] == "<2 not recorded>"
    assert "quinceorchard" not in str(shown)


def test_find_exact_matches_the_whole_name_before_the_limit(s):
    """A part of a name matches many artifacts, newest first, cut at `limit`; `exact` asks
    for one name, so newer names that contain it never push it out."""
    orders = reg(s, "sales.orders")
    for n in range(3):  # newer, and each contains "sales.orders"
        reg(s, f"sales.orders_{n:03}")
    reg(s, "Sales.Orders", "note")  # another type, and another case

    def names(**kw) -> list[str]:
        return [r["name"] for r in ok(s.dispatch("artifacts.find", **kw))["artifacts"]]

    assert names(type="report", name="sales.orders", limit=2) == [
        "sales.orders_002",
        "sales.orders_001",
    ]
    hit = ok(s.dispatch("artifacts.find", type="report", name="sales.orders", exact=True, limit=1))
    assert [(r["id"], r["name"]) for r in hit["artifacts"]] == [(orders, "sales.orders")]
    assert names(type="report", name="SALES.ORDERS", exact=True) == ["sales.orders"]  # any case
    assert names(name="sales.order", exact=True) == []  # a part is not the name
    e = err(s.dispatch("artifacts.find", exact=True), "INVALID_PARAMS")
    assert "--name" in e.hint
    err(s.dispatch("artifacts.find", limit=0), "INVALID_PARAMS")


def test_find_by_stage_and_unsorted(s):
    a = reg(s, "idea", stage="captured", unsorted=True)
    b = reg(s, "design", stage="designed")
    assert ids(s, stage="captured") == [a]
    assert ids(s, unsorted=True) == [a]
    assert ids(s, unsorted=False) == [b]


def test_find_and_counts_by_a_broken_link_at_either_level(s):
    def link(at, source, target):
        ok(at.dispatch("artifacts.link", source=source, type="references", target=target))

    with Session("personal") as p:
        mine, theirs, gone = (reg(p, name) for name in ("mine", "theirs", "gone"))
        link(p, mine, gone)
        link(p, theirs, mine)
        ok(as_(p, "maker", "artifacts.remove", id=gone))
        left = reg(p, "left")
        a, b, c, d, e = (reg(s, name) for name in "abcde")
        link(s, a, b)
        link(s, c, d)
        link(s, c, a)
        link(s, d, f"personal:{left}")
        link(s, e, f"personal:{mine}")
        ran = s.dispatch("artifacts.tag", id=c, tags=["x"])
        link(s, c, f"run:{ran.run_id}")  # history says whether a run is gone
        ok(as_(s, "maker", "artifacts.remove", id=b))  # its links go with it: a's is broken
        ok(as_(p, "maker", "artifacts.remove", id=left))
    assert ids(s, broken=True, sort="name") == [a, d]
    assert ids(s, broken=True, level="all", sort="name") == [a, d, f"personal:{mine}"]
    assert ids(s, broken=True, name="d") == [d]
    assert ids(s, sort="name") == [a, c, d, e]  # not asked for: every one
    wide = ok(s.dispatch("artifacts.find", wide=True, level="all"))["artifacts"]
    assert {r["id"] for r in wide if r["broken"]} == {a, d, f"personal:{mine}"}
    found = ok(s.dispatch("artifacts.counts", broken=True, level="all"))["counts"]
    assert {(r["filter"], r["value"]): r["artifacts"] for r in found} == {
        ("total", None): 3, ("type", "report"): 3, ("status", "active"): 3,
        ("level", "tenant"): 2, ("level", "personal"): 1,
    }  # fmt: skip
    s.dispatch("artifacts.views", action="save", name="b", filter={"broken": True, "level": "all"})
    (view,) = ok(s.read("artifacts.saved", counted=True))["views"]
    assert view["artifacts"] == 3


def test_a_description_that_somebody_changed_meanwhile_is_not_written_over(s):
    a = reg(s, "a", description="one")
    ok(s.dispatch("artifacts.describe", id=a, text="two", was="one"))
    err(s.dispatch("artifacts.describe", id=a, text="three", was="one"), "DESCRIPTION_CHANGED")
    assert ok(s.dispatch("artifacts.get", id=a))["description"] == "two"
    ok(s.dispatch("artifacts.describe", id=a, text="", was="two"))
    ok(s.dispatch("artifacts.describe", id=a, text="four", was=""))


NOT_ITS = "it has none of these tags; nothing changed"


def test_tag_untag_and_describe_are_open_to_everyone(s):
    a = reg(s, "q3")
    ok(s.dispatch("artifacts.tag", id=a, tags=["Finance, q4"]))  # a tag holding commas: several
    ok(as_(s, "other", "artifacts.tag", id=a, tags=["finance", "q5"]))  # any case once
    ok(s.dispatch("artifacts.describe", id=a, text="Quarterly numbers"))
    got = ok(s.dispatch("artifacts.get", id=a))
    assert got["tags"] == ["Finance", "q4", "q5"] and got["description"] == "Quarterly numbers"
    ok(s.dispatch("artifacts.untag", id=a, tags=["finance"]))  # any case
    left = ok(s.dispatch("artifacts.get", id=a))
    assert left["tags"] == ["q4", "q5"]
    took = s.dispatch("artifacts.untag", id=a, tags=["q4 q5"])  # one tag, and not of it
    assert ok(took) == {"id": a, "tags": ["q4", "q5"], "note": NOT_ITS}
    assert ok(s.dispatch("artifacts.get", id=a))["updated_at"] == left["updated_at"]
    changes = ok(s.dispatch("artifacts.undoable"))["changes"]
    assert took.run_id not in [one["run_id"] for one in changes]
    assert "note" not in ok(s.dispatch("artifacts.untag", id=a, tags=["q5", "q9"]))
    ok(s.dispatch("artifacts.describe", id=a, text=""))
    assert ok(s.dispatch("artifacts.get", id=a))["description"] is None
    for bad in ([], [""], ["x" * 101], ["a\nb"]):
        err(s.dispatch("artifacts.tag", id=a, tags=bad), "INVALID_PARAMS")
    err(s.dispatch("artifacts.describe", id=a, text="x" * 2001), "INVALID_PARAMS")


def test_register_tags_what_it_registers_in_the_same_write(s):
    """A refused tag registers nothing: an artifact is never registered without its tags."""
    for bad in ([], [""], ["x" * 101], ["a\nb"]):
        args = {"type": "report", "name": "q5", "tags": bad}
        err(as_(s, "maker", "artifacts.register", **args), "INVALID_PARAMS")
    assert ok(s.dispatch("artifacts.find", name="q5"))["artifacts"] == []


def test_recent_lists_what_the_latest_runs_touched(s):
    a = reg(s, "first")
    b = reg(s, "second", "note")
    ok(s.dispatch("artifacts.tag", id=a, tags=["x"]))  # touching a makes it the newest
    recent = ok(s.dispatch("artifacts.recent"))["artifacts"]
    assert [r["id"] for r in recent] == [a, b]
    assert [r["id"] for r in ok(s.dispatch("artifacts.recent", type="note"))["artifacts"]] == [b]
    assert len(ok(s.dispatch("artifacts.recent", limit=1))["artifacts"]) == 1
    ok(s.dispatch("artifacts.set_status", id=a, status="archived"))
    recent = ok(s.dispatch("artifacts.recent"))["artifacts"]
    assert [(r["id"], r["status"]) for r in recent] == [(a, "archived"), (b, "active")]
    got = s.dispatch("artifacts.get", id=b)  # a read touches nothing
    assert got.ok and got.artifacts == ()


def test_recent_takes_a_list_of_types_as_a_person_types_one(s):
    a, b = reg(s, "first"), reg(s, "second", "note")
    for types in ("report, note", "report ,note,", " note,report "):
        recent = ok(s.dispatch("artifacts.recent", type=types))["artifacts"]
        assert {r["id"] for r in recent} == {a, b}, types
    for nothing in (",", " "):
        err(s.dispatch("artifacts.recent", type=nothing), "INVALID_PARAMS")


def test_a_type_that_no_module_here_has_is_not_said_to_be_none_at_all(s):
    """The module may not be there: a runtime has only those of the plugins its call uses. In main
    a plugin that does not load stops every command, and its error names the plugin."""
    reg(s, "first")
    for op in ("artifacts.recent", "artifacts.find"):
        e = err(s.dispatch(op, type="pipeline"), "INVALID_PARAMS")
        assert e.message == "no module registers the artifact type 'pipeline'"
        assert "report" in e.hint and "toft artifacts types" in e.hint


def test_related_shows_both_directions_and_follows_links(s):
    a, b, c = reg(s, "a"), reg(s, "b"), reg(s, "c", "note")
    ok(s.dispatch("artifacts.link", source=a, type="derived_from", target=b))
    ok(s.dispatch("artifacts.link", source=c, type="explains", target=a))
    out = ok(s.dispatch("artifacts.related", id=a))["links"]
    assert {(r["direction"], r["type"], r["id"]) for r in out} == {
        ("->", "derived_from", b),
        ("<-", "explains", c),
    }
    back = ok(s.dispatch("artifacts.related", id=b))["links"]
    assert [(r["direction"], r["type"], r["name"]) for r in back] == [("<-", "derived_from", "a")]
    assert len(ok(s.dispatch("artifacts.related", id=a, direction="out"))["links"]) == 1
    tree = ok(s.dispatch("artifacts.related", id=c, direction="out", depth=2))["links"]
    assert [r["link"].strip() for r in tree] == ["-> explains", "-> derived_from"]
    assert tree[1]["link"].startswith("  ")  # one level down
    err(s.dispatch("artifacts.related", id=a, depth=6), "INVALID_PARAMS")
