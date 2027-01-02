"""`parcel.undo`: what one take brought goes into the trash, and nothing else."""

from __future__ import annotations

from typing import Any

import pytest

from toft.session import Session
from toft.testing import failed, ok
from toft_parcel.catalog import BEGUN, DONE, ParcelCatalog, TakenRow
from toft_parcel.zipped import LINKS

from .conftest import PNG, export, file, note, parcel_of, take, warned
from .hostile import AT, ID, OTHER_ID, good, packed, zipped
from .test_take import documents, rows


def trash(s: Session) -> list[str]:
    docs = ok(s.dispatch("docs.list", status="trashed")).report["documents"]
    files = ok(s.dispatch("docs.library_list", status="trashed")).report["files"]
    return sorted(one["title"] for one in [*docs, *files])


def undo(s: Session, run_id: str, **more: Any) -> Any:
    return s.dispatch("parcel.undo", run_id=run_id, **more)


@pytest.fixture
def path(work, out):
    with work.level() as s:
        file(s, "logo.png")
        return export(s, out, note(s, "A", "![[logo.png]]"), note(s, "B"))


def test_it_puts_what_that_take_brought_into_the_trash_and_leaves_the_rest(home, path):
    with home.level() as s:
        note(s, "Mine", "[[A]]")
        done = ok(take(s, path)).report

        said = ok(undo(s, done["undo"]))

        assert documents(s) == ["Mine"] and trash(s) == ["A", "B", "logo.png"]
        assert [one["name"] for one in said.report["things"]] == ["logo.png", "A", "B"]
        assert said.report["trashed"] == 3
        # taken in again, it all comes back out of the trash
        again = ok(take(s, path)).report
        assert again["back"] == 3 and documents(s) == ["A", "B", "Mine"]


def test_what_was_here_before_stays(work, home, out, path):
    with home.level() as s:
        ok(take(s, path))
    with work.level() as s:
        more = export(s, out, "A", note(s, "C"))
    with home.level() as s:
        done = ok(take(s, more)).report
        assert (done["new"], done["here"]) == (1, 2)
        ok(undo(s, done["undo"]))
        assert documents(s) == ["A", "B"] and trash(s) == ["C"]


def state(s: Session, id_: str) -> tuple[Any, Any]:
    got = ok(s.dispatch("artifacts.get", id=id_)).report
    return got["status"], got["superseded_by"]


@pytest.mark.parametrize("trashed", [False, True], ids=["here", "in the trash"])
def test_what_was_here_keeps_its_place_when_one_comes_that_took_it_elsewhere(
    work, home, out, trashed
):
    with work.level() as s:
        old, new = note(s, "Old way"), note(s, "New way")
        ok(s.dispatch("artifacts.link", source=new, target=old, type="supersedes"))
        alone, both = export(s, out, old, name="alone"), export(s, out, old, new)
    with home.level() as s:
        ok(take(s, alone))
        if trashed:
            ok(s.dispatch("docs.delete", doc=old))
        assert state(s, old) == ("archived", None)

        dry, done = take(s, both, dry_run=True), take(s, both)

        assert ok(dry).report["links"] == ok(done).report["links"] == 0
        assert state(s, old) == ("archived", None) and state(s, new) == ("active", None)
        ok(undo(s, done.run_id))
        assert state(s, old) == ("archived", None)
        if trashed:
            ok(s.dispatch("docs.restore", doc=old))
        ok(s.dispatch("docs.unarchive", doc=old))
        assert warned(s.dispatch("artifacts.doctor")) == []


def test_what_came_and_lost_its_place_there_has_lost_it_after_an_undo_and_a_take_too(
    work, home, out
):
    with work.level() as s:
        old, new = note(s, "Old way"), note(s, "New way")
        ok(s.dispatch("artifacts.link", source=new, target=old, type="supersedes"))
        both = export(s, out, old, new)
    with home.level() as s:
        done = ok(take(s, both)).report
        assert done["links"] == 1 and state(s, old) == ("superseded", new)
        ok(undo(s, done["undo"]))
        again = ok(take(s, both)).report
        assert again["back"] == 2 and state(s, old) == ("superseded", new)
        assert warned(s.dispatch("artifacts.doctor")) == []


def test_a_strangers_parcel_takes_no_thing_of_mine_its_place(s, out):
    mine = note(s, "Mine")
    ok(s.dispatch("docs.archive", doc=mine))
    link = {"source": ID, "type": "supersedes", "target": mine, "revision": None,
            "created_at": AT, "written_by": "owner"}  # fmt: skip
    path = parcel_of(out, zipped(good() | {LINKS: packed([link])}))

    done = ok(take(s, path)).report

    assert done["links"] == 0 and state(s, mine) == ("archived", None)
    ok(undo(s, done["undo"]))
    ok(s.dispatch("docs.unarchive", doc=mine))
    assert state(s, mine) == ("active", None)


OF_ARTIFACTS = {
    "artifacts": "SELECT * FROM artifacts",
    "former_names": "SELECT name_key, artifact_id FROM former_names",
    "links": "SELECT * FROM links WHERE type != 'mentions'",  # those follow the texts
}
OF_DOCS = ("documents", "versions", "library_files", "own_fields", "designs", "design_lines",
           "design_numbers", "daily_logs", "drafts")  # fmt: skip


def kept(s: Session) -> set[tuple[Any, ...]]:
    """Each row of what the owner made."""
    asked = [("artifacts", name, sql) for name, sql in OF_ARTIFACTS.items()]
    asked += [("docs", name, f"SELECT * FROM {name}") for name in OF_DOCS]
    return {(name, *row) for module, name, sql in asked for row in rows(s, module, sql)}


def test_no_row_of_what_was_here_is_another_one_after_a_take_or_its_undo(work, home, out, clock):
    with work.level() as s:
        file(s, "logo.png", PNG + b"another")
        plan = note(s, "Plan", "![[logo.png]] [[Other]] [[Mine]]", tags=["a", "b"])
        other, new = note(s, "Other", "of work"), note(s, "New")
        day = ok(s.dispatch("docs.daily")).report["id"]
        design = ok(s.dispatch("docs.new", title="Design", kind="design")).report["id"]
        ok(s.dispatch("artifacts.link", source=new, target=other, type="supersedes"))
        path = export(s, out, plan, other, new, day, design)
    with home.level() as s:
        mine = note(s, "Mine", "[[Plan]] ![[logo.png]] [[Other]]", tags=["b"])
        ok(s.dispatch("artifacts.link", source=mine, target=note(s, "Other"), type="related_to"))
        ok(s.dispatch("docs.archive", doc="Other"))
        ok(s.dispatch("docs.delete", doc=note(s, "Plan", "of home")))
        ok(s.dispatch("docs.library_delete", file=file(s, "logo.png")))
        ok(s.dispatch("docs.new", title="Of home", kind="design"))
        log = ok(s.dispatch("docs.daily")).report
        ok(s.dispatch("docs.draft", id=mine, text="typed", base=1))
        before = kept(s)
        assert len(before) > 30
        clock.move(hours=1)

        done = ok(take(s, path, names={day: "Log of work"})).report

        assert done["new"] == 6 and before <= kept(s)
        ok(undo(s, done["undo"]))
        assert before <= kept(s)
        assert ok(s.dispatch("docs.daily")).report["id"] == log["id"]


def test_one_that_a_later_take_brought_back_is_that_ones(home, path):
    with home.level() as s:
        first = ok(take(s, path)).report["undo"]
        ok(s.dispatch("docs.delete", doc="A"))
        second = ok(take(s, path)).report["undo"]
        assert ok(undo(s, first)).report["trashed"] == 2
        assert documents(s) == ["A"]
        ok(undo(s, second))
        assert documents(s) == []


def test_what_the_owner_changed_since_goes_into_the_trash_with_the_change(home, path):
    with home.level() as s:
        done = ok(take(s, path)).report
        ok(s.dispatch("docs.save", doc="B", text="mine now"))
        ok(undo(s, done["undo"]))
        ok(s.dispatch("docs.restore", doc="B"))
        assert ok(s.dispatch("docs.show", doc="B")).report["text"] == "mine now"


def test_once_and_by_its_run_or_as_the_last_one(home, path):
    with home.level() as s:
        done = ok(take(s, path)).report
        ok(undo(s, "@last-run"))
        error = failed(undo(s, done["undo"]), "CHANGE_NOT_FOUND")
        assert "toft parcel take" in error.hint
        failed(undo(s, "01KBXH5T3M8C1R9YQ2VZ7WEAFD"), "CHANGE_NOT_FOUND")


def test_a_dry_run_names_them_and_leaves_them(home, path):
    with home.level() as s:
        done = ok(take(s, path)).report
        said = ok(undo(s, done["undo"], dry_run=True)).report
        assert said["trashed"] == 3 and len(said["things"]) == 3
        assert documents(s) == ["A", "B"]
        assert ok(undo(s, done["undo"])).report["trashed"] == 3


def test_those_that_can_be_undone_are_listed_the_newest_first(home, path):
    with home.level() as s:
        assert ok(s.dispatch("parcel.undoable")).report["changes"] == []
        first = take(s, path)
        ok(undo(s, first.run_id))
        second = take(s, path)
        assert warned(second) == []
        (one,) = ok(s.dispatch("parcel.undoable")).report["changes"]
        assert one["run_id"] == second.run_id and one["operation"] == "parcel.take"


# -- what no module here knows any more -----------------------------------------------------------


def holds_a_hologram(s: Session, run_id: str, state: str) -> TakenRow:
    """Make it a take that brought one thing more, of a plugin that is not here any more."""
    one = TakenRow(type="hologram", id=OTHER_ID, comes="new", digest="d")
    with ParcelCatalog.for_tenant(s.context) as catalog, catalog.transaction():
        catalog.execute("UPDATE takes SET state = ? WHERE run_id = ?", (state, run_id))
        catalog.execute(
            "INSERT INTO taken (run_id, seq, type, id, comes, digest) VALUES (?, 99, ?, ?, ?, ?)",
            (run_id, one.type, one.id, one.comes, one.digest),
        )
    return one


def remembered(s: Session, run_id: str) -> list[TakenRow]:
    with ParcelCatalog.for_tenant(s.context) as catalog:
        return catalog.taken(run_id)


def test_an_undo_takes_back_all_but_what_no_module_here_knows(home, path):
    with home.level() as s:
        run = ok(take(s, path)).report["undo"]
        one = holds_a_hologram(s, run, DONE)
        for _ in range(2):  # the second has that one alone left
            dry, done = undo(s, run, dry_run=True), undo(s, run)
            (error,) = done.errors
            assert warned(dry) == [error.code] == ["PARCEL_TYPE_NOT_HERE"]
            assert dry.report["things"] == done.report["things"]
            assert "a hologram" in error.message and run in error.hint
            assert documents(s) == [] and trash(s) == ["A", "B", "logo.png"]
            assert remembered(s, run) == [one]


def test_a_take_that_stopped_is_taken_back_but_for_it_and_later_takes_go_on(home, path):
    with home.level() as s:
        run = ok(take(s, path)).report["undo"]
        one = holds_a_hologram(s, run, BEGUN)
        done = ok(take(s, path))
        assert warned(done) == ["PARCEL_TYPE_NOT_HERE"] and done.report["new"] == 3
        assert remembered(s, run) == [one] and documents(s) == ["A", "B"]

        mended = s.dispatch("parcel.doctor", repair=True)
        (error,) = mended.errors
        assert error.code == "PARCEL_TYPE_NOT_HERE" and mended.status == "partial"
        assert documents(s) == ["A", "B"]
