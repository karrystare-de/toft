"""`artifacts.undo` takes back one change the owner made, that one only, or says that it can't
(ticket 47)."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from toft.artifacts.catalog import CHANGES_KEPT, MIGRATIONS, UNDO_FOR, ArtifactCatalog, Journal
from toft.cli.main import main
from toft.core.ages import stamp
from toft.core.tenant import TenantContext, toft_home
from toft.session import Session
from toft.testing import clock_at

from .conftest import MARKER, as_, catalog_bytes, err, ok, reg

KEPT = ("tags", "description", "stage", "status", "superseded_by")


def catalog() -> ArtifactCatalog:
    return ArtifactCatalog.for_tenant(TenantContext.at(toft_home(), "acme"))


def state(s: Session, aid: str) -> dict[str, Any]:
    shown = ok(s.dispatch("artifacts.get", id=aid))
    links = ok(s.dispatch("artifacts.related", id=aid))["links"]
    return {k: shown[k] for k in KEPT} | {"links": links}


@pytest.fixture
def a(s) -> str:
    """An artifact with a stage, two tags and a description."""
    aid = reg(s, "a", tags=["q3", "finance"], description="was")
    ok(s.dispatch("artifacts.set_stage", id=aid, stage="designed"))
    return aid


CHANGES = {
    "tag": ("artifacts.tag", {"tags": ["new", "Q3", "other"]}),
    "untag": ("artifacts.untag", {"tags": ["q3"]}),
    "describe": ("artifacts.describe", {"text": "now"}),
    "clear": ("artifacts.describe", {"text": ""}),
    "stage": ("artifacts.set_stage", {"stage": "building"}),
    "to_archived": ("artifacts.set_stage", {"stage": "archived"}),
    "archive": ("artifacts.set_status", {"status": "archived"}),
    "supersede": ("artifacts.set_status", {"status": "superseded", "superseded_by": "b"}),
}


@pytest.mark.parametrize("change", CHANGES)
def test_each_change_is_taken_back_exactly(s, a, change):
    reg(s, "b")
    operation, params = CHANGES[change]
    before = state(s, a)
    made = s.dispatch(operation, id=a, **params)
    assert state(s, a) != before
    assert ok(made)["undo"] == made.run_id
    undone = ok(s.dispatch("artifacts.undo", run_id=made.run_id))
    assert undone == {"id": a, "undone": operation, "run_id": made.run_id}
    assert state(s, a) == before
    err(s.dispatch("artifacts.undo", run_id=made.run_id), "CHANGE_NOT_FOUND")  # once


def test_a_link_goes_and_a_dropped_one_comes_back_as_it_was(s, a):
    b = reg(s, "b")
    made = s.dispatch("artifacts.link", source=a, type="explains", target=b)
    ok(s.dispatch("artifacts.undo", run_id=made.run_id))
    assert state(s, a)["links"] == state(s, b)["links"] == []
    link = ok(as_(s, "maker", "artifacts.link", source=a, type="explains", target=b))["link_id"]
    before = state(s, a)["links"]
    dropped = s.dispatch("artifacts.unlink", link_id=link)
    ok(s.dispatch("artifacts.undo", run_id=dropped.run_id))
    assert state(s, a)["links"] == before  # its id, its writer and its time too


def test_an_unlinked_copy_gets_the_revision_it_was_made_of_back(s, a):
    """Without it a copy (Use here) is a link of the owner's, and its page forgets the original."""
    given = {"source": a, "type": "derived_from", "target": reg(s, "b"), "revision": "3"}
    link = ok(as_(s, "maker", "artifacts.link", **given))["link_id"]
    dropped = s.dispatch("artifacts.unlink", link_id=link)
    ok(s.dispatch("artifacts.undo", run_id=dropped.run_id))
    (back,) = state(s, a)["links"]
    assert (back["link_id"], back["revision"]) == (link, "3")


def test_a_supersedes_link_puts_back_what_was_superseded_before(s, a):
    b, c = reg(s, "b"), reg(s, "c")
    ok(s.dispatch("artifacts.link", source=b, type="supersedes", target=a))
    before = state(s, a)
    made = s.dispatch("artifacts.link", source=c, type="supersedes", target=a)
    assert state(s, a)["superseded_by"] == c
    ok(s.dispatch("artifacts.undo", run_id=made.run_id))
    assert state(s, a) == before
    (link,) = [x["link_id"] for x in before["links"] if x["type"] == "supersedes"]
    unlinked = s.dispatch("artifacts.unlink", link_id=link)
    assert state(s, a)["status"] == "active"
    ok(s.dispatch("artifacts.undo", run_id=unlinked.run_id))
    assert state(s, a) == before


@pytest.mark.parametrize(
    ("change", "since", "why"),
    [
        ("describe", ("artifacts.describe", {"text": "again"}), "description was changed again"),
        ("stage", ("artifacts.set_stage", {"stage": "validated"}), "stage was changed again"),
        ("archive", ("artifacts.set_status", {"status": "active"}), "changed again"),
        ("stage", ("artifacts.set_status", {"status": "archived"}), "changed again"),
    ],
)
def test_what_a_later_change_set_is_left_alone(s, a, change, since, why):
    operation, params = CHANGES[change]
    made = s.dispatch(operation, id=a, **params)
    ok(s.dispatch(since[0], id=a, **since[1]))
    after = state(s, a)
    e = err(s.dispatch("artifacts.undo", run_id=made.run_id), "CHANGED_SINCE")
    assert why in e.message and "nothing was changed" in e.hint
    assert state(s, a) == after


def test_another_change_since_stays_and_does_not_stop_it(s, a):
    tagged = s.dispatch("artifacts.tag", id=a, tags=["new", "q3"])
    ok(s.dispatch("artifacts.tag", id=a, tags=["later"]))
    ok(s.dispatch("artifacts.describe", id=a, text="later too"))
    ok(s.dispatch("artifacts.undo", run_id=tagged.run_id))
    now = state(s, a)
    assert now["tags"] == ["q3", "finance", "later"] and now["description"] == "later too"
    gone = s.dispatch("artifacts.untag", id=a, tags=["q3", "finance"])
    ok(s.dispatch("artifacts.tag", id=a, tags=["Q3"]))  # back already, by another hand
    ok(s.dispatch("artifacts.undo", run_id=gone.run_id))
    assert state(s, a)["tags"] == ["later", "Q3", "finance"]


@pytest.mark.parametrize("change", CHANGES)
def test_an_undo_leaves_when_it_was_changed_to_a_change_of_the_same_moment(s, a, change):
    """Its module takes it back only as it made it (`artifacts.marks`): what somebody did to it in
    the millisecond of the change that is undone is not hidden by that undo."""
    reg(s, "b")
    operation, params = CHANGES[change]
    marks = lambda: ok(s.dispatch("artifacts.marks", ids=[a]))["artifacts"]  # noqa: E731
    with clock_at(datetime(2031, 5, 6, 9, tzinfo=UTC)):
        was = marks()
        made = s.dispatch(operation, id=a, **params)
        ok(s.dispatch("artifacts.undo", run_id=ok(made)["undo"]))
        assert marks() == was  # nobody did anything else
        made = s.dispatch(operation, id=a, **params)
        since, how = CHANGES["describe" if "tag" in change else "tag"]
        ok(s.dispatch(since, id=a, **how))
        ok(s.dispatch("artifacts.undo", run_id=ok(made)["undo"]))
        assert marks() != was


def test_what_a_toft_before_the_mark_changed_is_undone_as_it_would_have_been(home):
    """A row that it changed last, and each change that it kept, has the time of that change alone:
    so nobody else changed it since. What is changed by this toft has a mark, also in the same
    moment."""
    nine = datetime(2031, 5, 6, 9, tzinfo=UTC)
    at = [stamp(nine + timedelta(minutes=minute)) for minute in range(3)]

    class Before(ArtifactCatalog):
        MIGRATIONS = MIGRATIONS[:9]

    with Before(home / "tenants" / "acme" / "catalogs" / "artifacts.sqlite") as old:
        for id_ in ("01A", "01B"):
            old.execute(
                "INSERT INTO artifacts (id, type, module, name, name_key, description, created_at, "
                "updated_at) VALUES (?, 'report', 'maker', ?, ?, 'two', ?, ?)",
                (id_, id_, id_.lower(), at[0], at[2]),
            )
            for n, (was, now) in enumerate((("none", "one"), ("one", "two"))):
                what = Journal({id_: {"description": [was, now]}}, {id_: [at[n], at[n + 1]]})
                old.execute(
                    "INSERT INTO changes (run_id, operation, artifact, made_at, what) "
                    "VALUES (?, 'artifacts.describe', ?, ?, ?)",
                    (f"{id_}{n}", id_, at[n + 1], json.dumps(asdict(what))),
                )

    def changed() -> dict[str, str]:
        marks = ok(s.dispatch("artifacts.marks", ids=["01A", "01B"]))["artifacts"]
        return {one["id"]: one["changed"] for one in marks}

    with clock_at(nine + timedelta(minutes=2)), Session("acme") as s:
        assert changed() == {"01A": at[2], "01B": at[2]}
        ok(s.dispatch("artifacts.tag", id="01B", tags=["mine"]))
        for n in (1, 0):
            for id_ in ("01A", "01B"):
                ok(s.dispatch("artifacts.undo", run_id=f"{id_}{n}"))
            assert changed()["01A"] == at[n]
            assert changed()["01B"] not in at
        assert ok(s.dispatch("artifacts.get", id="01B"))["description"] == "none"


@pytest.mark.parametrize("last", [*CHANGES, "link"])
@pytest.mark.parametrize("first", [*CHANGES, "link"])
def test_two_changes_of_one_are_taken_back_one_after_the_other(s, a, first, last):
    """An undo puts back what lets the one before it go on, of whatever kind both are."""
    b = reg(s, "b")
    other = {"stage": {"stage": "validated"}, "tag": {"tags": ["more"]}, "untag": {"tags": ["f"]}}

    def change(which: str, again: bool) -> str | None:
        if which == "link":
            linked = s.dispatch("artifacts.link", source=a, type="explains", target=b)
            return linked.run_id if ok(linked).get("undo") else None
        operation, params = CHANGES[which]
        made = s.dispatch(operation, id=a, **(other.get(which, params) if again else params))
        return ok(made).get("undo")

    was = [state(s, a)]
    one = change(first, again=False)
    was.append(state(s, a))
    two = change(last, again=True)
    if two is not None:
        ok(s.dispatch("artifacts.undo", run_id=two))
    assert state(s, a) == was[1]
    ok(s.dispatch("artifacts.undo", run_id=one))
    assert state(s, a) == was[0]


def test_a_link_that_went_since_is_said(s, a):
    made = s.dispatch("artifacts.link", source=a, type="explains", target=reg(s, "b"))
    ok(s.dispatch("artifacts.unlink", link_id=ok(made)["link_id"]))
    e = err(s.dispatch("artifacts.undo", run_id=made.run_id), "CHANGED_SINCE")
    assert "gone already" in e.message


def test_a_name_taken_since_stops_it(s, a):
    made = s.dispatch("artifacts.set_status", id=a, status="archived")
    reg(s, "A")
    err(s.dispatch("artifacts.undo", run_id=made.run_id), "ARTIFACT_EXISTS")
    assert state(s, a)["status"] == "archived"


def test_what_changed_nothing_and_what_a_module_did_are_not_kept(s, a):
    ok(s.dispatch("artifacts.sort", id=a))
    for same in (
        s.dispatch("artifacts.tag", id=a, tags=["q3"]),
        s.dispatch("artifacts.describe", id=a, text="was"),
        s.dispatch("artifacts.sort", id=a),
    ):
        assert "undo" not in ok(same)
        err(s.dispatch("artifacts.undo", run_id=same.run_id), "CHANGE_NOT_FOUND")
    called = as_(s, "maker", "artifacts.set_status", id=a, status="archived")
    assert "undo" not in ok(called)
    err(s.dispatch("artifacts.undo", run_id=called.run_id), "CHANGE_NOT_FOUND")


def test_the_last_ones_are_kept_and_go_with_their_artifact(s, a, home):
    first = s.dispatch("artifacts.describe", id=a, text="text 0")
    for n in range(CHANGES_KEPT):
        last = s.dispatch("artifacts.describe", id=a, text=f"text {n + 1}")
    e = err(s.dispatch("artifacts.undo", run_id=first.run_id), "CHANGE_NOT_FOUND")
    assert "toft runs list --artifact" in e.hint
    ok(as_(s, "maker", "artifacts.remove", id=a))
    err(s.dispatch("artifacts.undo", run_id=last.run_id), "CHANGE_NOT_FOUND")


def test_the_newest_is_the_one_made_last_though_the_clock_was_put_back(s, a, home):
    with ArtifactCatalog(home / "tenants/acme/catalogs/artifacts.sqlite") as cat:
        for run_id in (*(f"Z{n:03}" for n in range(CHANGES_KEPT)), "A1", "A2"):
            with cat.transaction():
                cat.keep_change(run_id, "artifacts.describe", a, Journal())
        kept = [change.run_id for change in cat.kept_changes()]
    assert kept[:3] == ["A2", "A1", f"Z{CHANGES_KEPT - 1:03}"]
    assert (len(kept), kept[-1]) == (CHANGES_KEPT, "Z002")


def aged(by: timedelta) -> None:
    """Every kept change as if it was made `by` earlier."""
    with catalog() as cat:
        for row in cat.query("SELECT run_id, made_at FROM changes"):
            then = stamp(datetime.fromisoformat(row["made_at"]) - by)
            cat.execute("UPDATE changes SET made_at = ? WHERE run_id = ?", (then, row["run_id"]))


def test_what_it_replaced_is_kept_for_as_long_as_it_can_be_undone(s, a, home):
    ok(s.dispatch("artifacts.describe", id=a, text=f"typed by mistake: {MARKER}"))
    made = s.dispatch("artifacts.describe", id=a, text="what it is for")
    aged(UNDO_FOR - timedelta(minutes=1))
    ok(s.dispatch("artifacts.undo", run_id=made.run_id))
    made = s.dispatch("artifacts.describe", id=a, text="what it is for")
    aged(UNDO_FOR)
    e = err(s.dispatch("artifacts.undo", run_id=made.run_id), "CHANGE_NOT_FOUND")
    assert "hour" in e.hint


def test_what_can_be_undone_is_told_the_newest_first_and_none_of_what_was_replaced(s, a, home):
    def undoable() -> list[tuple[str, str, str]]:
        said = ok(s.dispatch("artifacts.undoable"))["changes"]
        assert MARKER not in str(said) and all(one["made_at"] for one in said)
        return [(one["run_id"], one["operation"], one["artifact"]) for one in said]

    ok(s.dispatch("artifacts.describe", id=a, text=MARKER))
    aged(UNDO_FOR)
    first = s.dispatch("artifacts.describe", id=a, text="what it is for")
    second = s.dispatch("artifacts.tag", id=a, tags=["new"])
    told = [(first.run_id, "artifacts.describe", a), (second.run_id, "artifacts.tag", a)]
    assert undoable() == told[::-1]
    ok(s.dispatch("artifacts.undo", run_id=second.run_id))
    assert undoable() == told[:1]
    # each that it tells of can be undone, and no other
    ok(s.dispatch("artifacts.undo", run_id=first.run_id))
    assert undoable() == []


def test_a_password_typed_in_a_description_is_in_no_file_once_it_can_not_be_undone(s, a, home):
    """Not in the change that corrected it, in the search index, or in a free page."""
    typed = "plumorchard9931"
    ok(s.dispatch("artifacts.describe", id=a, text=f"{typed} " * 40))
    ok(s.dispatch("artifacts.describe", id=a, text="what it is for"))
    assert typed.encode() in catalog_bytes(home)
    aged(UNDO_FOR)
    assert ok(s.dispatch("artifacts.search", text=typed))["artifacts"] == []
    assert typed.encode() in catalog_bytes(home)  # a read writes nothing
    ok(s.dispatch("artifacts.tag", id=a, tags=["x"]))  # any change to the level's artifacts
    assert typed[:6].encode() not in catalog_bytes(home)


@pytest.mark.parametrize("how", ["a change of a module's", "doctor --repair", "an undo"])
def test_whatever_writes_erases_what_can_not_be_undone(s, a, home, how):
    ok(s.dispatch("artifacts.describe", id=a, text=f"typed by mistake: {MARKER}"))
    made = s.dispatch("artifacts.describe", id=a, text="what it is for")
    aged(UNDO_FOR)
    if how == "an undo":
        err(s.dispatch("artifacts.undo", run_id=made.run_id), "CHANGE_NOT_FOUND")
    elif how == "doctor --repair":
        ok(s.dispatch("artifacts.doctor", repair=True))
    else:
        reg(s, "b")
    assert MARKER.encode() not in catalog_bytes(home)


def test_an_archived_tenant_is_left_as_it_is(home):
    with Session("acme") as s:
        ok(s.dispatch("artifacts.describe", id=reg(s, "a"), text="now"))
    aged(UNDO_FOR)
    assert main(["tenant", "archive", "acme"]) == 0
    with Session("acme") as s:
        ok(s.dispatch("artifacts.find"))
    with catalog() as cat:
        assert len(cat.query("SELECT * FROM changes")) == 1


def test_it_is_a_change_of_its_own_level(home):
    with Session("acme") as s, Session("beta") as other:
        aid = reg(s, "a")
        made = s.dispatch("artifacts.tag", id=aid, tags=["x"])
        err(s.personal.dispatch("artifacts.undo", run_id=made.run_id), "PERSONAL_READ_ONLY")
        err(other.dispatch("artifacts.undo", run_id=made.run_id), "CHANGE_NOT_FOUND")
        run = ok(s.dispatch("runs.show", run_id=made.run_id))
        assert run["result"]["report"] == {"id": aid}  # what it replaced is not in history
        ok(s.dispatch("artifacts.undo", run_id=made.run_id))


def test_no_secret_is_kept_with_a_change(s, a, home):
    err(s.dispatch("artifacts.describe", id=a, text=f"password={MARKER}1X"), "SECRET_IN_TEXT")
    assert MARKER.encode() not in catalog_bytes(home)
    with catalog() as cat:
        assert [c["operation"] for c in cat.query("SELECT operation FROM changes")] == [
            "artifacts.set_stage"
        ]
