"""Tags of many artifacts, and many of them archived, in one change with one undo (ticket 138)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

import toft.artifacts.levels
from toft.artifacts.many import AT_ONCE
from toft.dispatch import Where, Whereabouts
from toft.session import Session
from toft.testing import clock_at

from .conftest import MARKER, THINGS, as_, catalog_bytes, err, ok, reg

KEPT = ("tags", "status", "stage", "superseded_by", "updated_at")


def state(s: Session, *ids: str) -> list[dict[str, Any]]:
    shown = [ok(s.dispatch("artifacts.get", id=aid)) for aid in ids]
    links = [ok(s.dispatch("artifacts.related", id=aid))["links"] for aid in ids]
    return [{k: a[k] for k in KEPT} | {"links": of} for a, of in zip(shown, links, strict=True)]


def seen(s: Session, *ids: str, by: str = "mark") -> dict[str, str]:
    """As a list has them: each one's id, and the mark of its last change."""
    listed = ok(s.dispatch("artifacts.find", status="all", wide=True))["artifacts"]
    return {one["id"]: one[by] for one in listed if one["id"] in ids}


@pytest.fixture
def three(s) -> list[str]:
    """Three artifacts: with two tags and a stage, with one tag, and with none."""
    a = reg(s, "a", tags=["q3", "oracle/performance"])
    ok(s.dispatch("artifacts.set_stage", id=a, stage="designed"))
    return [a, reg(s, "b", tags=["Q3"]), reg(s, "c")]


MANY = {
    "tag": ("artifacts.tag_many", {"tags": ["q3", "new"]}),
    "untag": ("artifacts.untag_many", {"tags": ["Q3"]}),
    "archive": ("artifacts.archive_many", {}),
}


@pytest.mark.parametrize("what", MANY)
def test_a_dry_run_says_what_the_change_then_does_and_one_undo_takes_it_back(s, three, what):
    operation, params = MANY[what]
    before = state(s, *three)
    asked = s.dispatch(operation, ids=three, dry_run=True, **params)
    would = ok(asked)
    assert state(s, *three) == before
    assert "undo" not in would and asked.artifacts == ()
    made = s.dispatch(operation, ids=three, **params)
    did = ok(made)
    assert did["undo"] == made.run_id
    assert {**did, "undo": None} == {**would, "dry_run": False, "undo": None}
    assert did["changed"] + did["unchanged"] == 3 and did["left"] == 0
    changed = [line["id"] for line in did["artifacts"] if line["changes"]]
    assert list(made.artifacts) == changed and len(changed) == did["changed"]
    now = state(s, *three)
    for aid, was, is_ in zip(three, before, now, strict=True):
        assert (was != is_) == (aid in changed), aid
    undone = ok(s.dispatch("artifacts.undo", run_id=made.run_id))
    assert undone == {
        "id": changed[0], "undone": operation, "run_id": made.run_id,
        "artifacts": len(changed), "gone": 0,
    }  # fmt: skip
    assert state(s, *three) == before  # when each was changed last too
    err(s.dispatch("artifacts.undo", run_id=made.run_id), "CHANGE_NOT_FOUND")


def test_the_lines_say_what_each_has_and_gets(s, three):
    a, b, c = three
    tagged = ok(s.dispatch("artifacts.tag_many", ids=three, tags=["Q3", "new/one"], dry_run=True))
    assert [(x["id"], x["type"], x["name"], x["was"], x["tags"]) for x in tagged["artifacts"]] == [
        (a, "report", "a", "q3, oracle/performance", "q3, oracle/performance, new/one"),
        (b, "report", "b", "Q3", "Q3, new/one"),
        (c, "report", "c", "", "Q3, new/one"),
    ]
    untagged = ok(s.dispatch("artifacts.untag_many", ids=three, tags=["q3"], dry_run=True))
    assert [(x["tags"], x["changes"]) for x in untagged["artifacts"]] == [
        ("oracle/performance", True), ("", True), ("", False),
    ]  # fmt: skip
    assert (untagged["changed"], untagged["unchanged"]) == (2, 1)
    ok(s.dispatch("artifacts.set_status", id=b, status="archived"))
    archived = ok(s.dispatch("artifacts.archive_many", ids=three, dry_run=True))
    assert [(x["was"], x["status"], x["changes"]) for x in archived["artifacts"]] == [
        ("active", "archived", True), ("archived", "archived", False), ("active", "archived", True),
    ]  # fmt: skip


def test_the_tag_above_takes_away_none_of_those_below_it(s, three):
    """`oracle` finds oracle/performance too, and a reader who takes `oracle` away means that."""
    a = three[0]
    done = ok(s.dispatch("artifacts.untag_many", ids=[a], tags=["oracle"]))
    assert done["changed"] == 0 and "undo" not in done
    assert state(s, a)[0]["tags"] == ["q3", "oracle/performance"]


def test_archiving_moves_the_stage_and_undo_brings_back_what_was_superseded(s, three):
    a, b, c = three
    ok(s.dispatch("artifacts.link", source=c, type="supersedes", target=b))
    before = state(s, a, b)
    made = s.dispatch("artifacts.archive_many", ids=[a, b])
    now = state(s, a, b)
    assert [one["status"] for one in now] == ["archived"] * 2
    assert now[0]["stage"] == "archived" and now[1]["links"] == []
    ok(s.dispatch("artifacts.undo", run_id=ok(made)["undo"]))
    assert state(s, a, b) == before


def test_named_by_hand_all_change_or_none(s):
    with Session("personal") as personal:  # its own session, before any call in acme
        reg(personal, "mine")
    three = [reg(s, name) for name in "abc"]
    before = state(s, *three)
    for ids, code in (
        ([*three, "nothing-has-it"], "ARTIFACT_NOT_FOUND"),
        ([three[0], "personal:mine"], "PERSONAL_READ_ONLY"),
    ):
        e = err(s.dispatch("artifacts.archive_many", ids=ids), code)
        assert f"artifact {len(ids)} of {len(ids)}: " in e.message
    assert state(s, *three) == before


def test_a_name_and_a_part_of_an_id_do_and_each_counts_once(s, three):
    done = ok(s.dispatch("artifacts.tag_many", ids=["a", three[0], "A"], tags=["x"]))
    assert [one["id"] for one in done["artifacts"]] == [three[0]] and done["changed"] == 1


def test_one_that_was_changed_or_went_since_it_was_seen_is_left_and_told(s, three):
    a, b, c = three
    held = seen(s, *three)
    ok(s.dispatch("artifacts.describe", id=b, text="another hand"))
    ok(as_(s, "maker", "artifacts.remove", id=c))
    was = state(s, b)
    for dry_run in (True, False):
        result = s.dispatch("artifacts.archive_many", ids=three, seen=held, dry_run=dry_run)
        done = ok(result)
        assert (done["changed"], done["left"]) == (1, 2)
        assert [(x["id"], x["changes"], x["why"]) for x in done["artifacts"]] == [
            (a, True, None), (b, False, "changed meanwhile"), (c, False, "gone"),
        ]  # fmt: skip
        assert done["artifacts"][1]["name"] == "b" and done["artifacts"][2]["name"] is None
        (warning,) = result.warnings
        assert warning.code == "ARTIFACTS_LEFT"
        assert warning.message == "2 artifacts were left as they are: 1 changed meanwhile, 1 gone"
    assert state(s, b) == was
    ok(s.dispatch("artifacts.undo", run_id=done["undo"]))
    assert state(s, a)[0]["status"] == "active"


@pytest.mark.parametrize("before", ["made", "changed"])
def test_one_that_was_changed_in_the_moment_it_was_seen_in_is_left_too(s, before):
    with clock_at(datetime(2031, 5, 6, 9, tzinfo=UTC)):
        both = [reg(s, name) for name in ("a", "b")]
        if before == "changed":
            for id_ in both:
                ok(s.dispatch("artifacts.describe", id=id_, text="seen"))
        held = seen(s, *both)
        ok(s.dispatch("artifacts.describe", id=both[1], text="another hand"))
        done = ok(s.dispatch("artifacts.archive_many", ids=both, seen=held))
    assert [line["why"] for line in done["artifacts"]] == [None, "changed meanwhile"]


def test_who_saw_only_the_time_of_each_is_understood(s, three):
    """A page that was open before toft was updated, and a script of then, have no mark."""
    b = three[1]
    held = seen(s, *three, by="updated_at")
    ok(s.dispatch("artifacts.describe", id=b, text="another hand"))
    done = ok(s.dispatch("artifacts.archive_many", ids=three, seen=held))
    assert [line["why"] for line in done["artifacts"]] == [None, "changed meanwhile", None]


def test_those_that_are_gone_are_left_with_no_search_over_every_name(s, three, monkeypatch):
    """That search took a second for each in a level with 100,000 names, with the catalog locked."""
    held = seen(s, *three)
    for id_ in three[1:]:
        ok(as_(s, "maker", "artifacts.remove", id=id_))

    def looks(*_: Any) -> None:
        raise AssertionError("it looked for a name like an id")

    monkeypatch.setattr(toft.artifacts.levels, "did_you_mean", looks)
    done = s.dispatch("artifacts.archive_many", ids=three, seen=held).report
    assert (done["changed"], done["left"]) == (1, 2)
    e = err(s.dispatch("artifacts.get", id=three[1]), "ARTIFACT_NOT_FOUND")
    assert e.hint == "Find them: toft artifacts find"


def test_a_key_of_seen_that_is_none_of_them_is_refused(s, three):
    e = err(
        s.dispatch("artifacts.archive_many", ids=three[:1], seen=seen(s, three[1])),
        "INVALID_PARAMS",
    )
    assert "`seen`" in e.message and "`mark`" in e.hint


@pytest.mark.parametrize("many", [0, AT_ONCE + 1])
def test_at_most_so_many_at_once(s, many):
    e = err(s.dispatch("artifacts.archive_many", ids=["a"] * many), "INVALID_PARAMS")
    assert f"1 to {AT_ONCE}" in e.message


def test_as_many_as_it_takes_go_and_come_back_together(s):
    ids = [reg(s, f"n{i}") for i in range(AT_ONCE)]
    listed = ok(s.dispatch("artifacts.find", limit=1000, wide=True))["artifacts"]
    held = {one["id"]: one["updated_at"] for one in listed}
    made = ok(s.dispatch("artifacts.archive_many", ids=ids, seen=held))
    assert made["changed"] == AT_ONCE
    assert ok(s.dispatch("artifacts.find", limit=1000))["artifacts"] == []
    ok(s.dispatch("artifacts.undo", run_id=made["undo"]))
    assert len(ok(s.dispatch("artifacts.find", limit=1000))["artifacts"]) == AT_ONCE


def test_undo_takes_back_all_or_none_and_says_how_many_are_not_as_they_were(s, three):
    a, b, c = three
    made = ok(s.dispatch("artifacts.archive_many", ids=three))
    ok(s.dispatch("artifacts.set_stage", id=a, stage="building"))
    ok(s.dispatch("artifacts.set_status", id=b, status="superseded", superseded_by=c))
    now = state(s, *three)
    e = err(s.dispatch("artifacts.undo", run_id=made["undo"]), "CHANGED_SINCE")
    assert e.message.startswith("2 of the 3 are not as the change left them, so none was changed.")
    assert e.message.endswith("Of the first: its status was changed again")
    assert a in e.hint and b in e.hint and c not in e.hint and "nothing was changed" in e.hint
    assert state(s, *three) == now


def test_undo_passes_over_one_that_is_as_it_was_already(s, three):
    """The reader who brought one of twenty back by hand can still undo the other nineteen."""
    before = state(s, *three)
    made = ok(s.dispatch("artifacts.archive_many", ids=three))
    ok(s.dispatch("artifacts.set_status", id=three[1], status="active"))
    ok(s.dispatch("artifacts.undo", run_id=made["undo"]))
    now = state(s, *three)
    assert [one["status"] for one in now] == ["active"] * 3
    assert [now[0], now[2]] == [before[0], before[2]]


def test_undo_of_one_whose_thing_went_to_the_trash_names_it(s):
    """It would be an active artifact of nothing."""
    ids = [reg(s, name, type_="document", who="writer") for name in "xyz"]
    made = ok(s.dispatch("artifacts.archive_many", ids=ids))
    THINGS[ids[1]] = Whereabouts(Where.TRASH, "2027-01-25T10:00:00.000+00:00", "toft bring back")
    e = err(s.dispatch("artifacts.undo", run_id=made["undo"]), "ARTIFACT_TRASHED")
    assert e.message.startswith("1 of the 3 is not as the change left it, so none was changed.")
    assert "toft bring back" in e.hint and ids[1] in e.hint and ids[0] not in e.hint
    assert {one["status"] for one in state(s, *ids)} == {"archived"}
    del THINGS[ids[1]]
    ok(s.dispatch("artifacts.undo", run_id=made["undo"]))
    assert {one["status"] for one in state(s, *ids)} == {"active"}


def test_undo_passes_over_one_that_was_removed_for_good_and_says_so(s, home, three):
    """One runtime that the garbage collection takes is no reason to keep 199 others tagged."""
    a, b, c = three
    ok(s.dispatch("artifacts.link", source=b, type="supersedes", target=c))
    before = state(s, a, c)
    made = ok(s.dispatch("artifacts.archive_many", ids=three))
    ok(as_(s, "maker", "artifacts.remove", id=a))
    (kept,) = [
        one for one in ok(s.dispatch("artifacts.undoable"))["changes"]
        if one["run_id"] == made["undo"]
    ]  # fmt: skip
    assert kept["artifact"] == b
    undone = ok(s.dispatch("artifacts.undo", run_id=made["undo"]))
    assert (undone["id"], undone["artifacts"], undone["gone"]) == (b, 2, 1)
    assert state(s, c) == before[1:]


def test_what_a_change_replaced_of_one_that_was_removed_is_gone_with_it(s, home, three):
    made = ok(s.dispatch("artifacts.untag_many", ids=three[:2], tags=["q3"]))
    tagged = reg(s, "d", tags=[MARKER])
    ok(s.dispatch("artifacts.untag_many", ids=[tagged, *three[:2]], tags=[MARKER, "oracle"]))
    ok(as_(s, "maker", "artifacts.remove", id=tagged))
    assert MARKER.encode() not in catalog_bytes(home)
    ok(s.dispatch("artifacts.undo", run_id=made["undo"]))


def test_the_hint_of_a_refused_undo_ends_before_it_says_which(s):
    ids = [reg(s, name, type_="document", who="writer") for name in "xy"]
    made = ok(s.dispatch("artifacts.archive_many", ids=ids))
    THINGS[ids[1]] = Whereabouts(Where.TRASH, "2027-01-25T10:00:00.000+00:00", "toft bring back")
    e = err(s.dispatch("artifacts.undo", run_id=made["undo"]), "ARTIFACT_TRASHED")
    del THINGS[ids[1]]
    assert f"toft bring back. The ones to look at: {ids[1]}." in e.hint


SPELLED = [
    # the level has `oracle/performance`, `Q3` twice and `q3` once, and `café`
    (["Oracle"], "oracle"),
    (["ORACLE/Performance"], "oracle/performance"),
    (["Oracle/New"], "oracle/New"),  # it is nested under the one there is
    (["Q3"], "Q3"), (["q3"], "q3"),  # both are there: as it was typed
    (["CAFE\u0301"], "café"),  # its mark apart
    (["New", "new/One"], "New, New/One"),  # the one before it in the same call
    (["reload"], "reload"),
]  # fmt: skip


@pytest.mark.parametrize(("given", "kept"), SPELLED)
@pytest.mark.parametrize("many", [True, False])
def test_one_tag_has_one_spelling(s, three, given, kept, many):
    reg(s, "old", tags=["Q3", "café"])
    ok(s.dispatch("artifacts.set_status", id=reg(s, "e", tags=["Reload"]), status="archived"))
    kept = "Reload" if kept == "reload" else kept  # one that is archived has it still
    d = reg(s, "d")
    if many:
        done = ok(s.dispatch("artifacts.tag_many", ids=[d], tags=given))
        assert ", ".join(done["tags"]) == kept == done["artifacts"][0]["tags"]
    else:
        ok(s.dispatch("artifacts.tag", id=d, tags=given, as_known=True))
    assert ", ".join(state(s, d)[0]["tags"]) == kept


@pytest.mark.parametrize(("few", "most"), [("Perf", "perf"), ("perf", "Perf")])
def test_of_two_spellings_from_before_the_most_used_one_is_taken(s, few, most):
    reg(s, "one", tags=[few])
    for name in ("a", "b"):
        reg(s, name, tags=[most])
    reg(s, "c", tags=[f"{most}/slow"])  # it has the part above too
    new, nested = reg(s, "new"), reg(s, "nested")
    assert ok(s.dispatch("artifacts.tag_many", ids=[new], tags=["PERF"]))["tags"] == [most]
    ok(s.dispatch("artifacts.tag", id=nested, tags=["PERF/late"], as_known=True))
    assert state(s, nested)[0]["tags"] == [f"{most}/late"]


def test_the_command_for_one_keeps_the_tag_that_it_is_given(s, three):
    """`artifacts.tag` keeps what it is given, as a script that calls it may count on it."""
    d = reg(s, "d", tags=["Q3"])
    ok(s.dispatch("artifacts.untag", id=three[0], tags=["q3"]))
    e = reg(s, "e", tags=["ORACLE"])
    ok(s.dispatch("artifacts.tag", id=d, tags=["Oracle"]))
    assert state(s, d)[0]["tags"] == ["Q3", "Oracle"]
    ok(s.dispatch("artifacts.untag", id=d, tags=["oracle"]))
    done = ok(s.dispatch("artifacts.untag_many", ids=[e], tags=["Oracle"]))
    assert done["changed"] == 1 and state(s, e)[0]["tags"] == []


def test_no_tag_reaches_the_run_history(s, home, three):
    for operation in ("artifacts.tag_many", "artifacts.untag_many"):
        ran = s.dispatch(operation, ids=three, tags=[MARKER])
        ok(ran)
        shown = ok(s.dispatch("runs.show", run_id=ran.run_id))
        assert MARKER not in str(shown)
    assert MARKER.encode() in catalog_bytes(home)  # undo holds it, for an hour


def test_a_module_that_asks_takes_it_back_itself(s, three):
    done = ok(as_(s, "maker", "artifacts.archive_many", ids=three))
    assert done["changed"] == 3 and "undo" not in done
