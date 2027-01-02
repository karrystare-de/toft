"""`parcel.undo`: what one take brought goes into the trash, and nothing else."""

from __future__ import annotations

from typing import Any

import pytest

from toft.session import Session
from toft.testing import failed, ok

from .conftest import export, file, note, take, warned


def documents(s: Session) -> list[str]:
    return sorted(one["title"] for one in ok(s.dispatch("docs.list")).report["documents"])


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
        assert said["trashed"] == 0 and len(said["things"]) == 3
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
