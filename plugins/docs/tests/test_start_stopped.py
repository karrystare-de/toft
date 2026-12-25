"""What a kill of `docs.start_project` leaves, and who ends it: the same call, `toft docs doctor
--repair` or Undo. A later state of the owner's wins, what an earlier call made is not taken back
as a later one fails, and what is not theirs is never taken for theirs."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from toft.core.tenant import toft_home
from toft.dispatch import HandlerContext
from toft.session import Session
from toft.testing import inline_session
from toft_docs.catalog import DocsCatalog

from .conftest import catalog_file, ok, refused, rows
from .start_kit import (
    LOST,
    MODULES,
    NAME,
    as_it_was_held,
    begin,
    broken,
    elsewhere,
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


@dataclass(frozen=True)
class Stopped:
    """A start that was killed: `at(step)` is a home as it was left right after that step."""

    design: str
    homes: dict[str, Path]
    to: Path

    def __call__(self, step: str) -> Path:
        kept = next(home for name, home in self.homes.items() if name.endswith(step))
        copy = self.to / f"{len(list(self.to.iterdir()))}"
        return Path(shutil.copytree(kept, copy))


_made: list[tuple[str, dict[str, Path]]] = []  # once for all of them, as it takes its time


@pytest.fixture
def at(request, monkeypatch, tmp_path, tmp_path_factory) -> Stopped:
    if not _made:
        s, design = (request.getfixturevalue(name) for name in ("s", "design"))
        to = tmp_path_factory.mktemp("stopped")
        _made.append((design, killed(s, design, monkeypatch, to, lambda: ok(begin(s, design)))))
    (design, homes), to = _made[0], tmp_path / "copies"
    to.mkdir()
    return Stopped(design, homes, to)


def repair(s: Session) -> Any:
    return s.dispatch("docs.doctor", repair=True)


# -- a kill at any step --------------------------------------------------------------------------


def test_after_a_kill_at_any_step_repair_ends_it(s, design, monkeypatch, tmp_path):
    before = state(s, design)
    homes = killed(s, design, monkeypatch, tmp_path, lambda: ok(begin(s, design)))
    assert len(homes) >= 6
    ends = {}
    for step, home in homes.items():
        with session_in(monkeypatch, home) as after:
            ends[step] = repaired(after, design)
            if ends[step] != before:
                assert "tasks.md" in package(after, NAME)
    whole = list(ends.values())[-1]
    assert whole != before and whole[-1] == [NAME]
    assert {step: end for step, end in ends.items() if end not in (before, whole)} == {}
    # from its first word on, which is before the project, it is gone on with
    steps = [step.split(" ", 1)[1] for step, end in ends.items() if end == whole]
    assert steps[0] == "docs"
    made_by = {"storage.create", "artifacts.relink", "artifacts.set_stage", "work.create_for"}
    assert made_by <= set(steps)


def test_after_a_kill_while_the_tasks_are_made_the_same_call_goes_on(
    s, design, monkeypatch, tmp_path
):
    homes = killed(s, design, monkeypatch, tmp_path, lambda: ok(begin(s, design)))
    names = list(homes)
    moved = next(n for n, name in enumerate(names) if name.endswith("artifacts.set_stage"))
    made = next(n for n, name in enumerate(names) if name.endswith("work.create_for"))
    assert made - moved >= 2
    for name in names[moved : made + 1]:
        with session_in(monkeypatch, homes[name]) as after:
            done = begin(after, design)
            assert done.ok and [w.code for w in done.warnings] == ["START_RESUMED"], name
            assert len(tasks(after)) == 2 and projects(after) == [NAME]
            of = links(after, done.report["project_id"])
            assert sum(type_ == "part_of" for type_, _, _ in of) == 3  # and Billing
            ok(after.dispatch("docs.undo", run_id=done.report["undo"]))
            assert (stage(after, design), tasks(after), projects(after)) == ("designed", [], [])


def test_the_same_call_goes_on_as_it_was_asked_for_then(s, design, monkeypatch, tmp_path):
    homes = killed(s, design, monkeypatch, tmp_path, lambda: ok(begin(s, design, leave_out=[7])))
    (made,) = [home for step, home in homes.items() if step.endswith("storage.create")]
    with session_in(monkeypatch, made) as after:
        assert found_by_doctor(after) == ["START_UNFINISHED"]
        shown = ok(after.dispatch("docs.design_show", doc=design))["unfinished_start"]
        assert (shown["project"], shown["back"]) == (NAME, False)
        e = refused(begin(after, design, name="other"), "START_UNFINISHED")
        assert f"--name {NAME}" in e.hint and f"toft docs undo {shown['run_id']}" in e.hint
        said = begin(after, design, dry_run=True)
        assert [w.code for w in said.warnings] == ["START_RESUMED"] and said.report["dry_run"]
        done = begin(after, design)
        assert done.ok and [w.code for w in done.warnings] == ["START_RESUMED"]
        assert [one["line"] for one in done.report["tasks"]] == [10]
        assert projects(after) == [NAME] and len(tasks(after)) == 1
        # what an undo of it takes is the run that began it, and run history keeps that
        assert done.report["undo"] == shown["run_id"] != done.run_id
        its = "SELECT json_extract(result_json, '$.report.undo') FROM runs WHERE id = ?"
        assert rows(its, done.run_id, module="runs") == [(shown["run_id"],)]
        assert ok(after.dispatch("docs.doctor"))["findings"] == []


def test_a_move_whose_kill_came_before_its_note_is_toft_s(at, monkeypatch):
    design = at.design
    with session_in(monkeypatch, at("artifacts.set_stage")) as after:
        assert stage(after, design) == "building"
        done = begin(after, design)
        assert done.ok and [w.code for w in done.warnings] == ["START_RESUMED"]
        ok(after.dispatch("docs.undo", run_id=done.report["undo"]))
        assert (stage(after, design), projects(after)) == ("designed", [])


@pytest.mark.parametrize("step", ["storage.create", "artifacts.set_stage", "work.create_for"])
def test_undo_takes_a_halfway_one_back_too(at, monkeypatch, step):
    design = at.design
    with session_in(monkeypatch, at(step)) as after:
        run = ok(after.dispatch("docs.design_show", doc=design))["unfinished_start"]["run_id"]
        later(monkeypatch, hours=30)
        ok(after.dispatch("docs.undo", run_id=run))
        assert (stage(after, design), tasks(after), projects(after)) == ("designed", [], [])
        assert starts_kept() == []


@pytest.mark.parametrize("by", ["the same call", "Undo"])
@pytest.mark.parametrize("last", ["CLAUDE.md", ".gitkeep"])
def test_one_that_was_killed_in_the_middle_of_the_project_leaves_no_file(
    s, design, monkeypatch, tmp_path, last, by
):
    """No scope has the files yet, and one is half written: they are toft's all the same."""
    was = state(s, design)
    with session_in(monkeypatch, killed_before(last, s, design, monkeypatch, tmp_path)) as after:
        folder = toft_home() / "tenants/t/files" / NAME
        assert [p for p in folder.rglob(".*.tmp") if ".git" not in p.parts]
        if by == "Undo":
            row = ok(after.dispatch("docs.design_show", doc=design))["unfinished_start"]
            assert ok(after.dispatch("docs.undo", run_id=row["run_id"]))["stays"] == []
            assert not folder.exists()
        done = begin(after, design)
        assert done.ok and not [p for p in folder.rglob(".*.tmp") if ".git" not in p.parts]
        ok(after.dispatch("docs.undo", run_id=done.report["undo"]))  # nothing there is another's
        assert state(after, design) == was


def killed_before(last: str, s: Session, design: str, monkeypatch, tmp_path) -> Path:
    """The home as a kill leaves it right before the project's file `last` is in its place."""
    copy, real = tmp_path / "killed", os.replace

    def replacing(source: Any, target: Any, *args: Any, **kwargs: Any) -> None:
        if Path(str(target)).name == last and not copy.exists():
            shutil.copytree(toft_home(), copy, ignore=shutil.ignore_patterns("*-shm"))
        real(source, target, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", replacing)
        ok(begin(s, design))
    return copy


# -- a later state of the owner's wins -----------------------------------------------------------


@pytest.mark.parametrize("step", ["storage.create", "work.create_for"])
@pytest.mark.parametrize("by", ["repair", "the same call"])
def test_a_stage_that_was_moved_since_stays(at, monkeypatch, step, by):
    design = at.design
    with session_in(monkeypatch, at(step)) as after:
        assert after.dispatch("artifacts.set_stage", id=design, stage="in_use").ok
        later(monkeypatch, days=3)
        done = repair(after) if by == "repair" else begin(after, design)
        assert done.ok and stage(after, design) == "in_use"
        kept = [w for w in done.warnings if w.code == "STAGE_KEPT"]
        assert len(kept) == (step == "storage.create") and all("in use" in w.message for w in kept)
        if by != "repair":
            assert done.report["stage"] == "in_use"
        assert projects(after) == [NAME] and len(tasks(after)) == 2 and starts_kept() == []


def test_a_design_that_was_archived_since_stays_so(at, monkeypatch):
    design = at.design
    for step in ("storage.create", "work.create_for"):
        with session_in(monkeypatch, at(step)) as after:
            ok(after.dispatch("artifacts.set_status", id=design, status="archived"))
            assert repair(after).ok
            said = ok(after.dispatch("artifacts.get", id=design))
            assert said["status"] == "archived" and starts_kept() == []
            assert projects(after) == [NAME] and len(tasks(after)) == 2


def test_an_initiative_that_was_archived_since_is_left_out(at, monkeypatch):
    design = at.design
    with session_in(monkeypatch, at("storage.create")) as after:
        (billing,) = ok(after.dispatch("work.initiatives"))["initiatives"]
        ok(after.dispatch("artifacts.set_status", id=billing["id"], status="archived"))
        later(monkeypatch, days=7)
        done = begin(after, design)
        assert done.ok
        assert [w.code for w in done.warnings] == ["START_RESUMED", "INITIATIVE_LEFT_OUT"]
        assert projects(after) == [NAME] and len(tasks(after)) == 2


def test_a_task_that_was_renamed_since_is_the_same_one(at, monkeypatch):
    design = at.design
    with session_in(monkeypatch, at("work.create_for")) as after:
        listed = ok(after.dispatch("work.list"))["tasks"]
        ok(after.dispatch("work.update", task=listed[0]["id"], title="Ask Ana"))
        done = begin(after, design)
        assert done.ok and {one["id"] for one in done.report["tasks"]} == {x["id"] for x in listed}
        assert len(tasks(after)) == 2 and "Ask Ana" in tasks(after)


def test_a_project_that_was_renamed_since_is_the_same_one(at, monkeypatch):
    design = at.design
    with session_in(monkeypatch, at("storage.create")) as after:
        ok(after.dispatch("storage.rename", scope=NAME, new="extract"))
        assert begin(after, design).ok
        assert projects(after) == ["extract"] and "tasks.md" in package(after, "extract")


def test_a_design_that_is_in_the_trash_ends_it_as_it_stands(at, monkeypatch):
    design = at.design
    with session_in(monkeypatch, at("work.create_for")) as after:
        ok(after.dispatch("docs.delete", doc=design))
        done = repair(after)
        assert done.ok and [w.code for w in done.warnings] == ["START_LEFT"]
        assert "in the trash" in done.warnings[0].message and "2 tasks" in done.warnings[0].message
        assert projects(after) == [NAME] and len(tasks(after)) == 2 and starts_kept() == []


@pytest.mark.parametrize("for_good", [False, True], ids=["in the trash", "for good"])
def test_a_project_that_the_owner_took_away_is_not_made_again(at, monkeypatch, for_good):
    with session_in(monkeypatch, at("work.create_for")) as after:
        ok(after.dispatch("storage.trash", scope=NAME))
        if for_good:
            ok(after.dispatch("storage.gc", older_than="0s"))
        assert ok(after.dispatch("docs.design_show", doc=at.design))["unfinished_start"]["back"]
        ok(repair(after))
        assert (stage(after, at.design), tasks(after)) == ("designed", [])
        assert projects(after) == [] and starts_kept() == []


def test_nor_does_the_design_go_back_when_it_was_moved_meanwhile(at, monkeypatch):
    with session_in(monkeypatch, at("work.create_for")) as after:
        ok(after.dispatch("storage.trash", scope=NAME))
        assert after.dispatch("artifacts.set_stage", id=at.design, stage="in_use").ok
        ok(repair(after))
        assert (stage(after, at.design), tasks(after), starts_kept()) == ("in_use", [], [])


# -- what is not the start's ---------------------------------------------------------------------


@pytest.mark.parametrize("by", ["the same call", "repair"])
def test_a_project_the_owner_made_under_that_name_is_theirs(at, monkeypatch, by):
    """Killed right after its record, before there was a project."""
    design = at.design
    with session_in(monkeypatch, at(" docs")) as after:
        assert starts_kept() == [("making",)] and projects(after) == []
        made = after.dispatch(
            "storage.create", scope=NAME, kind="project", project={"kind": "script"}
        )
        mine = Path(ok(made)["path"], "mine.py")
        mine.write_text("print(1)\n", encoding="utf-8")
        if by == "repair":
            assert repair(after).ok
        else:
            refused(begin(after, design), "SCOPE_EXISTS")
        assert starts_kept() == [] and projects(after) == [NAME] and tasks(after) == []
        assert mine.is_file() and links(after, design) == {("part_of", "->", "Billing")}
        done = ok(begin(after, design, name="another"))
        ok(after.dispatch("docs.undo", run_id=done["undo"]))
        assert projects(after) == [NAME] and mine.is_file()


def test_repair_says_that_the_name_was_taken(at, monkeypatch):
    design = at.design
    with session_in(monkeypatch, at(" docs")) as after:
        ok(after.dispatch("storage.create", scope=NAME))  # a folder, not even a project
        done = repair(after)
        assert done.ok and [w.code for w in done.warnings] == ["START_LEFT"]
        assert "no project was made" in done.warnings[0].message
        assert f"toft docs start-project {design}" in done.warnings[0].hint
        assert starts_kept() == [] and tasks(after) == []


# -- a later call that fails ---------------------------------------------------------------------


@pytest.mark.parametrize("step", ["work.create_for", "artifacts.set_stage"])
def test_what_an_earlier_call_made_stays_when_going_on_fails(at, monkeypatch, step):
    design = at.design
    with session_in(monkeypatch, at("artifacts.relink")) as after:
        top = Path(ok(after.dispatch("storage.show", scope=NAME))["path"])
        with broken(monkeypatch, step, after=False, by=LOST):
            e = refused(begin(after, design), "DISK_FULL")
        assert f"What was made stays: the project {NAME}" in e.hint and projects(after) == [NAME]
        assert "Go on with it: toft docs start-project" in e.hint and "toft docs undo" in e.hint
        (top / "mine.py").write_text("print(1)\n", encoding="utf-8")
        with broken(monkeypatch, step, after=False, by=LOST):
            assert repair(after).report["repaired"][0]["outcome"] == "failed"
        assert projects(after) == [NAME] and (top / "mine.py").is_file()
        assert begin(after, design).ok and len(tasks(after)) == 2


def test_what_can_not_be_taken_back_is_said_and_ended_by_any_of_them(s, design, monkeypatch):
    was = state(s, design)
    ends: dict[str, Callable[[str], Any]] = {
        "repair": lambda run: repair(s),
        "Undo": lambda run: s.dispatch("docs.undo", run_id=run),
    }
    for step, nth in (("storage.trash", 1), ("artifacts.set_stage", 2)):
        for end in ends.values():
            with (
                broken(monkeypatch, "work.create_for", after=False, by=LOST),
                broken(monkeypatch, step, after=False, by=LOST, nth=nth),
            ):
                e = refused(begin(s, design), "DISK_FULL")
            assert "Free some room." in e.hint and "could not all be taken back" in e.hint
            assert found_by_doctor(s) == ["START_UNFINISHED"]
            refused(begin(s, design, dry_run=True), "START_UNFINISHED")
            run = e.hint.split("toft docs undo ")[1].split()[0]
            ok(end(run))
            assert state(s, design) == was and starts_kept() == []


# -- two at once ---------------------------------------------------------------------------------


def test_one_whose_process_ended_is_gone_on_with_at_once(at, monkeypatch):
    with session_in(monkeypatch, at("storage.create")) as after:
        elsewhere(runs=False)
        assert found_by_doctor(after) == ["START_UNFINISHED"]
        assert begin(after, at.design).ok


def test_one_that_runs_in_another_process_is_not_taken_over(at, monkeypatch):
    design = at.design
    with session_in(monkeypatch, at("storage.create")) as after:
        elsewhere()
        as_it_was_held(monkeypatch)
        assert "Wait" in refused(begin(after, design), "START_RUNNING").hint
        assert found_by_doctor(after) == []
        assert ok(after.dispatch("docs.design_show", doc=design))["unfinished_start"] is None
        later(monkeypatch)  # it does nothing any more
        assert found_by_doctor(after) == ["START_UNFINISHED"]
        assert begin(after, design).ok


@pytest.mark.parametrize("back", [1, 3])
def test_a_clock_that_was_put_back_hides_none(at, monkeypatch, back):
    design = at.design
    with session_in(monkeypatch, at("storage.create")) as after:
        later(monkeypatch, seconds=timedelta(hours=-back).total_seconds())
        assert found_by_doctor(after) == ["START_UNFINISHED"]  # its process is gone
        elsewhere()
        assert found_by_doctor(after) == ["START_UNFINISHED"]  # or does nothing any more
        assert begin(after, design).ok


def test_one_that_took_too_long_is_not_done_twice(s, design, monkeypatch):
    """Repair took it for a killed one, and went on with it in another process."""
    real, waiting = HandlerContext.dispatch, [1]

    def slow(self: HandlerContext, op: str, *args: Any, **kwargs: Any) -> Any:
        result = real(self, op, *args, **kwargs)
        if op == "storage.create" and not kwargs.get("dry_run") and waiting:
            waiting.clear()
            elsewhere()
            later(monkeypatch)
            with inline_session(modules=MODULES) as other:
                ok(repair(other))
        return result

    monkeypatch.setattr(HandlerContext, "dispatch", slow)
    refused(begin(s, design), "START_TAKEN_OVER")
    assert projects(s) == [NAME] and len(tasks(s)) == 2 and stage(s, design) == "building"


def test_of_two_that_go_on_with_it_one_does(at, monkeypatch):
    """Both saw it stopped, and the second took it over in between."""
    design = at.design
    real, waiting = HandlerContext.dispatch, [1]
    with session_in(monkeypatch, at("storage.create")) as after:

        def meanwhile(self: HandlerContext, op: str, *args: Any, **kwargs: Any) -> Any:
            if op == "storage.since_made" and waiting:
                waiting.clear()
                with inline_session(modules=MODULES) as other:
                    assert begin(other, design).ok
            return real(self, op, *args, **kwargs)

        monkeypatch.setattr(HandlerContext, "dispatch", meanwhile)
        refused(begin(after, design), "START_RUNNING")
        assert projects(after) == [NAME] and len(tasks(after)) == 2


def test_a_second_press_while_one_is_under_way_makes_no_second_project(s, design, monkeypatch):
    real, seen = HandlerContext.dispatch, []

    def pressing(self: HandlerContext, op: str, *args: Any, **kwargs: Any) -> Any:
        if op == "storage.create" and not kwargs.get("dry_run") and not seen:
            seen.append(None)
            with inline_session(modules=MODULES) as other:
                assert found_by_doctor(other) == []  # nor is it anything for the doctor
                seen[0] = begin(other, design, name="second")
        return real(self, op, *args, **kwargs)

    monkeypatch.setattr(HandlerContext, "dispatch", pressing)
    ok(begin(s, design))
    assert "Wait" in refused(seen[0], "START_RUNNING").hint
    assert projects(s) == [NAME]


def test_a_restore_keeps_one_that_the_backup_caught_halfway(at, monkeypatch):
    design = at.design
    with session_in(monkeypatch, at("storage.create")) as after:
        with DocsCatalog(catalog_file()) as catalog:
            catalog.carry_over(None)
        assert starts_kept() == [("making",)]
        assert repaired(after, design)[-1] == [NAME]
