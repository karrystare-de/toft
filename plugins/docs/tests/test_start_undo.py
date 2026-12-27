"""Undo of a project started from a design: it looks at everything first, takes back only what the
start made and nobody changed since, and ends what it began."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from toft.session import Session
from toft_docs.catalog import DocsCatalog

from .conftest import catalog_file, ok, refused
from .start_kit import (
    LOST,
    NAME,
    begin,
    broken,
    found_by_doctor,
    killed,
    later,
    links,
    package,
    projects,
    repaired,
    session_in,
    stage,
    starts_kept,
    state,
    tasks,
)  # fmt: skip


def undo(s: Session, run: str) -> Any:
    return s.dispatch("docs.undo", run_id=run)


def folder(s: Session, name: str = NAME) -> Path:
    return Path(ok(s.dispatch("storage.show", scope=name))["path"])


def test_undo_takes_all_of_it_back_once(s, design):
    was = state(s, design)
    run = ok(begin(s, design))["undo"]
    done = ok(undo(s, run))
    assert (done["undone"], done["project"], done["tasks"]) == ("docs.start_project", NAME, 2)
    assert done["stays"] == [] and "toft storage trash-list" in done["note"]
    assert state(s, design) == was
    refused(undo(s, run), "CHANGE_NOT_FOUND")
    assert ok(begin(s, design))["project"] == NAME  # its name is free again


def undoable(s: Session) -> list[tuple[str, str, str]]:
    kept = ok(s.dispatch("docs.undoable"))["changes"]
    return [(one["run_id"], one["operation"], one["artifact"]) for one in kept]


def test_it_is_among_what_can_be_undone_for_its_hour(s, design, monkeypatch):
    before = undoable(s)  # the ticks of its checklist
    done = ok(begin(s, design))
    started = (done["undo"], "docs.start_project", done["project_id"])
    assert undoable(s) == [started, *before]
    ok(undo(s, done["undo"]))
    assert undoable(s) == before != []
    ok(begin(s, design))
    later(monkeypatch, minutes=61)
    assert undoable(s) == []


def test_no_file_holds_what_was_kept_of_it_once_it_is_over(s, design):
    """The questions' words are in what a start keeps, whatever becomes of the design."""
    with closing(sqlite3.connect(catalog_file())) as other:  # a console: the log stays while it is
        other.execute("SELECT count(*) FROM documents").fetchone()
        run = ok(begin(s, design))["undo"]
        assert holding(b'"project_id"') and b"docs.sqlite-wal" in b" ".join(holding(b""))
        ok(undo(s, run))
        assert holding(b"") and not holding(b'"project_id"')


def test_nor_after_its_hour_once_another_is_begun(s, design, monkeypatch):
    first = ok(begin(s, design))["project_id"].encode()
    later(monkeypatch, minutes=61)
    with closing(sqlite3.connect(catalog_file())) as other:
        other.execute("SELECT count(*) FROM documents").fetchone()
        assert holding(first)
        ok(begin(s, design, name="second"))
        assert holding(b"") and not holding(first)


def holding(words: bytes) -> list[bytes]:
    """The files of docs' catalog that have these words."""
    files = catalog_file().parent.glob("docs.sqlite*")
    return [one.name.encode() for one in files if words in one.read_bytes()]


def test_a_project_that_was_renamed_is_the_one_that_goes(s, design):
    """And one that has its first name by now is another."""
    run = ok(begin(s, design))["undo"]
    ok(s.dispatch("storage.rename", scope=NAME, new="extract"))
    ok(s.dispatch("storage.create", scope=NAME, kind="project"))
    assert ok(undo(s, run))["project"] == "extract"
    assert projects(s) == [NAME] and tasks(s) == [] and stage(s, design) == "designed"


def test_a_project_that_comes_back_from_the_trash_after_undo_is_not_the_designs(s, design):
    was = links(s, design)
    ok(undo(s, ok(begin(s, design))["undo"]))
    (item,) = ok(s.dispatch("storage.trash_list"))["trash"]
    ok(s.dispatch("storage.restore", trash_id=item["trash_id"]))
    assert projects(s) == [NAME] and links(s, design) == was
    (billing,) = ok(s.dispatch("work.initiatives"))["initiatives"]
    its = ok(s.dispatch("work.initiative_show", initiative=billing["id"]))
    assert NAME not in str(its["things"]) and "The design" not in str(its["tasks"])


def test_the_owner_trashed_the_project_first(s, design):
    """Undo takes back the rest then."""
    was = state(s, design)
    run = ok(begin(s, design))["undo"]
    ok(s.dispatch("storage.trash", scope=NAME))
    ok(undo(s, run))
    assert state(s, design) == was


def test_the_design_stays_where_it_is_while_another_project_implements_it(s, design):
    """Two projects from one design, and the first is undone, then the second."""
    first, second = ok(begin(s, design)), ok(begin(s, design, name="second"))
    done = ok(undo(s, first["undo"]))
    assert "another project implements it" in done["note"] and len(done["stays"]) == 1
    assert (stage(s, design), projects(s)) == ("building", ["second"])
    ok(undo(s, second["undo"]))
    assert (stage(s, design), projects(s)) == ("building", [])  # the second did not move it


# -- what it refuses: nothing is changed then ----------------------------------------------------


def test_the_stage_was_changed(s, design):
    run = ok(begin(s, design))["undo"]
    s.dispatch("artifacts.set_stage", id=design, stage="validated")
    after = state(s, design)
    e = refused(undo(s, run), "CHANGED_SINCE")
    assert "stage" in e.message and f"toft storage trash {NAME}" in e.hint
    assert state(s, design) == after
    s.dispatch("artifacts.set_stage", id=design, stage="building")
    ok(undo(s, run))


def test_a_task_was_changed(s, design):
    done = ok(begin(s, design))
    after = state(s, design)
    ok(s.dispatch("work.set_status", status="done", tasks=[done["tasks"][0]["id"]]))
    assert "a task" in refused(undo(s, done["undo"]), "CHANGED_SINCE").message
    ok(s.dispatch("work.set_status", status="open", tasks=[done["tasks"][0]["id"]]))
    assert state(s, design) == after and starts_kept() == []


@pytest.mark.parametrize(
    ("operation", "given"),
    [("set_due", {"due": "2027-02-01"}), ("set_priority", {"priority": "high"}),
     ("add", {"line": "Ask the DBA !high"})],
)  # fmt: skip
def test_a_task_got_a_day_a_priority_or_a_subtask_in_one_line(s, design, operation, given):
    """Each is the owner's word on it, which an undo would take along."""
    done = ok(begin(s, design))
    task = done["tasks"][0]["id"]
    ok(s.read("work.read_line", line="Ask the DBA !high"))  # what is read changes nothing
    to = {"parent": task} if operation == "add" else {"tasks": [task]}
    ok(s.dispatch(f"work.{operation}", **given, **to))
    after = state(s, design)
    assert "a task" in refused(undo(s, done["undo"]), "CHANGED_SINCE").message
    assert state(s, design) == after and starts_kept() == [] and projects(s) == [NAME]


@pytest.mark.parametrize("change", ["a file added", "a file changed"])
def test_the_project_holds_what_toft_did_not_write(s, design, change):
    run = ok(begin(s, design))["undo"]
    name = "notes.txt" if change == "a file added" else "README.md"
    (folder(s) / name).write_text("mine\n", encoding="utf-8")
    after = state(s, design)
    e = refused(undo(s, run), "CHANGED_SINCE")
    assert name in e.message and f"toft storage trash {NAME}" in e.hint
    assert state(s, design) == after and (folder(s) / name).read_text("utf-8") == "mine\n"


def test_a_package_that_was_refreshed_is_tofts_own(s, design):
    run = ok(begin(s, design))["undo"]
    ok(s.dispatch("storage.context", scope=NAME))
    ok(undo(s, run))
    assert projects(s) == []


def test_the_design_is_in_the_trash(s, design):
    """Also when this start did not move it, as another had."""
    ok(begin(s, design))
    done = ok(begin(s, design, name="second"))
    ok(s.dispatch("docs.delete", doc=design))
    was = sorted(tasks(s)), sorted(projects(s))
    assert len(was[0]) == 4
    refused(undo(s, done["undo"]), "DOCUMENT_TRASHED")
    assert (sorted(tasks(s)), sorted(projects(s))) == was and starts_kept() == []
    ok(s.dispatch("docs.restore", doc=design))
    ok(undo(s, done["undo"]))
    assert projects(s) == [NAME] and len(tasks(s)) == 2


@pytest.mark.skipif(os.name != "nt", reason="only Windows keeps a folder that a program is in")
def test_a_program_has_the_projects_folder_open(s, design):
    run = ok(begin(s, design))["undo"]
    after = state(s, design)
    with (folder(s) / "README.md").open("rb"):
        done = undo(s, run)
        assert not done.ok and done.errors[0].hint
        assert state(s, design) == after and starts_kept() == []
    ok(undo(s, run))
    assert projects(s) == [] and stage(s, design) == "designed"


def test_the_trash_refuses_the_project_after_the_look(s, design, monkeypatch):
    """On every system. Undo has its hour still, and no new one."""
    run = ok(begin(s, design))["undo"]
    after, held = state(s, design), kept_at()
    with broken(monkeypatch, "storage.trash", after=False, by=LOST):
        refused(undo(s, run), "DISK_FULL")
    assert state(s, design) == after and starts_kept() == [] and kept_at() == held
    later(monkeypatch, minutes=70)
    refused(undo(s, run), "CHANGE_NOT_FOUND")
    assert state(s, design) == after


def kept_at() -> list[str]:
    with DocsCatalog(catalog_file()) as catalog:
        return [row["held_at"] for row in catalog.query("SELECT held_at FROM starts")]


def test_a_refused_undo_is_no_new_hour(s, design, monkeypatch):
    done = ok(begin(s, design))
    after = state(s, design)
    later(monkeypatch, minutes=50)
    ok(s.dispatch("work.set_status", status="done", tasks=[done["tasks"][0]["id"]]))
    refused(undo(s, done["undo"]), "CHANGED_SINCE")
    ok(s.dispatch("work.set_status", status="open", tasks=[done["tasks"][0]["id"]]))
    later(monkeypatch, minutes=70)
    refused(undo(s, done["undo"]), "CHANGE_NOT_FOUND")
    assert state(s, design) == after and starts_kept() == []


# -- what stops it halfway -----------------------------------------------------------------------


@pytest.mark.parametrize("step", ["work.undo_for", "artifacts.relink", "artifacts.set_stage"])
def test_when_a_step_fails_undo_again_ends_it(s, design, monkeypatch, step):
    was = state(s, design)
    run = ok(begin(s, design))["undo"]
    with broken(monkeypatch, step, after=False, by=LOST):
        refused(undo(s, run), "DISK_FULL")
    assert starts_kept() == [("undoing",)] and projects(s) == []
    later(monkeypatch, minutes=70)  # what is left of it goes at any time
    assert [one[0] for one in undoable(s)] == [run]
    shown = ok(s.dispatch("docs.design_show", doc=design))["unfinished_start"]
    assert shown["back"] is True and shown["run_id"] == run
    ok(undo(s, run))
    assert state(s, design) == was and starts_kept() == []


@pytest.mark.parametrize("by", ["repair", "Undo", "the next start"])
def test_after_a_kill_at_any_step(s, design, monkeypatch, tmp_path, by):
    before = state(s, design)
    run = ok(begin(s, design))["undo"]
    made = state(s, design)
    homes = killed(s, design, monkeypatch, tmp_path, lambda: ok(undo(s, run)))
    assert len(homes) >= 5
    begun, ends = [], []
    for home in homes.values() if by == "repair" else list(homes.values())[1::3]:
        with session_in(monkeypatch, home) as after:
            begun.append(bool(starts_kept()))
            if by == "Undo" and begun[-1]:
                ok(undo(after, run))
            elif by == "the next start" and begun[-1]:
                done = begin(after, design)
                assert done.ok and [w.code for w in done.warnings] == ["START_TAKEN_BACK"]
                assert projects(after) == [NAME] and len(tasks(after)) == 2
                ok(undo(after, done.report["undo"]))
            ends.append(repaired(after, design))
    # the first thing it writes is that it is at it: from then on it is taken back
    first = begun.index(True)
    assert ends[:first] == [made] * first and ends[first:] == [before] * (len(ends) - first)


@pytest.mark.parametrize("wait", [{"minutes": 0}, {"hours": 2}], ids=["at once", "in two hours"])
def test_a_task_was_ticked_after_the_kill(s, design, monkeypatch, tmp_path, wait):
    """Killed before the project was gone: it stays, whenever repair comes, and that is said.
    Killed after: only the task stays."""
    done = ok(begin(s, design))
    homes = killed(s, design, monkeypatch, tmp_path, lambda: ok(undo(s, done["undo"])))
    first, seen = done["tasks"][0]["id"], []
    for home in homes.values():
        with session_in(monkeypatch, home) as after:
            if not starts_kept() or len(tasks(after)) < 2:
                continue
            ok(after.dispatch("work.set_status", status="done", tasks=[first]))
            later(monkeypatch, **wait)
            was = state(after, design)
            said = after.dispatch("docs.doctor", repair=True)
            assert said.ok and [w.code for w in said.warnings] == ["START_LEFT"]
            told = said.warnings[0].message
            assert "changed since" in told and told.count("starting the project") == 1
            assert starts_kept() == [] and found_by_doctor(after) == []
            seen.append(bool(was[-1]))
            if was[-1]:
                assert state(after, design) == was
            else:
                assert stage(after, design) == "designed" and len(tasks(after)) == 1
            assert begin(after, design, name="another").ok  # the design is free for it
    assert set(seen) == {True, False}


def test_a_restore_forgets_what_can_be_undone(s, design):
    ok(begin(s, design))
    with closing(DocsCatalog(catalog_file())) as catalog:
        catalog.carry_over(None)
        assert catalog.query("SELECT * FROM starts") == []


def test_the_package_goes_with_the_project(s, design):
    ok(begin(s, design))
    assert "tasks.md" in package(s, NAME)
